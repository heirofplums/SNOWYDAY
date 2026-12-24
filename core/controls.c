/* Link the V3 gesture readers and compile their per-environment action tables. */
#include "engine.h"
#include "controls.inc"

enum Environment { MENU, PLAYBACK, SCROLL, CONFIRM, ENV_COUNT };
enum Action {
    NONE, SELECT, BACK, PREVIOUS, NEXT, PLAY_PAUSE, REPEAT_MODE,
    PREVIOUS_TRACK, NEXT_TRACK, VOLUME_UP, VOLUME_DOWN,
    DAC_CHARGE = 13, FAVORITE, SCREEN,
    /* These wire values preserve the distinction until the table is built. */
    PREVIOUS_ITEM, NEXT_ITEM, DECREASE, INCREASE, DEFAULT_ACTION = 255
};
enum LockMode { STANDARD, SELECTED, WAKE };
enum Gesture { SELECT_HOLD = 2, UP_PRESS, UP_HOLD = 5, DOWN_PRESS, DOWN_HOLD = 8,
               COUNTERCLOCKWISE, CLOCKWISE };

static int valid_action(uint8_t action, unsigned env)
{
    return action <= VOLUME_DOWN || (action == FAVORITE && env == PLAYBACK) ||
           (action >= SCREEN && action <= INCREASE);
}

static uint8_t resolve(uint8_t action, unsigned env)
{
    switch (action) {
        case PREVIOUS_ITEM: return env == SCROLL ? BACK : PREVIOUS;
        case NEXT_ITEM:     return env == SCROLL ? SELECT : NEXT;
        case DECREASE:      return PREVIOUS;
        case INCREASE:      return NEXT;
        default:            return action;
    }
}

static int navigation(uint8_t code)
{
    return code == PREVIOUS || code == NEXT;
}

/* V3 row offsets 0..2 are Select, 3..8 are the two rocker ends and 9..10
 * are wheel turns. Auxiliary slots are shared with the DAC and limit screen. */
static int compile_row(uint8_t *row, const SDProject *p, unsigned env, int *screen)
{
    static const uint8_t defaults[2][11] = {
        {SELECT, NONE, BACK, NEXT, NONE, NEXT, PREVIOUS, NONE, PREVIOUS, PREVIOUS, NEXT},
        {PLAY_PAUSE, REPEAT_MODE, BACK, VOLUME_UP, NONE, VOLUME_UP, VOLUME_DOWN,
         FAVORITE, VOLUME_DOWN, PREVIOUS_TRACK, NEXT_TRACK}
    };
    /* Removing the power gesture also removes it as a possible wake gesture. */
    static const unsigned reserved[] = {11, SELECT_HOLD, DOWN_HOLD, UP_HOLD};
    *screen = 0;
    for (unsigned i = 0; i < 11; ++i) {
        uint8_t code = p->bindings[env][i];
        if (code != DEFAULT_ACTION && !valid_action(code, env)) return 0;
        if (i >= COUNTERCLOCKWISE && code == SCREEN) return 0;
        if (i == reserved[p->shutdown]) code = NONE;
        if (code == SCREEN) *screen = 1;
        if (env == SCROLL && (i == UP_HOLD || i == DOWN_HOLD) &&
            (code == DEFAULT_ACTION || code == NONE) &&
            (row[i-2] == SELECT || row[i-2] == BACK))
            code = row[i-2];
        row[i] = code == DEFAULT_ACTION ? defaults[env == PLAYBACK][i] : resolve(code, env);
    }
    for (unsigned side = 0; side < 2; ++side) {
        unsigned press = side ? DOWN_PRESS : UP_PRESS;
        uint8_t held = row[press+2];
        /* A slightly long navigation tap still moves once. The subsequent
         * repeat slots retain the original hold, so NONE cannot auto-repeat. */
        if (env != PLAYBACK && held == NONE && navigation(row[press]))
            row[press+2] = row[press];
        if (held == SCREEN || (env == SCROLL && (held == SELECT || held == BACK)))
            continue;
        if (env != CONFIRM || !navigation(held)) row[14+side] = held;
    }
    return 1;
}

const char *sd_controls(uint8_t *image, const SDProject *p, int *screen_action)
{
    uint8_t table[ENV_COUNT][16] = {{0}};
    uint8_t press[ENV_COUNT], hold[ENV_COUNT], second[ENV_COUNT];
    int other_screen[ENV_COUNT], alternate = 0, remap = 0;
    *screen_action = 0;
    if (!p->custom) return NULL;
    if (p->shutdown > 3 || (!p->shutdown && !p->safeguard))
        return "Assign a valid shutdown button and safeguard.";
    if (p->softlock > WAKE || p->safeguard > 1 || p->volume > 1 ||
        p->play_pause > 1 || p->tracks > 1)
        return "Invalid screen or shutdown settings.";
    const int moved = p->shutdown != 0;
    const int early_back = moved && p->hold[PLAYBACK] == BACK;
    int shared = early_back || p->softlock != STANDARD;
    for (unsigned env = 0; env < ENV_COUNT; ++env) {
        if (!compile_row(table[env], p, env, &other_screen[env]))
            return "Invalid gesture assignment.";
        uint8_t tap = p->press[env] == DEFAULT_ACTION ? SCREEN : p->press[env];
        if (!valid_action(tap, env) || !valid_action(p->doubles[env], env) ||
            !valid_action(p->hold[env], env)) return "Invalid power button action.";
        press[env] = resolve(tap, env);
        second[env] = resolve(p->doubles[env], env);
        hold[env] = moved ? resolve(p->hold[env], env) : NONE;
        alternate |= other_screen[env];
        remap |= press[env] != SCREEN;
        shared |= second[env] != NONE;
    }
    /* The limit dial follows the direction toggle, except when its direction
     * has been explicitly assigned as INCREASE or DECREASE. */
    for (unsigned i = 0; i < 2; ++i) {
        unsigned slot = COUNTERCLOCKWISE + i;
        uint8_t code = table[SCROLL][slot], raw = p->bindings[SCROLL][slot];
        if (p->reverse && navigation(code) && raw != INCREASE && raw != DECREASE)
            code = code == NEXT ? PREVIOUS : NEXT;
        table[MENU][11+i] = code;
    }
    table[SCROLL][11] = SELECT;
    table[SCROLL][12] = p->uac ? NONE : DAC_CHARGE;
    table[SCROLL][13] = BACK;

    sd_apply(image, ctl_init);
    sd_apply(image, ctl_base);
    if (p->memory) sd_apply(image, ctl_memory);
    if (p->shuffle) sd_apply(image, ctl_shuffle);
    memcpy(sd_addr(image, 0, CTL_BINDINGS), table, sizeof(table));

    *screen_action = alternate || moved || shared;
    if (*screen_action)
        sd_apply(image, (p->saver ? ctl_screen_1 : ctl_screen_0)[p->softlock]);
    uint8_t *power = sd_addr(image, 0, CTL_POWER);
    if (shared) {
        /* Dark-display policy index: standard, eight action masks, wake. */
        unsigned mask = p->volume | (p->play_pause << 1) | (p->tracks << 2);
        unsigned policy = p->softlock == SELECTED ? 1 + mask : p->softlock == WAKE ? 9 : 0;
        sd_apply(image, moved ? ctl_double_hold : ctl_double);
        sd_apply(image, (p->saver ? ctl_dark_1 : ctl_dark_0)[policy]);
        if (p->softlock == WAKE) sd_apply(image, ctl_wake);
        if (p->softlock == SELECTED && p->volume)
            sd_apply(image, p->saver ? ctl_popup_1 : ctl_popup_0);
        for (unsigned env = 0; env < ENV_COUNT; ++env) {
            power[4*env] = press[env];
            power[4*env+1] = second[env];
            power[4*env+2] = hold[env];
            power[4*env+3] = !other_screen[env] && hold[env] != SCREEN && second[env] != SCREEN;
        }
    } else if (moved || remap) {
        sd_apply(image, moved ? ctl_hold : alternate ? ctl_tap_alias : ctl_tap);
        for (unsigned env = 0; env < ENV_COUNT; ++env) {
            int wake_bound = other_screen[env] || hold[env] == SCREEN;
            power[env] = press[env] | (wake_bound && press[env] != SCREEN ? 128 : 0);
            if (moved) power[env+4] = hold[env] | (hold[env] != SCREEN ? 128 : 0);
        }
    } else if (alternate) {
        sd_apply(image, ctl_alias);
    }
    if (moved) {
        unsigned scan = 4u * (p->shutdown - 1u) + 2u * p->safeguard + early_back;
        sd_apply(image, ctl_scanners[scan]);
    } else {
        sd_apply(image, ctl_knob);
    }
    return NULL;
}
