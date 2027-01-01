#include "engine.h"

#include <stdlib.h>
#include <string.h>

enum {
    BITMAPS = 240, ICONS = 5, ICON_SIZE = 40,
    FRAME_PIXELS = 128 * 32, SECTOR = 512, MAX_EXTRA = UINT16_MAX - BITMAPS,
    HEADER = 32, ROW = 16, INTRO_FIRST = 204
};

typedef struct {
    uint32_t base, limit, icon_offsets[ICONS];
    const uint8_t *rows;
} Resources;

typedef struct {
    const uint8_t *edits[BITMAPS + ICONS];
    const uint8_t *boot, *shutdown, *saver;
    uint32_t boot_count, shutdown_count, saver_count, period, flags;
} Artwork;

/* Map a V3 module-zero code or data address using the stock load table.
 * Main menu entries may have been reordered in the candidate. Always edit
 * the bitmap at its original address, irrespective of its current position. */
static int map_address(const uint8_t *stock, size_t size, uint32_t address,
                       uint32_t bytes, uint32_t *offset) {
    uint32_t base = sd_u32(stock + 0x200);
    for (unsigned i = 0; i < 2; ++i) {
        const uint8_t *entry = stock + 0x208 + i * 12;
        uint32_t load = sd_u32(entry), exec = sd_u32(entry + 4), len = sd_u32(entry + 8);
        if (load < base || address < exec || bytes > len || address - exec > len - bytes)
            continue;
        uint64_t position = 0x200ULL + (load - base) + (address - exec);
        if (position + bytes > size)
            return 0;
        *offset = (uint32_t)position;
        return 1;
    }
    return 0;
}

static int resources(const uint8_t *stock, size_t size, Resources *r) {
    if (size < 0x228 || size > UINT32_MAX || sd_u32(stock + 0x204) == 0)
        return 0;
    r->base = sd_u32(stock + 0x14c);
    uint32_t length = sd_u32(stock + 0x150);
    if (length < HEADER + ROW * BITMAPS || length > 1024 * 1024 ||
        r->base > size || length > size - r->base)
        return 0;
    const uint8_t *section = stock + r->base;
    if (memcmp(section, "ROCK26IMAGERES  ", 16) || sd_u32(section + 16) != BITMAPS)
        return 0;
    r->rows = section + HEADER;
    r->limit = HEADER + ROW * BITMAPS;
    for (unsigned i = 0; i < BITMAPS; ++i) {
        const uint8_t *row = r->rows + ROW * i;
        uint32_t w = sd_u16(row), h = sd_u16(row + 2);
        uint32_t n = sd_u32(row + 8), off = sd_u32(row + 12);
        if (!w || !h || (uint64_t)w * h * 2 != n || off < r->limit ||
            off > length || n > length - off)
            return 0;
        if ((i == 1 || i >= INTRO_FIRST) && (w != 128 || h != 32))
            return 0;
        r->limit = off + n; /* preserve the names trailer after the last bitmap */
    }
    uint32_t table;
    if (!map_address(stock, size, 0x03004164, ICONS * 4, &table))
        return 0;
    for (unsigned i = 0; i < ICONS; ++i) {
        uint32_t address = sd_u32(stock + table + 4 * i);
        if (!map_address(stock, size, address, ICON_SIZE, &r->icon_offsets[i]))
            return 0;
    }
    return 1;
}

int art_inventory(const uint8_t *stock, size_t size, ArtDescriptor rows[245]) {
    Resources r;
    if (!stock || !rows || !resources(stock, size, &r)) return 0;
    for (unsigned i=0; i<BITMAPS; ++i) {
        const uint8_t *row = r.rows + ROW*i;
        rows[i] = (ArtDescriptor){sd_u16(row), sd_u16(row+2), r.base+sd_u32(row+12), sd_u32(row+8)};
    }
    for (unsigned i=0; i<ICONS; ++i)
        rows[BITMAPS+i] = (ArtDescriptor){20, 16, r.icon_offsets[i], ICON_SIZE};
    return 1;
}

static int valid_pixels(const uint8_t *bits, size_t n) {
    for (size_t i = 0; i < n; ++i)
        if (bits[i] != '0' && bits[i] != '1')
            return 0;
    return 1;
}

static const char *parse_art(const Resources *r, const uint8_t *src, size_t size,
                             Artwork *a) {
    if (size < 28 || memcmp(src, "ART1", 4))
        return "Invalid artwork header.";
    uint32_t count = sd_u32(src + 4);
    a->boot_count = sd_u32(src + 8);
    a->shutdown_count = sd_u32(src + 12);
    a->saver_count = sd_u32(src + 16);
    a->period = sd_u32(src + 20);
    a->flags = sd_u32(src + 24);
    src += 28;
    size -= 28;
    uint32_t shutdown = a->shutdown_count == UINT32_MAX ? 0 : a->shutdown_count;
    if (count > BITMAPS + ICONS || a->boot_count > MAX_EXTRA ||
        shutdown > MAX_EXTRA - a->boot_count || a->saver_count > MAX_EXTRA ||
        a->period < 17 || a->period > 1000 || a->flags > 15)
        return "Invalid artwork counts or playback settings.";
    for (uint32_t i = 0; i < count; ++i) {
        if (size < 8)
            return "Truncated artwork record.";
        uint32_t id = sd_u32(src), n = sd_u32(src + 4);
        src += 8;
        size -= 8;
        if (id >= BITMAPS + ICONS || a->edits[id])
            return "Duplicate or unknown bitmap ID.";
        uint32_t pixels = id < BITMAPS ? sd_u32(r->rows + ROW * id + 8) / 2 : 320;
        if (n != pixels || n > size || !valid_pixels(src, n))
            return "Invalid bitmap dimensions or pixels.";
        a->edits[id] = src;
        src += n;
        size -= n;
    }
    size_t total = a->boot_count + shutdown + a->saver_count;
    if (size != total * FRAME_PIXELS || !valid_pixels(src, size))
        return "Invalid animation frames.";
    a->boot = src;
    a->shutdown = src + a->boot_count * FRAME_PIXELS;
    a->saver = a->shutdown + shutdown * FRAME_PIXELS;
    return NULL;
}

/* Native bitmap words use the opposite polarity from the icon page data. */
static void encode_words(uint8_t *dst, const uint8_t *bits, uint32_t n) {
    for (uint32_t i = 0; i < n; ++i)
        dst[2*i] = dst[2*i+1] = bits[i] == '1' ? 255 : 0;
}

static void encode_icon(uint8_t *dst, const uint8_t *bits) {
    memset(dst, 0, ICON_SIZE);
    for (unsigned y = 0; y < 16; ++y)
        for (unsigned x = 0; x < 20; ++x)
            if (bits[y * 20 + x] == '0')
                dst[(y / 8) * 20 + x] |= (uint8_t)(1u << (y % 8));
}

static int apply_edits(const Resources *r, const Artwork *a, const uint8_t *stock,
                       uint8_t *work, uint8_t *edited) {
    for (unsigned i = 0; i < BITMAPS; ++i) {
        if (!a->edits[i])
            continue;
        const uint8_t *row = r->rows + ROW * i;
        encode_words(work + sd_u32(row + 12), a->edits[i], sd_u32(row + 8) / 2);
        edited[i] = 1;
    }
    /* A still or a deliberate blank replaces bitmap 1. Animated shutdown
     * instead has its own entries immediately after the embedded intro. */
    if (a->shutdown_count <= 1) {
        uint8_t *bitmap = work + sd_u32(r->rows + ROW + 12);
        if (a->shutdown_count == 0)
            memset(bitmap, 255, FRAME_PIXELS * 2);
        else
            encode_words(bitmap, a->shutdown, FRAME_PIXELS);
        edited[1] = 1;
    }
    static const uint8_t panels[ICONS][2] = {{6,148},{7,127},{3,0},{4,131},{5,130}};
    for (unsigned i = 0; i < ICONS; ++i) {
        const uint8_t *bits = a->edits[BITMAPS + i];
        if (!bits)
            continue;
        edited[BITMAPS + i] = 1;
        for (unsigned j = 0; j < 2 && panels[i][j]; ++j) {
            unsigned id = panels[i][j];
            const uint8_t *row = r->rows + ROW * id;
            uint32_t w = sd_u16(row), off = sd_u32(row + 12);
            if ((w != 30 && w != 128) || sd_u16(row + 2) != 32)
                return 0;
            uint8_t *dst = work + off;
            if (!edited[id]) {
                for (unsigned k = 0; k < 32 * w; ++k)
                    dst[2*k] = dst[2*k+1] = sd_u16(stock + off + 2*k) == 65535 ? 255 : 0;
            }
            for (unsigned y = 4; y < 23; ++y)
                memset(dst + 2 * (y*w + 3), 0, 24 * 2);
            for (unsigned y = 0; y < 16; ++y)
                for (unsigned x = 0; x < 20; ++x) {
                    unsigned pos = 2 * ((y + 6)*w + x + 5);
                    dst[pos] = dst[pos+1] = bits[y*20 + x] == '0' ? 255 : 0;
                }
            edited[id] = 1;
        }
    }
    return 1;
}

/* Fullscreen frames use four vertically packed page bytes per column. */
static void pack_frame(uint8_t *dst, const uint8_t *src, int native_words) {
    memset(dst, 0, SECTOR);
    for (unsigned y = 0; y < 32; ++y)
        for (unsigned x = 0; x < 128; ++x) {
            unsigned i = y * 128 + x;
            if (native_words ? sd_u16(src + i * 2) != 65535 : src[i] == '0')
                dst[4*x + y/8] |= (uint8_t)(1u << (y % 8));
        }
}

/* The section is at most 1 MiB: no more than 240 original bitmaps plus
 * 2048 distinct packed frames can fit. An open-addressed table remembers
 * the first directory entry for each payload. Compare bytes on collisions. */
static uint32_t pack_directory(const Resources *r, const Artwork *a, const uint8_t *work,
                               uint8_t *packed, uint32_t boot, uint32_t shutdown) {
    uint32_t count = BITMAPS + boot + shutdown + a->saver_count;
    uint32_t used = HEADER + ROW * count, first = sd_u32(r->rows + 12);
    if (used < first)
        used = first;
    if (count > UINT16_MAX || used > r->limit)
        return 0;
    memcpy(packed, work, HEADER + ROW * BITMAPS);
    sd_put32(packed + 16, count);
    memset(packed + HEADER + ROW * BITMAPS, 0, used - HEADER - ROW * BITMAPS);
    uint16_t slots[4096] = {0};
    for (uint32_t i = 0; i < count; ++i) {
        uint8_t *row = packed + HEADER + ROW * i;
        uint8_t frame[SECTOR];
        const uint8_t *payload;
        uint32_t n;
        if (i < BITMAPS) {
            const uint8_t *original = r->rows + ROW * i;
            n = sd_u32(original + 8);
            payload = work + sd_u32(original + 12);
        } else {
            uint32_t j = i - BITMAPS;
            const uint8_t *bits = j < boot ? a->boot + j * FRAME_PIXELS :
                j < boot + shutdown ? a->shutdown + (j - boot) * FRAME_PIXELS :
                a->saver + (j - boot - shutdown) * FRAME_PIXELS;
            pack_frame(frame, bits, 0);
            n = SECTOR;
            payload = frame;
            sd_put32(row, 128u | (32u << 16));
            sd_put32(row + 8, n);
        }
        uint32_t hash = 2166136261u;
        for (uint32_t j = 0; j < n; ++j)
            hash = (hash ^ payload[j]) * 16777619u;
        uint32_t slot = hash & 4095u;
        while (slots[slot]) {
            const uint8_t *prev = packed + HEADER + ROW * (slots[slot] - 1);
            if (sd_u32(prev + 8) == n && !memcmp(packed + sd_u32(prev + 12), payload, n)) {
                sd_put32(row + 12, sd_u32(prev + 12));
                break;
            }
            slot = (slot + 1) & 4095u;
        }
        if (!slots[slot]) {
            if (n > r->limit - used)
                return 0;
            memcpy(packed + used, payload, n);
            sd_put32(row + 12, used);
            slots[slot] = (uint16_t)(i + 1);
            used += n;
        }
    }
    return used;
}

static uint8_t *stream_intro(const Resources *r, const Artwork *a, const uint8_t *work,
                             ArtResult *result) {
    uint32_t prefix = a->flags & ART_REPLACE ? 0 : BITMAPS - INTRO_FIRST;
    uint32_t count = prefix + a->boot_count;
    uint8_t *file = calloc(count + 1, SECTOR);
    if (!file)
        return NULL;
    memcpy(file, "SDB1", 4);
    sd_put32(file + 4, count);
    sd_put32(file + 8, a->period);
    if (a->flags & ART_SKIP) {
        file[12] = a->flags & ART_VOLUME ? 12 : 64;
        file[13] = (a->flags & ART_BOOST) != 0;
    }
    for (uint32_t i = 0; i < count; ++i) {
        const uint8_t *src = i < prefix ?
            work + sd_u32(r->rows + ROW * (INTRO_FIRST + i) + 12) :
            a->boot + (i - prefix) * FRAME_PIXELS;
        pack_frame(file + (i + 1) * SECTOR, src, i < prefix);
    }
    result->sidecar_frames = count;
    return file;
}

const char *art_compile(uint8_t *image, const uint8_t *stock, size_t size,
                        const uint8_t *input, size_t input_size, ArtResult *out) {
    Resources r;
    Artwork a = {0};
    ArtResult result = {0};
    if (!out)
        return "Missing artwork result.";
    *out = result;
    if (!image || !stock || !input || !resources(stock, size, &r))
        return "Invalid ECHO NANO artwork resources.";
    const char *error = parse_art(&r, input, input_size, &a);
    if (error)
        return error;
    uint32_t shutdown = a.shutdown_count == UINT32_MAX || a.shutdown_count < 2 ?
                        0 : a.shutdown_count;
    uint8_t *work = malloc(r.limit), *packed = NULL;
    if (!work)
        return "Cannot allocate bitmap workspace.";
    memcpy(work, image + r.base, r.limit);
    if (!apply_edits(&r, &a, stock + r.base, work, result.edited)) {
        error = "Unexpected submenu panel geometry.";
        goto cleanup;
    }
    if (a.boot_count || shutdown || a.saver_count) {
        packed = malloc(r.limit);
        if (!packed) {
            error = "Cannot allocate animation directory.";
            goto cleanup;
        }
        result.directory_size = pack_directory(&r, &a, work, packed, a.boot_count, shutdown);
        if (!result.directory_size && a.boot_count) {
            if (shutdown || a.saver_count)
                result.directory_size = pack_directory(&r, &a, work, packed, 0, shutdown);
            if ((!shutdown && !a.saver_count) || result.directory_size) {
                result.sidecar = stream_intro(&r, &a, work, &result);
                if (!result.sidecar) {
                    error = "Cannot allocate SNOWBOOT.BIN.";
                    goto cleanup;
                }
            }
        }
        if (!result.directory_size && !result.sidecar) {
            error = "Shutdown and screensaver artwork exceed the embedded image storage.";
            goto cleanup;
        }
    }
    /* Commit only after the complete project fits. Preserve bytes after the
     * repacked payload, including any original bitmap edits in that range. */
    memcpy(image + r.base, work, r.limit);
    if (result.directory_size)
        memcpy(image + r.base, packed, result.directory_size);
    for (unsigned i = 0; i < ICONS; ++i)
        if (a.edits[BITMAPS + i])
            encode_icon(image + r.icon_offsets[i], a.edits[BITMAPS + i]);
    *out = result;
cleanup:
    free(work);
    free(packed);
    return error;
}
