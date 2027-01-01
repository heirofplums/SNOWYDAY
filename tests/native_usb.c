/* The test executable has no hardware discovery backend. Run in the new,
 * empty working directory prepared by test_native_usb.py. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
/* zig cc -O2 defines NDEBUG by default. Test conditions and fault injection
 * must still execute in the optimized build. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <wchar.h>

static const char *scenario;
static unsigned commits;

static BOOL WINAPI file_move(LPCWSTR from, LPCWSTR to, DWORD flags) {
    if (!strcmp(scenario,"locked-boot") && wcsstr(from,L"SNOWBOOT.BIN")) {
        SetLastError(ERROR_SHARING_VIOLATION);
        return FALSE;
    }
    if (wcsstr(from, L".tmp")) {
        ++commits;
        if (strcmp(scenario,"short")) {
            if (commits == 1) assert(wcsstr(to,L"SNOWBOOT.BIN"));
            if (commits == 2) assert(wcsstr(to,L"NANOV300.IMG"));
        }
        if (!strcmp(scenario,"failed-image") && commits == 2) {
            assert(wcsstr(to, L"NANOV300.IMG"));
            SetLastError(ERROR_WRITE_FAULT);
            return FALSE;
        }
    }
    BOOL moved = MoveFileExW(from, to, flags);
    if (moved && commits == 2 && wcsstr(from,L".tmp") &&
        (!strcmp(scenario,"bad-image") || !strcmp(scenario,"late-boot"))) {
        /* Simulate a successful rename followed by a silent write failure. */
        LPCWSTR path=!strcmp(scenario,"late-boot") ? L".mock-device\\SNOWBOOT.BIN" : to;
        HANDLE h=CreateFileW(path,GENERIC_WRITE,0,NULL,OPEN_EXISTING,0,NULL);
        assert(h!=INVALID_HANDLE_VALUE);
        DWORD n=0;
        assert(WriteFile(h,"bad!",4,&n,NULL) && n==4);
        CloseHandle(h);
    }
    return moved;
}

#define SD_USB_TEST
#define MoveFileExW file_move
#include "../core/usb.c"
#undef MoveFileExW

static DWORD serial = 42;
static uint64_t available = 230*MIB;
static wchar_t mock_root[512];
static DWORD drive_mask(void) { return (1u << 3) | (1u << 4) | (1u << 5) | (1u << 7); }

static int describe(unsigned drive, UsbVolume *v) {
    assert(drive < 26 && drive_mask() & (1u << drive));
    memset(v, 0, sizeof(*v));
    wcscpy(v->root, mock_root);
    snprintf(v->drive, sizeof(v->drive), "%c:", 'A'+drive);
    v->available = available;
    v->size = drive == 4 ? 8192ULL*MIB : (drive == 5 ? 245 : 246)*MIB;
    strcpy(v->label, "USB storage");
    strcpy(v->model, drive == 4 ? "ECHO NANO" : drive == 5 ? "FiiO DAC" : "USB Flash Disk");
    return classify(v, drive == 7 ? "USBSTOR\\PROD_ECHO_NANO" : "USBSTOR\\GENERIC", "ABC", serial);
}

static void check_recommendations(void) {
    assert(is_usb(1,"SCSI\\Disk") && is_usb(0,"usbstor\\Disk&Ven_ECHO_NANO"));
    assert(!is_usb(0,"SCSI\\Disk&Ven_ECHO_NANO") && !is_usb(0,"USBSTORAGE\\Disk"));
    assert(is_nano("nano   ECHO") && is_nano("FiiO ECHO-NANO") && !is_nano("nano-card"));
    assert(!is_nano("E-C-H-O_NANO") && !is_nano("ECHO n a n o"));
    assert(likely_brand("FiiO") && likely_brand("SNOWSKY DAC") && likely_brand("Echo.Nano"));
    UsbVolume v={.drive="G:",.label="ECHO NANO"};
    const uint64_t sizes[]={244*MIB-1,244*MIB,245*MIB,246*MIB,248*MIB-1,248*MIB};
    for (unsigned i=0; i<NITEMS(sizes); ++i) {
        v.size=sizes[i];
        assert(classify(&v,"USBSTOR\\Generic","serial",42));
        assert(v.internal==(i>0 && i+1<NITEMS(sizes)));
        assert(v.likely);
    }
    v.size=245*MIB;
    strcpy(v.label,"SNOWSKY");
    assert(classify(&v,"USBSTOR\\Generic","serial",42) && !v.internal && v.likely);
    strcpy(v.model,"nano_echo");
    assert(classify(&v,"USBSTOR\\Generic","serial",42) && v.internal);
    char id[65]; strcpy(id,v.id);
    assert(classify(&v,"USBSTOR\\Generic","serial",42) && !strcmp(id,v.id));
    assert(classify(&v,"USBSTOR\\Generic","serial2",42) && strcmp(id,v.id));
    assert(classify(&v,"USBSTOR\\Generic","serial",43) && strcmp(id,v.id));
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    scenario = argv[1];
    wchar_t folder[512];
    if (GetFileAttributesW(L".mock-job") == INVALID_FILE_ATTRIBUTES ||
        GetFileAttributesW(L".mock-device") == INVALID_FILE_ATTRIBUTES) return 3;
    DWORD n = GetFullPathNameW(L".mock-device\\", NITEMS(mock_root), mock_root, NULL);
    if (!n || n >= NITEMS(mock_root) || mock_root[n-1] != L'\\') return 4;
    n = GetFullPathNameW(L".mock-job", NITEMS(folder), folder, NULL);
    if (!n || n >= NITEMS(folder)) return 4;
    check_recommendations();
    cJSON *devices = sd_devices();
    assert(cJSON_GetArraySize(devices) == 4);
    char id[65];
    for (int i=0; i<4; ++i) {
        cJSON *v = cJSON_GetArrayItem(devices, i);
        assert(cJSON_GetObjectItemCaseSensitive(v, "drive")->valuestring[0] == "HDEF"[i]);
        assert(!!cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(v, "nanoInternal")) == (i == 0));
        if (!i) strcpy(id, cJSON_GetObjectItemCaseSensitive(v, "id")->valuestring);
    }
    cJSON_Delete(devices);
    if (!strcmp(scenario,"stale")) ++serial;
    if (!strcmp(scenario,"full")) available = SD_IMAGE_SIZE + MIB + 512;
    if (!strcmp(scenario,"collision")) {
        assert(!save_verified(L".mock-device\\.snowyday-collision.tmp",(const BYTE *)"new",3));
        return 0;
    }
    const char *boot = !strcmp(scenario,"short") ? NULL : argv[3];
    const char *error = sd_transfer(id, folder, argv[2], boot);
    if (error) {
        puts(error);
        return 10;
    }
    assert(commits == (boot ? 2u : 1u));
    return 0;
}
