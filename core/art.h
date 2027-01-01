#ifndef SNOWYDAY_ART_H
#define SNOWYDAY_ART_H

#include <stddef.h>
#include <stdint.h>

typedef struct {
    uint32_t width, height, offset, size;
} ArtDescriptor;

/* Enumerate the same verified stock resources used by art_compile(). */
int art_inventory(const uint8_t *stock, size_t size, ArtDescriptor rows[245]);

/* ART1 payload, all integers u32 little-endian.
 *   "ART1", n_assets, n_boot, n_shutdown, n_saver, boot_period_ms, flags
 *   n_assets records of (asset_id, pixel_count, pixels)
 *   n_boot, n_shutdown and n_saver frames in that order, 4096 pixels each
 * A pixel is ASCII '0' (lit) or '1' (dark), row-major. UINT32_MAX shutdown
 * count means absent. Zero means the user explicitly cleared the artwork.
 * Flags: 1 replace stock intro, 2 allow skip, 4 volume key, 8 wheel boost.
 */
enum {
    ART_REPLACE = 1, ART_SKIP = 2, ART_VOLUME = 4, ART_BOOST = 8
};

typedef struct {
    uint32_t directory_size;   /* bytes rewritten from ROCK26IMAGERES, or 0 */
    uint32_t sidecar_frames;   /* includes stock frames for appended intros */
    uint8_t *sidecar;          /* free() after writing 512 * (frames + 1) bytes */
    uint8_t edited[245];       /* includes automatically mirrored submenu icons */
} ArtResult;

/* The caller authenticates the V3 stock image before applying any patches.
 * On error returns a static message and leaves image unchanged. */
const char *art_compile(uint8_t *image, const uint8_t *stock, size_t size,
                        const uint8_t *input, size_t input_size, ArtResult *out);

#endif
