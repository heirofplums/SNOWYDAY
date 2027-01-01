/* SNOWYDAY, Windows x64 native ECHO NANO compiler.
 * Inputs describe the user's choices, never executable bytes or patch offsets.
 * Only the host can publish the candidate after independent ARM verification. */
#define WIN32_LEAN_AND_MEAN
/* Zig otherwise enables the build PC's CPU features even in the stock image check. */
#if !defined(__x86_64__) || !defined(__SSE2__) || defined(__SSE3__) || defined(__AVX__) || \
    defined(__AVX2__) || defined(__AVX512F__) || defined(__BMI__) || defined(__BMI2__) || \
    defined(__POPCNT__) || defined(__LZCNT__) || defined(__AES__) || defined(__PCLMUL__)
#error "Compile SNOWYDAY for baseline x64 with -target x86_64-windows.win10-gnu -mcpu=baseline"
#endif
#include <windows.h>
#include <bcrypt.h>
#include <fcntl.h>
#include <io.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
#include "engine.h"
#include "studio.h"
#include "verify.h"
#include "project.h"
#include "power_check.h"
#include "settings_check.h"
#include "bounds_check.h"
#include "playback_check.h"

_Static_assert(sizeof(SDProject) == 482, "Unexpected project layout");
static const char base_digest[] = "5970e2653fc098c6e85601f1a5701140fe9c23c2e58a2d022af749c86e342780";

static void fail(const char *message) {
    fprintf(stderr, "%s\n", message);
    exit(1);
}

void sd_apply(uint8_t *image, const SDPatch *object) {
    for (; object->length; ++object) {
        if (object->offset < 512 || object->offset >= SD_CODE_END ||
            object->length > SD_CODE_END - object->offset)
            fail("Object outside the V3 firmware body.");
        memcpy(image + object->offset, object->bytes, object->length);
    }
}

uint8_t *sd_addr(uint8_t *image, unsigned module, uint32_t address) {
    if (module >= 91) fail("Invalid firmware module.");
    const uint8_t *entry = image + 0x208 + 32 * module;
    for (int i = 0; i < 2; ++i, entry += 12) {
        uint32_t start = sd_u32(entry + 4);
        if (address < start || address - start >= sd_u32(entry + 8)) continue;
        uint32_t load = sd_u32(entry), base = sd_u32(image + 0x200);
        if (load < base) break;
        uint64_t pos = 512ULL + (load - base) + (address - start);
        if (pos >= SD_CODE_END) break;
        return image + pos;
    }
    fail("Unmapped firmware address.");
    return NULL;
}

static uint8_t *read_file(const wchar_t *path, size_t limit, size_t *length) {
    HANDLE f = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                           FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    LARGE_INTEGER size;
    if (f == INVALID_HANDLE_VALUE || !GetFileSizeEx(f, &size) ||
        size.QuadPart <= 0 || (uint64_t)size.QuadPart > limit)
        fail("Cannot open file or invalid length.");
    *length = (size_t)size.QuadPart;
    uint8_t *bytes = malloc(*length);
    if (!bytes) fail("Not enough memory for the selected project.");
    DWORD actual;
    if (!ReadFile(f, bytes, (DWORD)*length, &actual, NULL) || actual != *length)
        fail("Incomplete file read.");
    CloseHandle(f);
    return bytes;
}

void sd_digest(const uint8_t *bytes, size_t n, char hex[65]) {
    BCRYPT_ALG_HANDLE provider = NULL;
    uint8_t value[32];
    if (BCryptOpenAlgorithmProvider(&provider, BCRYPT_SHA256_ALGORITHM, NULL, 0) ||
        BCryptHash(provider, NULL, 0, (PUCHAR)bytes, (ULONG)n, value, sizeof(value)))
        fail("Windows SHA-256 verification unavailable.");
    BCryptCloseAlgorithmProvider(provider, 0);
    for (unsigned i = 0; i < 32; ++i) {
        static const char digits[] = "0123456789abcdef";
        hex[2*i] = digits[value[i] >> 4];
        hex[2*i+1] = digits[value[i] & 15];
    }
    hex[64] = 0;
}

/* Rockchip CRC32, forward bit order and zero seed. */
static uint32_t checksum(const uint8_t *image) {
    uint32_t table[256], crc = 0;
    for (unsigned i = 0; i < 256; ++i) {
        uint32_t v = i << 24;
        for (unsigned bit = 0; bit < 8; ++bit)
            v = (v << 1) ^ ((v >> 31) ? 0x04c10db7u : 0u);
        table[i] = v;
    }
    for (size_t i = 0; i < SD_IMAGE_SIZE - 4; ++i)
        crc = (crc << 8) ^ table[(crc >> 24) ^ image[i]];
    return crc;
}

static void verify(const uint8_t *image, size_t size) {
    if (size != SD_IMAGE_SIZE || memcmp(image + 16, "Rockchip", 8) ||
        memcmp(image + 504, "RKnanoFW", 8) || sd_u32(image + 500) != SD_CODE_END ||
        sd_u32(image + 516) != 91 || memcmp(image, image + SD_CODE_END, 512) ||
        sd_u32(image + size - 4) != checksum(image)) fail("Firmware header or CRC mismatch.");
    uint32_t base = sd_u32(image + 0x14c), room = sd_u32(image + 0x150);
    if (base != 9890228 || room != 963226 || memcmp(image + base, "ROCK26IMAGERES  ", 16))
        fail("Invalid V3 image resource section.");
    uint32_t count = sd_u32(image + base + 16);
    if (count < 240 || count > 65535 || 32 + count*16 > room)
        fail("Invalid artwork directory.");
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *row = image + base + 32 + i*16;
        uint32_t off = sd_u32(row+12), n = sd_u32(row+8);
        if (off < 32 + count*16 || off > room || n > room - off || !n ||
            (i < 240 ? n != 2ULL * sd_u16(row) * sd_u16(row+2)
                     : n != 512 || sd_u16(row) != 128 || sd_u16(row+2) != 32))
            fail("Invalid artwork descriptor.");
    }
}

static void date_header(uint8_t *image, const wchar_t *date) {
    if (wcslen(date) != 8) fail("Expected an eight-digit update date.");
    unsigned fields[4] = {0}, decimal[4] = {0};
    for (unsigned i = 0; i < 8; ++i) {
        unsigned digit = (unsigned)(date[i] - L'0');
        if (digit > 9) fail("Invalid date digit.");
        fields[i/2] = 16 * fields[i/2] + digit;
        decimal[i/2] = 10 * decimal[i/2] + digit;
    }
    unsigned year = decimal[0]*100 + decimal[1], month = decimal[2], day = decimal[3];
    static const unsigned days[] = {0,31,28,31,30,31,30,31,31,30,31,30,31};
    int leap = year%4 == 0 && (year%100 != 0 || year%400 == 0);
    if (year < 2026 || month < 1 || month > 12 || day < 1 ||
        day > days[month] + (month == 2 && leap)) fail("Invalid update date.");
    sd_put16(image, fields[0]*256 + fields[1]);
    sd_put16(image+2, fields[2]*256 + fields[3]);
    memcpy(image + SD_CODE_END, image, 512);
    sd_put32(image + SD_IMAGE_SIZE - 4, checksum(image));
}

static void check_options(const SDProject *p, const uint8_t *art) {
    if (memcmp(p->magic, "SDC2", 4) || memcmp(art, "ART1", 4))
        fail("Unsupported compiler input format.");
    const uint8_t *raw = (const uint8_t *)p;
    for (size_t i = offsetof(SDProject, custom); i < offsetof(SDProject, shutdown); ++i)
        if (raw[i] > 1) fail("Invalid function flag.");
    if (p->shutdown > 3 || p->softlock > 2 || p->brightness < 1 || p->brightness > 5 ||
        p->shuffle > 1 || p->shuffle != p->enabled[5] || p->saver != (sd_u32(art+16) != 0) ||
        p->gapless != p->rows[3][6] || p->uac != p->rows[4][2] ||
        (p->home != 255 && (p->home >= 6 || !p->enabled[p->home])))
        fail("Invalid menu or power configuration.");
    unsigned seen = 0;
    for (unsigned i = 0; i < 6; ++i) {
        if (p->order[i] >= 6 || p->enabled[i] > 1) fail("Invalid menu.");
        seen |= 1u << p->order[i];
        for (unsigned j = 0; j < 10; ++j)
            if (p->rows[i][j] > 1) fail("Invalid menu entry.");
    }
    if (seen != 63) fail("Invalid menu order.");
    for (unsigned i = 0; i < 320; ++i)
        if (p->shuffle_icon[i] != '0' && p->shuffle_icon[i] != '1') fail("Invalid shuffle icon.");
}

/* Never overwrite a previous candidate. Read the actual file back before
 * returning success. The host provides a new private directory per job. */
static void save(const wchar_t *path, const uint8_t *data, size_t size) {
    DWORD written;
    HANDLE out = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (out == INVALID_HANDLE_VALUE) {
        if (GetLastError() == ERROR_FILE_EXISTS) exit(17);
        fail("Cannot create staged output file.");
    }
    int ok = WriteFile(out, data, (DWORD)size, &written, NULL) && written == size &&
             FlushFileBuffers(out);
    CloseHandle(out);
    if (!ok) {
        DeleteFileW(path);
        fail("Incomplete output write.");
    }
    HANDLE in = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                            FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    LARGE_INTEGER extent;
    ok = in != INVALID_HANDLE_VALUE && GetFileSizeEx(in, &extent) && (uint64_t)extent.QuadPart == size;
    uint8_t buffer[32768];
    for (size_t pos = 0; ok && pos < size; pos += sizeof(buffer)) {
        DWORD actual, take = (DWORD)(size - pos > sizeof(buffer) ? sizeof(buffer) : size - pos);
        ok = ReadFile(in, buffer, take, &actual, NULL) && actual == take && !memcmp(buffer, data + pos, take);
    }
    if (in != INVALID_HANDLE_VALUE) CloseHandle(in);
    if (!ok) {
        DeleteFileW(path);
        fail("Output readback mismatch.");
    }
}

/* The host selects the mounted device and handles backups. Stage only the
 * already validated bytes in a new file, never open the live image for write. */
static void stage(const wchar_t *path, const wchar_t *expected, const wchar_t *length) {
    wchar_t *end;
    unsigned long n = wcstoul(length, &end, 10);
    if (*end || !n || n > 32u * 1024 * 1024 || wcslen(expected) != 64)
        fail("USB readback verification failed.");
    uint8_t *data = malloc(n);
    if (!data || _setmode(_fileno(stdin), _O_BINARY) == -1 ||
        fread(data, 1, n, stdin) != n || fgetc(stdin) != EOF || ferror(stdin))
        fail("Incomplete USB transfer request.");
    char hex[65];
    sd_digest(data, n, hex);
    for (int i = 0; i < 64; ++i)
        if (expected[i] != (wchar_t)hex[i]) fail("USB readback verification failed.");
    save(path, data, n);
    free(data);
}

uint8_t *sd_stock(const wchar_t *path){
    size_t size; char hash[65];
    uint8_t *base=read_file(path,SD_IMAGE_SIZE,&size);
    sd_digest(base,size,hash);
    if(strcmp(hash,base_digest))fail("Expected the verified ECHO NANO V3.0.0 image.");
    verify(base,size);
    return base;
}

/* All tests operate on the read-back image. A fault or nonzero exit leaves
 * the session's previous verified build available and this candidate hidden. */
static void validate(const uint8_t *base,uint8_t *candidate,const SDProject *p,
                     const uint8_t *art,size_t len,const uint8_t *boot,size_t n,FILE *log){
    fprintf(log,"SNOWYDAY CORE " SD_VERSION " / NATIVE CHECKS\nPASS: V3.0.0 base, image header, CRC and resource boundaries\n");
    const char *error=sd_bounds_check(base,candidate,p,art,len,n,log);
    if(!error)error=sd_settings_check(base,candidate,p,log);
    if(!error)error=sd_verify_features(base,candidate,p,log);
    if(!error)error=sd_power_check(base,candidate,p,log);
    if(!error)error=sd_playback_check(base,candidate,p,log);
    if(!error)error=sd_verify_runtime(base,candidate,p,art,len,boot,n,log);
    if(error){fprintf(log,"FAIL: %s\n",error);fflush(log);fail(error);}
    fputs("PASS: native checks completed. Device testing is separate.\n",log);
    if(fflush(log)||ferror(log))fail("Unable to save test results.");
}
static void compile(const wchar_t *source, const wchar_t *request, const wchar_t *date, int certify) {
    size_t size=SD_IMAGE_SIZE, n;
    char hash[65], boot_hash[65] = "",request_hash[65];
    uint8_t *stock=sd_stock(source);
    uint8_t *input = read_file(request, 544u * 1024u * 1024u, &n);
    if (n < sizeof(SDProject) + 28) fail("Truncated build request.");
    SDProject p;
    memcpy(&p, input, sizeof(p));
    const uint8_t *art = input + sizeof(p);
    check_options(&p, art);
    uint8_t *image = malloc(size);
    if (!image) fail("Cannot allocate firmware buffer.");
    memcpy(image, stock, size);
    ArtResult result = {0};
    int screen_action = 0;
    const char *error = sd_features(image, &p, &screen_action);
    if (!error) error = art_compile(image, stock, size, art, n - sizeof(p), &result);
    if (!error) error = sd_animations(image, &p, art, &result, screen_action);
    if (error) fail(error);
    sd_digest(input,n,request_hash);
    date_header(image, date);
    verify(image, size);
    sd_digest(image, size, hash);
    if (result.sidecar_frames) {
        size_t bytes = ((size_t)result.sidecar_frames + 1)*512;
        sd_digest(result.sidecar, bytes, boot_hash);
        save(L"SNOWBOOT.BIN", result.sidecar, bytes);
    }
    save(L"candidate.bin", image, size);
    if(certify){
        size_t actual=0,boot_size=0;
        uint8_t *written=read_file(L"candidate.bin",size,&actual);
        if(actual!=size || memcmp(image,written,size))fail("Unexpected firmware after write.");
        uint8_t *boot=NULL;
        if(result.sidecar_frames){
            size_t expected=(result.sidecar_frames+1u)*512u;
            boot=read_file(L"SNOWBOOT.BIN",expected,&boot_size);
            if(boot_size!=expected || memcmp(result.sidecar,boot,boot_size))fail("Animation readback failed.");
        }
        FILE *log=_wfopen(L"TEST-RESULTS.txt",L"wb");
        if(!log)fail("Cannot save test results.");
        validate(stock,written,&p,art,n-sizeof p,boot,boot_size,log);
        if(fclose(log))fail("Cannot close test results.");
        free(written);free(boot);
    }
    free(result.sidecar);free(input);free(stock);
    printf("{\"requestSha256\":\"%s\",\"sha256\":\"%s\",\"crc\":\"%08x\",\"frames\":%u,\"bootSha256\":\"%s\"}\n",
           request_hash,hash, (unsigned)sd_u32(image+size-4), (unsigned)result.sidecar_frames, boot_hash);
    free(image);
}

int wmain(int argc, wchar_t **argv) {
    if(argc==2&&!wcscmp(argv[1],L"serve"))return sd_serve();
    if(argc==2&&!wcscmp(argv[1],L"self-test"))return sd_selftest();
    if (argc == 5 && (!wcscmp(argv[1], L"compile")||!wcscmp(argv[1], L"certify"))) {
        compile(argv[2], argv[3], argv[4],!wcscmp(argv[1],L"certify"));
    } else if (argc == 5 && wcscmp(argv[1], L"stage") == 0) {
        stage(argv[2], argv[3], argv[4]);
    } else if (argc == 3 && wcscmp(argv[1], L"verify") == 0) {
        size_t size;
        uint8_t *image = read_file(argv[2], SD_IMAGE_SIZE, &size);
        verify(image, size);
        free(image);
    } else if (argc == 2 && wcscmp(argv[1], L"--version") == 0) {
        puts("snowyday-core " SD_VERSION " SDC2");
    } else {
        fail("Usage: snowyday-core serve | self-test | compile STOCK REQUEST YYYYMMDD | certify STOCK REQUEST YYYYMMDD | verify IMAGE | --version");
    }
    return 0;
}

/* Packaging smoke tests run without a user profile, USB or project files. */
static void test_case(const uint8_t *stock, unsigned count) {
    char error[256]={0},bits[4097];
    cJSON *raw=sd_defaults();
    if(!raw)fail("Cannot create default project.");
    cJSON *intro=cJSON_AddObjectToObject(raw,"intro");
    cJSON *frames=cJSON_AddArrayToObject(intro,"frames");
    cJSON *shutdown=cJSON_AddArrayToObject(raw,"shutdownFrames");
    if(!frames||!shutdown||!cJSON_AddTrueToObject(intro,"replace")||
       !cJSON_AddTrueToObject(intro,"knob")||!cJSON_AddTrueToObject(intro,"skip")||
       !cJSON_AddStringToObject(intro,"key","SELECT"))fail("Cannot prepare animation test.");
    memset(bits,'0',4096);bits[4096]=0;
    for(unsigned i=0;i<count+3;i++){
        for(unsigned j=0;j<16;j++)bits[j]=(i>>j&1)+'0';
        if(!cJSON_AddItemToArray(i<count?frames:shutdown,cJSON_CreateString(bits)))fail("Cannot add test frame.");
    }
    if(count>3){
        const char *flags[]={"gaplessPlayback","trimSilence","screensaver","wideMenus"};
        for(unsigned i=0;i<4;i++)
            if(!cJSON_ReplaceItemInObjectCaseSensitive(raw,flags[i],cJSON_CreateTrue()))fail("Test option failed.");
    }
    cJSON *project=sd_normalize(raw,error);
    cJSON_Delete(raw);
    if(!project)fail(error);
    uint8_t *request=NULL;size_t length=0;
    const char *err=sd_request(project,&request,&length);
    cJSON_Delete(project);
    if(err)fail(err);
    SDProject p;memcpy(&p,request,sizeof p);
    uint8_t *art=request+sizeof p,*image=malloc(SD_IMAGE_SIZE);
    check_options(&p,art);
    if(!image)fail("Cannot allocate test image.");
    memcpy(image,stock,SD_IMAGE_SIZE);
    int screen=0;
    ArtResult result={0};
    err=sd_features(image,&p,&screen);
    if(!err)err=art_compile(image,stock,SD_IMAGE_SIZE,art,length-sizeof p,&result);
    if(!err)err=sd_animations(image,&p,art,&result,screen);
    if(err)fail(err);
    date_header(image,L"20261231");
    verify(image,SD_IMAGE_SIZE);
    if(result.sidecar_frames!=(count>3?count:0))fail("Unexpected test boot frame count.");
    validate(stock,image,&p,art,length-sizeof p,result.sidecar,
             result.sidecar_frames?(count+1)*512:0,stdout);
    printf("PASS: %u boot frames, 3 shutdown frames.\n",count);
    free(request);free(result.sidecar);free(image);
}
int sd_selftest(void){
    const wchar_t *source=_wgetenv(L"SNOWYDAY_V3_IMAGE");
    if(!source)fail("Missing V3 firmware path.");
    uint8_t *stock=sd_stock(source);
    if(!sd_init_project(stock,SD_IMAGE_SIZE))fail("Cannot read asset inventory.");
    test_case(stock,3);
    test_case(stock,6702);
    free(stock);
    return 0;
}
