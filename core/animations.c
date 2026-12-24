/* Install the V3 player routines with the actual frame ranges and timing.
 * freeze_animations.py verifies the immediate fields before emitting them. */
#include "engine.h"
#include "art.h"
#include "animations.inc"

static void intro_loop(uint8_t *image, uint32_t flags, uint32_t period,
                       uint32_t boot, unsigned timed) {
    int replace = (flags & ART_REPLACE) != 0;
    int skip = (flags & ART_SKIP) != 0;
    int boost = skip && (flags & ART_BOOST);
    if (replace || timed)
        sd_apply(image, anim_suppress_logo);
    if (replace && !boot) {
        sd_apply(image, anim_empty_intro);
        return;
    }
    sd_apply(image, boost ? anim_boost : skip ? anim_skip : anim_plain);
    *sd_addr(image, 0, 0x03050628) = replace ? 240 : timed ? 204 : 205;
    sd_movw(sd_addr(image, 0, skip ? 0x0305062a : 0x03050638), period);
    uint32_t last_field = boost ? 0x0305064a : skip ? 0x03050648 : 0x03050642;
    sd_movw(sd_addr(image, 0, last_field), 239 + boot);
    if (skip) {
        *sd_addr(image, 0, 0x03050320) = flags & ART_VOLUME ? 12 : 64;
        if (boost)
            *sd_addr(image, 0, 0x03050332) = (uint8_t)((period + 2) / 5);
    }
}

const char *sd_animations(uint8_t *image, const SDProject *p, const uint8_t *art,
                          const ArtResult *result, int screen_action) {
    uint32_t boot = sd_u32(art + 8), shutdown = sd_u32(art + 12);
    uint32_t saver = sd_u32(art + 16), period = sd_u32(art + 20), flags = sd_u32(art + 24);
    unsigned shutdown_ms = sd_u16(p->shutdown_ms), rate = sd_u16(p->saver_rate);
    if (shutdown == UINT32_MAX || shutdown < 2)
        shutdown = 0;
    if (result->sidecar_frames)
        boot = 0;
    if (boot + shutdown + saver > UINT16_MAX - 240u ||
        ((boot || shutdown || saver) != (result->directory_size != 0)))
        return "Animation directory does not match the project.";
    if (shutdown && (shutdown_ms < 17 || shutdown_ms > 1000))
        return "Invalid shutdown timing.";
    if (saver && (p->brightness < 1 || p->brightness > 5 || rate < 100 || rate > 6000))
        return "Invalid screensaver settings.";
    if (result->directory_size)
        sd_apply(image, anim_renderer);
    if (shutdown) {
        sd_apply(image, anim_shutdown);
        sd_movw(sd_addr(image, 0, 0x0306508a), 240 + boot);
        sd_movw(sd_addr(image, 0, 0x0306508e), shutdown);
        sd_movw(sd_addr(image, 0, 0x03065092), shutdown_ms);
    }
    if (result->sidecar_frames) {
        /* SNOWBOOT.BIN already contains every retained frame. Suppress
         * both native logo draws without disturbing the updater scan. */
        sd_apply(image, anim_suppress_logo);
        sd_apply(image, anim_empty_intro);
        sd_apply(image, anim_external);
    } else if (boot || (flags & (ART_REPLACE | ART_SKIP)) || shutdown || saver || p->boot_timed) {
        intro_loop(image, flags, period, boot, p->boot_timed);
    }
    if (saver) {
        uint32_t first = 240 + boot + shutdown;
        int buffered = p->gapless || p->trim;
        sd_apply(image, saver == 1 ? anim_saver_still :
                        buffered ? anim_saver_buffered : anim_saver_loop);
        if (!screen_action)
            sd_apply(image, anim_saver_no_action);
        *sd_addr(image, 0, 0x03073116) = (uint8_t)(p->brightness - 1);
        sd_movw(sd_addr(image, 0, 0x03073140), first);
        sd_movw(sd_addr(image, 0, 0x0307315c), first + saver);
        sd_movw(sd_addr(image, 0, 0x03073164), first);
        if (saver > 1)
            sd_movw(sd_addr(image, 0, 0x0307319c), rate);
    }
    return NULL;
}
