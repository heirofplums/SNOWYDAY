#ifndef SNOWYDAY_ENGINE_H
#define SNOWYDAY_ENGINE_H

#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "art.h"

/* SDC2 is a local wire format, never stored in a .snowyday project.
 * Only bytes here: no platform-specific alignment, padding or pointers. */
typedef struct {
    uint8_t magic[4];
    uint8_t custom, memory, reverse, hide_favorites, short_label;
    uint8_t uac, gapless, trim, refresh, internal, wide, saver, stock_library;
    uint8_t clocks, idle, wheel;
    uint8_t safeguard, volume, play_pause, tracks, boot_timed;
    uint8_t shutdown, softlock, brightness, home, shuffle;
    uint8_t shutdown_ms[2], saver_rate[2];
    uint8_t order[6], enabled[6], rows[6][10];
    uint8_t press[4], doubles[4], hold[4], bindings[4][11];
    uint8_t shuffle_icon[320];
} SDProject;

#define SD_IMAGE_SIZE 11534340u
#define SD_CODE_END   10862592u
typedef struct {
    uint32_t offset, length;
    const uint8_t *bytes;
} SDPatch;

static inline uint16_t sd_u16(const uint8_t *p) {
    return (uint16_t)(p[0] | (uint16_t)p[1] << 8);
}
static inline uint32_t sd_u32(const uint8_t *p) {
    return sd_u16(p) | (uint32_t)sd_u16(p + 2) << 16;
}
static inline void sd_put16(uint8_t *p, unsigned v) {
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
}
static inline void sd_put32(uint8_t *p, uint32_t v) {
    sd_put16(p, v);
    sd_put16(p + 2, v >> 16);
}
/* Replace only the split Thumb-2 imm16 field. Preserve the opcode and Rd. */
static inline void sd_movw(uint8_t *p, unsigned v) {
    sd_put16(p, (sd_u16(p) & 0xfbf0u) | ((v >> 1) & 0x400u) | ((v >> 12) & 15u));
    sd_put16(p + 2, (sd_u16(p + 2) & 0x8f00u) | ((v << 4) & 0x7000u) | (v & 255u));
}
void sd_apply(uint8_t *image, const SDPatch *object);
uint8_t *sd_addr(uint8_t *image, unsigned module, uint32_t address);
const char *sd_controls(uint8_t *image, const SDProject *p, int *screen_action);
const char *sd_features(uint8_t *image, const SDProject *p, int *screen_action);
const char *sd_animations(uint8_t *image, const SDProject *p, const uint8_t *art,
                          const ArtResult *result, int screen_action);
#endif
