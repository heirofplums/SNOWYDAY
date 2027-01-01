/* Native USB storage discovery and verified update delivery. All destination
 * paths start at a volume GUID queried from Windows, never a path from the UI. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winioctl.h>
#include <setupapi.h>
#include <bcrypt.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include "usb.h"
#include "engine.h"

#define MIB (1024u * 1024u)
#define NITEMS(a) (sizeof(a) / sizeof((a)[0]))
static const char disconnected[] = "The selected USB storage disconnected or changed. Scan again.";
static SRWLOCK transfer_lock = SRWLOCK_INIT;

typedef struct {
    char id[65], drive[3], label[1024], model[512];
    wchar_t root[512];
    uint64_t size, available;
    int internal, likely;
} UsbVolume;

static void to_hex(const BYTE *bytes, size_t n, char *hex) {
    const char digits[] = "0123456789abcdef";
    for (size_t i = 0; i < n; ++i) {
        hex[2*i] = digits[bytes[i] >> 4];
        hex[2*i + 1] = digits[bytes[i] & 15];
    }
    hex[2*n] = 0;
}

static int sha256(const void *data, DWORD length, char hex[65]) {
    BYTE bytes[32];
    BCRYPT_ALG_HANDLE alg = NULL;
    if (BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, NULL, 0)) return 0;
    int ok = !BCryptHash(alg, NULL, 0, (PUCHAR)data, length, bytes, sizeof(bytes));
    BCryptCloseAlgorithmProvider(alg, 0);
    if (ok) to_hex(bytes, sizeof(bytes), hex);
    return ok;
}

static int is_usb(int bus_usb, const char *pnp) {
    /* Some mass storage bridges report SCSI even though their physical disk
     * instance is under USBSTOR. Never infer the bus from a label or size. */
    return bus_usb || !_strnicmp(pnp,"USBSTOR\\",8);
}

static int is_nano(const char *text) {
    for (; *text; ++text) {
        int forward = !_strnicmp(text, "echo", 4);
        if (!forward && _strnicmp(text, "nano", 4)) continue;
        const char *after = text + 4;
        after += strspn(after, " \t\r\n\v\f_-");
        if (!_strnicmp(after, forward ? "nano" : "echo", 4)) return 1;
    }
    return 0;
}

static int likely_brand(const char *text) {
    for (; *text; ++text) {
        if (!_strnicmp(text,"fiio",4) || !_strnicmp(text,"snowsky",7)) return 1;
        if (!_strnicmp(text,"echo",4) &&
            (!_strnicmp(text+4,"nano",4) || (text[4] && !_strnicmp(text+5,"nano",4)))) return 1;
    }
    return 0;
}

static int classify(UsbVolume *v, const char *pnp, const char *serial, DWORD fs_serial) {
    /* Capacity and filesystem id distinguish the TF card from the built-in
     * storage even when the two logical units have identical USB metadata. */
    char identity[4096];
    int n = snprintf(identity, sizeof(identity), "%s|%s|%s|%llu|%lu|",
                     pnp, serial, v->drive, (unsigned long long)v->size, fs_serial);
    size_t wide = wcslen(v->root) * sizeof(wchar_t);
    if (n <= 0 || (size_t)n > sizeof(identity) - wide) return 0;
    memcpy(identity+n, v->root, wide);
    if (!sha256(identity, (DWORD)(n+wide), v->id)) return 0;
    int named = is_nano(v->label) || is_nano(v->model);
    v->internal = (named || is_nano(pnp)) && v->size >= 244*MIB && v->size < 248*MIB;
    char display[sizeof(v->label) + sizeof(v->model) + 1];
    snprintf(display, sizeof(display), "%s %s", v->model, v->label);
    v->likely = likely_brand(display);
    return 1;
}

#ifdef SD_USB_TEST
/* The native test supplies a fake discovery backend. It cannot query drives. */
static DWORD drive_mask(void);
static int describe(unsigned d, UsbVolume *v);
#else
static DWORD drive_mask(void) { return GetLogicalDrives(); }

static HANDLE metadata_handle(const wchar_t *path) {
    return CreateFileW(path, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
}

static int disk_number(HANDLE h, DWORD *index) {
    STORAGE_DEVICE_NUMBER num;
    DWORD used;
    if (!DeviceIoControl(h, IOCTL_STORAGE_GET_DEVICE_NUMBER, NULL, 0, &num, sizeof(num), &used, NULL)
        || used < sizeof(num) || num.DeviceType != FILE_DEVICE_DISK || num.DeviceNumber == MAXDWORD)
        return 0;
    *index = num.DeviceNumber;
    return 1;
}

static int utf8(const wchar_t *src, char *out, int capacity) {
    return WideCharToMultiByte(CP_UTF8, 0, src, -1, out, capacity, NULL, NULL) != 0;
}

/* A USB drive can report a generic model while its PnP instance carries the
 * player name. Match by disk number instead of guessing from drive letters. */
static void instance_id(DWORD index, char *out, int capacity, char *model, int model_size) {
    static const GUID disk_class = {0x53f56307,0xb6bf,0x11d0,{0x94,0xf2,0x00,0xa0,0xc9,0x1e,0xfb,0x8b}};
    HDEVINFO info = SetupDiGetClassDevsW(&disk_class, NULL, NULL, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE);
    if (info == INVALID_HANDLE_VALUE) return;
    SP_DEVICE_INTERFACE_DATA iface = {.cbSize = sizeof(iface)};
    for (DWORD i = 0; SetupDiEnumDeviceInterfaces(info, NULL, &disk_class, i, &iface); ++i) {
        DWORD len = 0;
        SetupDiGetDeviceInterfaceDetailW(info, &iface, NULL, 0, &len, NULL);
        if (len < sizeof(SP_DEVICE_INTERFACE_DETAIL_DATA_W) || len > 65536) continue;
        SP_DEVICE_INTERFACE_DETAIL_DATA_W *detail = malloc(len);
        if (!detail) break;
        detail->cbSize = sizeof(*detail);
        SP_DEVINFO_DATA dev = {.cbSize = sizeof(dev)};
        HANDLE h = INVALID_HANDLE_VALUE;
        if (SetupDiGetDeviceInterfaceDetailW(info, &iface, detail, len, NULL, &dev))
            h = metadata_handle(detail->DevicePath);
        free(detail);
        if (h == INVALID_HANDLE_VALUE) continue;
        DWORD number;
        int matches = disk_number(h, &number) && number == index;
        CloseHandle(h);
        if (matches) {
            wchar_t instance[512];
            if (SetupDiGetDeviceInstanceIdW(info, &dev, instance, NITEMS(instance), NULL)
                && !utf8(instance, out, capacity)) out[0] = 0;
            /* Match the disk name displayed by Windows even when its raw
             * product descriptor is blank or says only "USB DISK". */
            DWORD kind;
            if (SetupDiGetDeviceRegistryPropertyW(info, &dev, SPDRP_FRIENDLYNAME, &kind,
                    (BYTE*)instance, sizeof(instance), NULL) && kind==REG_SZ && instance[0]) {
                instance[NITEMS(instance)-1] = 0;
                char friendly[512];
                if (utf8(instance, friendly, sizeof(friendly)) && strlen(friendly)<(size_t)model_size &&
                    (!is_nano(model) || is_nano(friendly))) strcpy(model, friendly);
            }
            break;
        }
    }
    SetupDiDestroyDeviceInfoList(info);
}

static void descriptor_text(const BYTE *raw, DWORD bytes, DWORD offset, char out[192]) {
    size_t n = 0;
    if (offset && offset < bytes) {
        while (offset < bytes && raw[offset] && n < 191) {
            unsigned c = raw[offset++];
            if (n || c != ' ') out[n++] = (c >= 32 && c < 127) ? (char)c : '?';
        }
    }
    while (n && out[n-1] == ' ') --n;
    out[n] = 0;
}

static int describe(unsigned d, UsbVolume *v) {
    wchar_t mount[] = L"A:\\", volume[64], physical[64];
    mount[0] += (wchar_t)d;
    UINT type = GetDriveTypeW(mount);
    if ((type != DRIVE_FIXED && type != DRIVE_REMOVABLE) ||
        !GetVolumeNameForVolumeMountPointW(mount, volume, NITEMS(volume))) return 0;
    size_t n = wcslen(volume);
    if (n < 5 || volume[n-1] != L'\\') return 0;
    wcscpy(v->root, volume);
    volume[n-1] = 0; /* A volume handle omits the slash. File paths retain it. */
    HANDLE handle = metadata_handle(volume);
    if (handle == INVALID_HANDLE_VALUE) return 0;
    DWORD number, used;
    int ok = disk_number(handle, &number);
    if (!ok) { CloseHandle(handle); return 0; }
    swprintf(physical, NITEMS(physical), L"\\\\.\\PhysicalDrive%lu", number);
    HANDLE disk = metadata_handle(physical);
    STORAGE_PROPERTY_QUERY query = {.PropertyId=StorageDeviceProperty,.QueryType=PropertyStandardQuery};
    union { BYTE bytes[8192]; STORAGE_DEVICE_DESCRIPTOR descriptor; } info;
    ok = disk != INVALID_HANDLE_VALUE &&
         DeviceIoControl(disk, IOCTL_STORAGE_QUERY_PROPERTY, &query, sizeof(query),
                         info.bytes, sizeof(info.bytes), &used, NULL);
    if (disk != INVALID_HANDLE_VALUE) CloseHandle(disk);
    if (!ok) ok = DeviceIoControl(handle, IOCTL_STORAGE_QUERY_PROPERTY, &query, sizeof(query),
                                  info.bytes, sizeof(info.bytes), &used, NULL);
    CloseHandle(handle);
    int valid = ok && used >= offsetof(STORAGE_DEVICE_DESCRIPTOR, RawDeviceProperties)
                  && used <= sizeof(info.bytes);
    char serial[192] = "", pnp[1024] = "";
    v->model[0] = 0;
    if (valid) {
        char vendor[192], product[192];
        descriptor_text(info.bytes, used, info.descriptor.VendorIdOffset, vendor);
        descriptor_text(info.bytes, used, info.descriptor.ProductIdOffset, product);
        descriptor_text(info.bytes, used, info.descriptor.SerialNumberOffset, serial);
        snprintf(v->model, sizeof(v->model), "%s%s%s", vendor, *vendor && *product ? " " : "", product);
    }
    instance_id(number, pnp, sizeof(pnp), v->model, sizeof(v->model));
    if (!is_usb(valid && info.descriptor.BusType == BusTypeUsb, pnp)) return 0;
    wchar_t label[256];
    DWORD fs_serial;
    ULARGE_INTEGER available, total;
    if (!GetVolumeInformationW(v->root, label, NITEMS(label), &fs_serial, NULL, NULL, NULL, 0)
        || !GetDiskFreeSpaceExW(v->root, &available, &total, NULL) || !total.QuadPart) return 0;
    if (!label[0] || !utf8(label, v->label, sizeof(v->label))) strcpy(v->label, "USB storage");
    v->drive[0] = (char)mount[0];
    v->drive[1] = ':';
    v->drive[2] = 0;
    v->available = available.QuadPart;
    v->size = total.QuadPart;
    return classify(v, pnp, serial, fs_serial);
}
#endif

static int describe_quiet(unsigned d, UsbVolume *v) {
    DWORD old_mode = 0;
    BOOL changed = SetThreadErrorMode(GetThreadErrorMode() | SEM_FAILCRITICALERRORS, &old_mode);
    int ok = describe(d, v);
    if (changed) SetThreadErrorMode(old_mode, NULL);
    return ok;
}

static int compare_usb(const void *a, const void *b) {
    const UsbVolume *left = a, *right = b;
    return left->internal != right->internal ? right->internal - left->internal
                                            : strcmp(left->drive, right->drive);
}

cJSON *sd_devices(void) {
    DWORD mask = drive_mask();
    if (!mask) return NULL;
    UsbVolume devices[26];
    size_t count = 0;
    for (unsigned i = 0; i < 26; ++i)
        if ((mask & (1u << i)) && describe_quiet(i, &devices[count])) ++count;
    qsort(devices, count, sizeof(*devices), compare_usb);
    cJSON *result = cJSON_CreateArray();
    if (!result) return NULL;
    for (size_t i = 0; i < count; ++i) {
        const UsbVolume *v = &devices[i];
        cJSON *item = cJSON_CreateObject();
        if (!item || !cJSON_AddStringToObject(item,"id",v->id)
                  || !cJSON_AddStringToObject(item,"drive",v->drive)
                  || !cJSON_AddStringToObject(item,"label",v->label)
                  || !cJSON_AddStringToObject(item,"model",v->model)
                  || !cJSON_AddNumberToObject(item,"free",(double)v->available)
                  || !cJSON_AddNumberToObject(item,"size",(double)v->size)
                  || !cJSON_AddBoolToObject(item,"nanoInternal",v->internal)
                  || !cJSON_AddBoolToObject(item,"likelyNano",v->likely)
                  || !cJSON_AddItemToArray(result,item)) {
            cJSON_Delete(item);
            cJSON_Delete(result);
            return NULL;
        }
    }
    return result;
}

static int current_volume(const UsbVolume *v) {
    UsbVolume current;
    return describe_quiet((unsigned)(v->drive[0]-'A'), &current)
           && !strcmp(v->id, current.id) && !wcscmp(v->root, current.root);
}

/* The build path is supplied by the host. All removable storage paths are
 * generated here. Never open or follow a replacement target for writing. */
typedef struct {
    wchar_t final[600], pending[600], previous[600];
    BYTE *bytes;
    DWORD length;
    int existing, staged, retired, published;
} TransferFile;

static int load_bytes(const wchar_t *path, DWORD limit, BYTE **out, DWORD *len) {
    HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                           FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    BY_HANDLE_FILE_INFORMATION info;
    DWORD got = 0;
    BYTE *data = NULL;
    int ok = GetFileInformationByHandle(h, &info) &&
             !(info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) &&
             !info.nFileSizeHigh && info.nFileSizeLow <= limit;
    if (ok) {
        data = malloc(info.nFileSizeLow ? info.nFileSizeLow : 1);
        ok = data && ReadFile(h, data, info.nFileSizeLow, &got, NULL) && got == info.nFileSizeLow;
    }
    CloseHandle(h);
    if (!ok) {
        free(data);
        return 0;
    }
    *out = data;
    *len = got;
    return 1;
}

static int matches(const wchar_t *path, const BYTE *data, DWORD length) {
    HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                           FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    BY_HANDLE_FILE_INFORMATION info;
    BYTE block[32768];
    int ok = GetFileInformationByHandle(h, &info) &&
             !(info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) &&
             !info.nFileSizeHigh && info.nFileSizeLow == length;
    for (DWORD offset = 0; ok && offset < length; offset += sizeof(block)) {
        DWORD n = length-offset, read;
        if (n > sizeof(block)) n = sizeof(block);
        ok = ReadFile(h, block, n, &read, NULL) && read == n && !memcmp(block, data+offset, n);
    }
    CloseHandle(h);
    return ok;
}

static int save_verified(const wchar_t *path, const BYTE *data, DWORD len) {
    HANDLE h = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_NEW,
                           FILE_FLAG_WRITE_THROUGH | FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    DWORD written;
    int ok = WriteFile(h, data, len, &written, NULL) && written == len && FlushFileBuffers(h);
    CloseHandle(h);
    if (ok && matches(path, data, len)) return 1;
    DeleteFileW(path); /* Only the new file successfully created above. */
    return 0;
}

/* Keep the updater checks at this boundary too. The compiler's verify()
 * terminates a failed compile process, but an upload failure must leave the
 * running studio and the previous files intact. */
static int valid_image(const BYTE *data, DWORD size) {
    if (size != SD_IMAGE_SIZE || memcmp(data+16, "Rockchip", 8) ||
        memcmp(data+504, "RKnanoFW", 8) || sd_u32(data+500) != SD_CODE_END ||
        memcmp(data, data+SD_CODE_END, 512)) return 0;
    uint32_t crc=0, table[256];
    for (unsigned i=0; i<256; ++i) {
        uint32_t value=i<<24;
        for (unsigned bit=0; bit<8; ++bit)
            value=(value<<1) ^ (value>>31 ? 0x04c10db7u : 0);
        table[i]=value;
    }
    for (DWORD i=0; i<size-4; ++i)
        crc=(crc<<8) ^ table[(crc>>24)^data[i]];
    return crc == sd_u32(data+size-4);
}

static const char *read_source(TransferFile *file, const wchar_t *folder, const char *sha, int boot) {
    wchar_t path[1536];
    char digest[65];
    if (swprintf(path, NITEMS(path), L"%ls\\%ls", folder,
                 boot ? L"SNOWBOOT.BIN" : L"NANOV300.IMG") < 0 ||
        !load_bytes(path, 32*MIB, &file->bytes, &file->length) ||
        !sha256(file->bytes, file->length, digest) || strcmp(sha, digest) ||
        (boot ? (file->length < 1024 || memcmp(file->bytes, "SDB1", 4) ||
                 file->length != (1ULL + sd_u32(file->bytes+4))*512)
              : !valid_image(file->bytes, file->length)))
        return boot ? "Animation changed after validation. Generate again."
                    : "Generated image changed after validation. Generate again.";
    return NULL;
}

static const char *prepare(TransferFile *file, const wchar_t *dest, const wchar_t *folder,
                           const wchar_t *tag, int boot) {
    wchar_t backup[1536];
    if (swprintf(file->final, NITEMS(file->final), L"%ls%ls", dest,
                 boot ? L"SNOWBOOT.BIN" : L"NANOV300.IMG") < 0 ||
        swprintf(file->pending, NITEMS(file->pending), L"%ls.snowyday-%ls-%d.tmp",dest,tag,boot) < 0 ||
        swprintf(file->previous, NITEMS(file->previous), L"%ls.snowyday-%ls-%d.old",dest,tag,boot) < 0 ||
        swprintf(backup, NITEMS(backup),
                 boot ? L"%ls\\previous-%ls-SNOWBOOT.BIN" : L"%ls\\previous-device-image-%ls.IMG",
                 folder,tag) < 0) return "Transfer path is too long.";
    DWORD attr = GetFileAttributesW(file->final);
    if (attr == INVALID_FILE_ATTRIBUTES) {
        if (GetLastError() != ERROR_FILE_NOT_FOUND) return "Cannot inspect the selected storage.";
    } else {
        if (attr & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_READONLY))
            return "The existing update file is a folder, link or read-only file.";
        DWORD n;
        BYTE *prev;
        if (!load_bytes(file->final, (boot ? 64 : 32)*MIB, &prev, &n))
            return "Cannot read the existing update file or it is unexpectedly large.";
        int ok = save_verified(backup, prev, n);
        free(prev);
        if (!ok) return "Could not save a verified local backup of the existing update.";
        file->existing = 1;
    }
    if (!save_verified(file->pending, file->bytes, file->length))
        return "USB staging or readback failed. Check the player connection and free space.";
    file->staged = 1;
    return NULL;
}

static const char *publish(const UsbVolume *v, TransferFile files[2], int count) {
    /* Both files have been read back before changing either public filename.
     * Retire the old IMG first, then publish the new IMG last. A complete
     * SNOWBOOT.BIN must be in place before its firmware becomes visible. */
    const char *error = NULL;
    if (!current_volume(v)) return disconnected;
    for (int i = 0; i < count; ++i) {
        TransferFile *f = &files[i];
        if (!f->existing) continue;
        if (!MoveFileExW(f->final, f->previous, MOVEFILE_WRITE_THROUGH)) {
            error = "Could not replace the previous update. Check the selected storage.";
            break;
        }
        f->retired = 1;
    }
    for (int i = count-1; !error && i >= 0; --i) {
        TransferFile *f = &files[i];
        if (!current_volume(v)) { error = disconnected; break; }
        if (!MoveFileExW(f->pending, f->final, MOVEFILE_WRITE_THROUGH)) {
            error = "Could not publish the update on the selected USB storage.";
            break;
        }
        f->staged = 0;
        f->published = 1;
        if (!matches(f->final, f->bytes, f->length)) error = "USB readback verification failed.";
    }
    /* The companion was checked before publishing the IMG. It must still be
     * identical once the entire update is visible under its final names. */
    if (!error && count == 2 && !matches(files[1].final, files[1].bytes, files[1].length))
        error = "USB readback verification failed.";
    if (!current_volume(v)) return "USB disconnected. Check both update files before restarting the player.";
    if (error) {
        /* No overwrites during rollback. In case of a conflict the local
         * backup and the same-volume .old copy remain intact. */
        for (int i = 0; i < count; ++i) {
            TransferFile *f = &files[i];
            if (f->published && !DeleteFileW(f->final))
                return "USB recovery incomplete. Check both files before restarting the player.";
        }
        for (int i = count-1; i >= 0; --i) {
            TransferFile *f = &files[i];
            if (f->retired && !MoveFileExW(f->previous, f->final, MOVEFILE_WRITE_THROUGH))
                return "USB recovery incomplete. Check the previous update in the build folder.";
        }
        return error;
    }
    for (int i = 0; i < count; ++i)
        if (files[i].retired) DeleteFileW(files[i].previous);
    return NULL;
}

const char *sd_transfer(const char *volume_id, const wchar_t *job_folder,
                        const char *image_sha, const char *optional_boot_sha) {
    if (!volume_id || strlen(volume_id) != 64 || !job_folder || !*job_folder || !image_sha)
        return "A verified build and USB volume are required.";
    if (!TryAcquireSRWLockExclusive(&transfer_lock)) return "A USB transfer is already running.";
    TransferFile files[2] = {0};
    UsbVolume v;
    const char *error = NULL;
    const int count = optional_boot_sha && *optional_boot_sha ? 2 : 1;
    uint64_t needed = MIB;
    for (int i = 0; i < count; ++i) {
        error = read_source(&files[i], job_folder, i ? optional_boot_sha : image_sha, i);
        if (error) goto done;
        needed += files[i].length;
    }
    DWORD mask = drive_mask();
    unsigned d;
    for (d = 0; d < 26; ++d)
        if ((mask & (1u << d)) && describe_quiet(d, &v) && !strcmp(volume_id, v.id)) break;
    if (d == 26) { error = disconnected; goto done; }
    if (v.available < needed) {
        error = "Not enough free space on the selected player storage.";
        goto done;
    }
    BYTE nonce[16];
    char hex[33];
    wchar_t tag[33];
    if (BCryptGenRandom(NULL, nonce, sizeof(nonce), BCRYPT_USE_SYSTEM_PREFERRED_RNG)) {
        error = "Could not create a transfer ID.";
        goto done;
    }
    to_hex(nonce, sizeof(nonce), hex);
    for (unsigned i = 0; i < NITEMS(tag); ++i) tag[i] = (wchar_t)hex[i];
    for (int i = 0; i < count; ++i) {
        error = prepare(&files[i], v.root, job_folder, tag, i);
        if (error) break;
    }
    if (!error) error = publish(&v, files, count);
    if (error && current_volume(&v)) {
        for (int i = 0; i < count; ++i)
            if (files[i].staged) DeleteFileW(files[i].pending);
    }
done:
    free(files[0].bytes);
    free(files[1].bytes);
    ReleaseSRWLockExclusive(&transfer_lock);
    return error;
}
