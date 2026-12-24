/* V3 menu compiler. Menu identities survive reordering, icon edits and
 * hiding siblings. Settings use the same linked rows in all 21 languages. */
#include "engine.h"
#include "features.inc"

static uint8_t *language(uint8_t *image, unsigned index) {
    uint8_t *base = image + sd_u32(image + 0xf8);
    return base + sd_u32(base + 2 + 4 * index);
}

static const char *settings(uint8_t *image, const SDProject *p, unsigned menu) {
    static const unsigned music[] = {0xf1, 0xfa, 0x103, 0x109, 0x10a, 0x10b, 0x10e};
    static const unsigned system[] = {0x124, 0x136, 0x75, 0x146, 0x15c, 0x15d, 0x15e, 0x15f, 0x160};
    const unsigned *ids = menu == 3 ? music : system;
    unsigned parent = menu == 3 ? 0xf0 : 0x123;
    unsigned slots = menu == 3 ? 7 : 9;
    unsigned children[12], count = 0;
    for (unsigned i = 0; i < slots; ++i)
        if (p->rows[menu][i]) children[count++] = ids[i];
    if (menu == 3 && count == 6 && !p->gapless) return NULL;
    if (!count && p->enabled[menu] && !(menu == 4 && p->saver))
        return "Keep at least one item in an enabled settings menu, or remove that menu.";
    if (menu == 4 && !p->custom) {
        unsigned pos = p->rows[4][0] + p->rows[4][1];
        memmove(children + pos + 1, children + pos, (count - pos) * sizeof(*children));
        children[pos] = 0x143;  /* Stock knob settings. */
        ++count;
    }
    if (menu == 4 && p->saver) {
        sd_apply(image, saver_menu[p->brightness]);
        unsigned pos = p->rows[4][0];
        memmove(children + pos + 1, children + pos, (count - pos) * sizeof(*children));
        children[pos] = 0x113;
        ++count;
    }
    for (unsigned lang = 0; lang < 21; ++lang) {
        uint8_t *base = language(image, lang);
        uint8_t *root = base + parent * 258;
        unsigned n = sd_u16(root + 14);
        if (sd_u16(root) != parent || n > 21) return "Invalid V3 settings tree.";
        if (n < slots) n = slots;
        if (n < count) n = count;
        sd_put16(root + 6, count ? children[0] : 0xffff);
        sd_put16(root + 14, count);
        for (unsigned i = 0; i < n; ++i) {
            sd_put16(root + 16 + i * 2, i < count ? children[i] : 0xffff);
            if (i >= count) continue;
            uint8_t *row = base + children[i] * 258;
            if (sd_u16(row) != children[i]) return "Unexpected V3 setting ID.";
            sd_put16(row + 4, i);
            sd_put16(row + 8, i ? children[i - 1] : 0xffff);
            sd_put16(row + 10, i + 1 < count ? children[i + 1] : 0xffff);
        }
    }
    return NULL;
}

typedef struct {
    uint8_t count, ids[6], slot[6];
} Carousel;

static const char *main_menu(uint8_t *image, const SDProject *p, Carousel *menu) {
    static const uint32_t icons[] = {0x03072f63, 0x03072f13, 0x03072ec3,
                                     0x03072eeb, 0x03072f3b, 0x0307a86c};
    memset(menu->slot, 255, sizeof menu->slot);
    unsigned n = 0;
    for (unsigned i = 0; i < 6; ++i) {
        uint8_t id = p->order[i];
        if (p->enabled[id]) {
            menu->slot[id] = (uint8_t)n;
            menu->ids[n++] = id;
        }
    }
    if (!n) return "Keep at least one main menu enabled.";
    menu->count = (uint8_t)n;
    unsigned initial = p->home == 255 ? menu->slot[2] : menu->slot[p->home];
    if (initial == 255) initial = 0;
    if (p->custom) sd_put32(sd_addr(image, 0, 0x03004100), initial);
    if (!p->memory) sd_put32(sd_addr(image, 21, 0x0307a76c), 0x80082000 | initial);
    if (n == 5 && !memcmp(menu->ids, (uint8_t[]){0,1,2,3,4}, 5)) return NULL;

    uint8_t *rows = sd_addr(image, 21, 0x0300e6c0);
    uint8_t *routes = sd_addr(image, 21, 0x0307ae84);
    uint8_t old[48], destinations[6];
    memcpy(old, rows, 48);
    memcpy(destinations, routes, 5);
    destinations[5] = 0x0b;
    memset(rows, 0, 40);
    uint8_t *table = p->shuffle ? sd_addr(image, 21, 0x0307a854) : sd_addr(image, 0, 0x03004164);
    if (p->shuffle) sd_put32(sd_addr(image, 21, 0x0307b828), 0x0307a854);
    for (unsigned i = 0; i < 5u + p->shuffle; ++i) {
        unsigned id = menu->ids[i < n ? i : n - 1];
        sd_put32(table + 4*i, icons[id]);
        if (i >= n) continue;
        memcpy(rows + 8*i, old + 8*id, 8);
        rows[8*i+1] = (uint8_t)i;
        if (id == 5) sd_put32(rows + 8*i + 4, 0x00850000);
        routes[i] = destinations[id];
    }
    unsigned max = n - 1, prev = max ? max - 1 : 0;
    sd_put16(sd_addr(image,21,0x0307b100), 0x2200 + max);
    sd_put16(sd_addr(image,21,0x0307b2c0), 0x2800 + max);
    sd_put16(sd_addr(image,21,0x0307b680), 0x2a00 + max);
    sd_put16(sd_addr(image,21,0x0307b6c2), 0x2a00 + prev);
    sd_put16(sd_addr(image,21,0x0307b786), 0x2800 + max);
    sd_put16(sd_addr(image,21,0x0307b7a0), 0x2800 + prev);
    if (menu->slot[2] != 255)
        sd_put16(sd_addr(image,21,0x0307b032), 0x2100 + menu->slot[2]);
    else
        sd_put16(sd_addr(image,21,0x0307b028), 0xe00d);
    return NULL;
}

static unsigned library_mask(const SDProject *p, unsigned index) {
    /* Persistent project checkbox indices in the player's display order. */
    static const int keys[] = {0,1,-1,2,8,3,4,5,6,9,7};
    unsigned mask = 0;
    for (unsigned i = 0; i < 11; ++i)
        if (keys[i] < 0 ? !p->hide_favorites : p->rows[index][keys[i]]) mask |= 1u << i;
    return mask;
}

static void shuffle_menu(uint8_t *image, const SDProject *p, const Carousel *menu) {
    sd_apply(image, shuffle);
    if (menu->count == 6) sd_apply(image, six_slots);
    sd_addr(image, 21, 0x0307a89c)[6] = menu->slot[5];
    uint8_t *icon = sd_addr(image, 21, 0x0307a86c);
    memset(icon, 0, 40);
    for (unsigned i = 0; i < 320; ++i)
        if (p->shuffle_icon[i] == '0') icon[(i / 160) * 20 + i % 20] |= (uint8_t)(1u << (i / 20 % 8));
}

const char *sd_features(uint8_t *image, const SDProject *p, int *screen_action) {
    sd_apply(image, labels);
    if (p->uac) sd_apply(image, charging);
    if (p->gapless || p->trim)
        sd_apply(image, p->gapless ? (p->trim ? audio_3 : audio_1) : audio_2);
    Carousel menu = {0};
    const char *error = settings(image, p, 3);
    if (!error) error = settings(image, p, 4);
    if (!error) error = main_menu(image, p, &menu);
    if (error) return error;
    int context = p->custom;
    if (!p->stock_library) {
        unsigned library = library_mask(p, 1), playback = library_mask(p, 2);
        if (!library || !playback) return "Keep at least one item in each library list.";
        sd_apply(image, scanner);
        sd_apply(image, library_views);
        if (!p->custom && library != playback) {
            sd_apply(image, library_context);
            context = 1;
        }
        uint8_t *init = sd_addr(image, 22, 0x0307a84c);
        sd_movw(init + 12, library);
        init[16] = menu.slot[2];
        sd_movw(init + 20, playback);
        sd_apply(image, resume);
    }
    if (p->refresh) sd_apply(image, p->internal ? refresh_flash : refresh_tf);
    if (p->clocks) sd_apply(image, decoderClocks);
    if (p->idle) sd_apply(image, idleSleep);
    if (p->wheel) sd_apply(image, wheelPolling);
    if (!p->rows[0][0] && !p->rows[0][1])
        return "Keep at least one storage root available for file and folder navigation.";
    if (!p->rows[0][0]) sd_apply(image, browser_tf);
    if (!p->rows[0][1]) sd_apply(image, browser_flash);
    if (p->custom && (error = sd_controls(image, p, screen_action))) return error;
    if (!p->stock_library || p->refresh) sd_apply(image, context ? notice_1 : notice_0);
    if (p->shuffle) shuffle_menu(image, p, &menu);
    if (p->wide) sd_apply(image, wide_menus);
    if (p->short_label) {
        uint8_t *base = language(image, 2);
        static const uint16_t text[] = {'A','l','w','a','y','s',' ','O','n'};
        uint8_t *field = base + 303 * 258 + 58;  /* Screen Always On */
        memset(field, 0, 200);
        for (unsigned i = 0; i < sizeof text / sizeof text[0]; ++i) sd_put16(field + i*2, text[i]);
    }
    return NULL;
}
