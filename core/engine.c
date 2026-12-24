/* SNOWYDAY 2.0.1, Windows x64 native ECHO NANO compiler.
 * Inputs describe the user's choices, never executable bytes or patch offsets.
 * Only the host can publish the candidate after independent ARM verification. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <fcntl.h>
#include <io.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
#include "engine.h"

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

static void digest(const uint8_t *bytes, size_t n, char hex[65]) {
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
    digest(data, n, hex);
    for (int i = 0; i < 64; ++i)
        if (expected[i] != (wchar_t)hex[i]) fail("USB readback verification failed.");
    save(path, data, n);
    free(data);
}

static void compile(const wchar_t *source, const wchar_t *request, const wchar_t *date) {
    size_t size, n;
    char hash[65], boot_hash[65] = "";
    uint8_t *stock = read_file(source, SD_IMAGE_SIZE, &size);
    digest(stock, size, hash);
    if (strcmp(hash, base_digest)) fail("Expected the verified ECHO NANO V3.0.0 image.");
    verify(stock, size);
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
    free(input);
    free(stock);
    date_header(image, date);
    verify(image, size);
    digest(image, size, hash);
    if (result.sidecar_frames) {
        size_t bytes = ((size_t)result.sidecar_frames + 1)*512;
        digest(result.sidecar, bytes, boot_hash);
        save(L"SNOWBOOT.BIN", result.sidecar, bytes);
    }
    save(L"candidate.bin", image, size);
    printf("{\"sha256\":\"%s\",\"crc\":\"%08x\",\"frames\":%u,\"bootSha256\":\"%s\"}\n",
           hash, (unsigned)sd_u32(image+size-4), (unsigned)result.sidecar_frames, boot_hash);
    free(result.sidecar);
    free(image);
}

int wmain(int argc, wchar_t **argv) {
    if (argc == 5 && wcscmp(argv[1], L"compile") == 0) {
        compile(argv[2], argv[3], argv[4]);
    } else if (argc == 5 && wcscmp(argv[1], L"stage") == 0) {
        stage(argv[2], argv[3], argv[4]);
    } else if (argc == 3 && wcscmp(argv[1], L"verify") == 0) {
        size_t size;
        uint8_t *image = read_file(argv[2], SD_IMAGE_SIZE, &size);
        verify(image, size);
        free(image);
    } else if (argc == 2 && wcscmp(argv[1], L"--version") == 0) {
        puts("snowyday-core 2.0.1 SDC2");
    } else {
        fail("Usage: snowyday-core compile STOCK REQUEST YYYYMMDD | verify IMAGE | --version");
    }
    return 0;
}
