/* The candidate runs in a fresh ARM VM per gesture. Supply physical key
 * masks and stub OLED I/O only at the hardware boundary. */
#include "power_check.h"
#include "check_vm.h"

enum {
    POLL = 0x0306772a, SCAN_END = 0x0306784a, KNOB_WINDOW = 0x030677ba,
    PENDING = 0x0300c178, TICKS = 0x0300c170, ASLEEP = 0x0300c800,
    ORIENTATION = 0x0300bedc, INPUT = 0x0300c090, FLAGS = 0x0300c0ac,
    SAVER_PREF = 0x0300c3ec, SAVER_STATE = 0x03073178, BUTTON_STATE = 0x0300bec0,
    KNOB = 1, SELECT = 64, HOLD = 20, PRIMARY = 156, EMERGENCY = 400,
    POPUP = 0x03051738, MARK = 0x030516a0, POPUP_CALL = 0x03064f48,
    SLEEP_EVENT = 0x17, WAKE_EVENT = 0x19, PAUSE_EVENT = 0x1b7,
    VOLUME_UP = 0x1d6, VOLUME_DOWN = 0x1d7, BACK_KEY = 0x20000040,
    PLAYBACK = 1, SCROLL = 2, CONFIRM = 3, SCREEN = 15,
    LOCK_SELECTED = 1, LOCK_WAKE = 2
};
static const unsigned modules[] = {21,27,32,31};
static const unsigned shutdown_mask[] = {KNOB,SELECT,8,4};
static const uint32_t events[] = {0,0,0,0,0,PAUSE_EVENT,0x113,0x1b5,0x1b6,VOLUME_UP,VOLUME_DOWN};

static void store8(VM *m, uint32_t address, uint8_t value) {
    if (uc_mem_write(m->cpu,address,&value,1)) m->failed=1;
}

static void poll(VM *m, uint32_t mask) {
    m->physical=mask;
    vm_write(m,TICKS,vm_read(m,TICKS)+2);
    vm_call(m,POLL,0);
}

/* Consume the scanner output before the player UI handles it. */
static int scan(VM *m, uint32_t mask, unsigned count, uint32_t expected) {
    while (count-- && !m->failed) {
        poll(m,mask);
        uint32_t flags=vm_read(m,FLAGS);
        if (flags&1) {
            vm_write(m,FLAGS,flags&~1u);
            uint32_t raw=vm_read(m,INPUT);
            if (raw) {
                if (raw!=expected) return 0;
                expected=0;
            }
        }
    }
    return !m->failed && !expected;
}

static int scanner(uint8_t *image, unsigned mask, int rotated, int safeguard) {
    VM m;
    if (!vm_init(&m,image,21,0)) return 0;
    vm_write(&m,ORIENTATION,!rotated);
    unsigned threshold=mask==KNOB ? EMERGENCY : PRIMARY;
    uint32_t down=0x10000000|mask, release=0x40000000|mask;
    uint32_t hold=mask==KNOB ? 0x20000001 : 0;
    int ok=scan(&m,mask,threshold+1,0) && scan(&m,0,1,0) && !vm_read(&m,PENDING) &&
           scan(&m,mask,HOLD-1,down) && scan(&m,0,1,release) &&
           scan(&m,mask,HOLD,down) && scan(&m,0,1,hold) && !vm_read(&m,PENDING) &&
           scan(&m,mask,threshold-1,down) && !vm_read(&m,PENDING);
    if (mask==KNOB && !safeguard) {
        ok=ok && scan(&m,mask,32,0) && scan(&m,0,1,hold) && !vm_read(&m,PENDING);
    } else {
        ok=ok && scan(&m,mask,1,0) && vm_read(&m,PENDING)==2;
        vm_write(&m,PENDING,0);
        ok=ok && scan(&m,mask,threshold+1,0) && scan(&m,0,1,0) && !vm_read(&m,PENDING);
    }
    vm_close(&m);
    return ok && !m.failed;
}

/* Native tap and hold thresholds differ between factory and custom layouts.
 * For unmoved shutdown, the threshold byte must be the only modification. */
static int native_scanner(const uint8_t *stock, const uint8_t *image, int custom) {
    const uint8_t *mod=stock+0x208;
    uint32_t load=sd_u32(mod), base=sd_u32(stock+0x200), start=sd_u32(mod+4);
    if (load<base || POLL<start) return 0;
    uint64_t off=512ULL+(load-base)+(POLL-start);
    if (off>SD_CODE_END-(SCAN_END-POLL)) return 0;
    for (unsigned i=0; i<SCAN_END-POLL; ++i) {
        unsigned expected=custom && POLL+i==KNOB_WINDOW ? PRIMARY-1 : stock[off+i];
        if (image[off+i]!=expected) return 0;
    }
    return 1;
}

static unsigned action(unsigned code, unsigned env) {
    switch (code) {
    case 16: return env==SCROLL ? 2 : 3;
    case 17: return env==SCROLL ? 1 : 4;
    case 18: return 3;
    case 19: return 4;
    default: return code;
    }
}

static unsigned binding(const SDProject *p, unsigned env, unsigned slot) {
    static const int reserved[4] = {-1,2,8,5};
    static const uint8_t normal[11] = {1,0,2,4,0,4,3,0,3,3,4};
    static const uint8_t playback[11] = {5,6,2,9,0,9,10,14,10,7,8};
    if ((int)slot==reserved[p->shutdown]) return 0;
    unsigned code=p->bindings[env][slot];
    if (code==255) return (env==PLAYBACK ? playback : normal)[slot];
    return action(code,env);
}

static int alternate_screen(const SDProject *p, unsigned env) {
    if (p->doubles[env]==SCREEN || (p->shutdown && p->hold[env]==SCREEN)) return 1;
    for (unsigned slot=0; slot<9; ++slot)
        if (binding(p,env,slot)==SCREEN) return 1;
    return 0;
}

static unsigned dark_event(const SDProject *p, unsigned code) {
    if (code==SCREEN || p->softlock==LOCK_WAKE) return WAKE_EVENT;
    if (p->softlock!=LOCK_SELECTED) return 0;
    if ((code==5 && p->play_pause) || ((code==7 || code==8) && p->tracks) ||
        ((code==9 || code==10) && p->volume)) return events[code];
    return 0;
}

static int single_event(const VM *m, uint32_t event) {
    return !m->failed && !m->favorites && !m->nwindows &&
           (event ? m->nevents==1 && m->events[0]==event : !m->nevents);
}

typedef struct {
    VM m;
    unsigned nkeys, number;
    uint32_t first_key, origin;
    int raw_knob;
} Trace;

static void trace_io(uc_engine *cpu, uint64_t addr, uint32_t size, void *info) {
    (void)size;
    Trace *t=info;
    if (addr==0x0306b9a0) {
        if (uc_reg_read(cpu,UC_ARM_REG_LR,&t->origin)) t->m.failed=1;
        t->number++;
    } else vm_ret(&t->m,0);
}

static int context(VM *m, uint8_t *image, unsigned env, int sleeping) {
    if (!vm_init(m,image,modules[env],0)) return 0;
    if (env==CONFIRM) m->caller=0x03058a92;
    vm_write(m,ASLEEP,sleeping);
    return 1;
}

static unsigned pulse(unsigned i, unsigned duration, int twice, unsigned mask) {
    if (i && i<=duration) return mask;
    if (twice && i>duration+3 && i<=2*duration+3) return mask;
    return 0;
}

static int physical(Trace *trace, uint8_t *image, const SDProject *p,
                    unsigned env, unsigned mask, unsigned duration, int twice,
                    int asleep, int saver, int paused, unsigned threshold) {
    static const unsigned hooks[]={0x03057a50,0x030653f8,0x0306b9a0};
    memset(trace,0,sizeof(*trace));
    VM *m=&trace->m;
    trace->raw_knob=1;
    if (!context(m,image,env,asleep)) return 0;
    if (saver) { store8(m,SAVER_PREF,0); vm_write(m,SAVER_STATE+4,240); }
    uint16_t pause=(uint16_t)paused;
    if (uc_mem_write(m->cpu,0x0300c010,&pause,2)) m->failed=1;
    vm_write(m,0x0300c868,1);
    vm_write(m,0x0300c86c,2);
    for (unsigned j=0; j<3; ++j) {
        uc_hook h;
        if (uc_hook_add(m->cpu,&h,UC_HOOK_CODE,trace_io,trace,hooks[j],hooks[j])) m->failed=1;
    }
    const int early=p->shutdown && p->hold[PLAYBACK]==2 && env==PLAYBACK &&
                    mask==KNOB && duration>=HOLD && !asleep;
    for (unsigned i=0; i<=24+(twice ? 2*duration+3 : duration) && !m->failed; ++i) {
        uint32_t key=vm_tick(m,pulse(i,duration,twice,mask));
        if (key&0x0fffffff) {
            if (!trace->nkeys++) trace->first_key=key;
            if ((key&0x0fffffff)!=KNOB) trace->raw_knob=0;
        }
        if (early && (trace->nkeys!=(unsigned)(i>=HOLD) ||
                      (trace->nkeys && trace->first_key!=BACK_KEY))) m->failed=1;
        if (twice && i==duration+3 && (trace->nkeys || !single_event(m,0))) m->failed=1;
        if (vm_read(m,PENDING)!=(threshold && i>=threshold ? 2u : 0u)) m->failed=1;
    }
    vm_close(m);
    return !m->failed;
}

static int knob_action(uint8_t *image, const SDProject *p, unsigned env, int gesture) {
    static const uint32_t output[]={0,0x40000040,BACK_KEY,0x40000008,0x40000004};
    Trace t;
    VM *m=&t.m;
    unsigned duration=gesture==2 ? HOLD : 4;
    int twice=gesture==1;
    unsigned code=action((gesture==2 ? p->hold : twice ? p->doubles : p->press)[env],env);
    if (!physical(&t,image,p,env,KNOB,duration,twice,0,0,0,0)) return 0;
    if (code==SCREEN) {
        if (m->nevents!=1 || m->events[0]!=SLEEP_EVENT) return 0;
        if (!p->shutdown && !twice) return 1;
        return physical(&t,image,p,env,KNOB,duration,twice && p->softlock!=LOCK_WAKE,1,0,0,0) &&
               m->nevents==1 && m->events[0]==WAKE_EVENT;
    }
    unsigned count=0;
    for (unsigned i=0; i<m->nevents; ++i) {
        if (m->events[i]==SLEEP_EVENT) return 0;
        if (code<=10 && m->events[i]==events[code]) count++;
    }
    if (code>=1 && code<=4) {
        if (t.nkeys!=1 || t.first_key!=output[code] || m->nevents || m->nwindows) return 0;
    } else if (code>=5 && code<=10) {
        if (count!=1) return 0;
    } else if (code==14) {
        if (m->favorites!=1) return 0;
    } else if (t.nkeys || m->nevents || m->nwindows) return 0;
    unsigned expected=(!gesture && !alternate_screen(p,env)) ? WAKE_EVENT : dark_event(p,code);
    if (!physical(&t,image,p,env,KNOB,duration,twice && p->softlock!=LOCK_WAKE,1,0,0,0) ||
        t.nkeys || !single_event(m,expected)) return 0;
    if (p->saver && (!physical(&t,image,p,env,KNOB,duration,twice,1,1,0,0) ||
                     t.nkeys || !single_event(m,WAKE_EVENT))) return 0;
    return 1;
}

static int shutdown_hold(uint8_t *image, const SDProject *p, unsigned mask, unsigned threshold) {
    for (int paused=0; paused<=1; ++paused) {
        Trace t;
        if (!physical(&t,image,p,PLAYBACK,mask,threshold,0,0,0,paused,threshold)) return 0;
        /* Stock pauses playing audio at this exact call site before poweroff. */
        if (!single_event(&t.m,paused ? 0 : PAUSE_EVENT) ||
            (paused ? t.number!=0 : t.number!=1 || t.origin!=0x030677e9)) return 0;
        if (p->shutdown) {
            int early=p->hold[PLAYBACK]==2 && mask==KNOB;
            if (early ? t.nkeys!=1 || t.first_key!=BACK_KEY : t.nkeys!=0) return 0;
        } else if (!t.raw_knob) return 0;
    }
    return 1;
}

static int early_back(uint8_t *image) {
    VM m;
    if (!vm_init(&m,image,27,0)) return 0;
    store8(&m,0x0300c3c8,1);
    for (int i=0; i<=HOLD && !m.failed; ++i) {
        poll(&m,i ? KNOB : 0);
        if (vm_call(&m,0x0307cfa6,0)!=(unsigned)(i==HOLD)) m.failed=1;
    }
    if (m.nwindows!=1 || m.windows[0]!=2 || !m.params[0] || !vm_load(&m,23)) m.failed=1;
    m.caller=0x0307cc7e;
    for (int i=0; i<49 && !m.failed; ++i)
        if (vm_tick(&m,i<25 ? KNOB : 0)) m.failed=1;
    int ok=m.nwindows==1 && !m.nevents && !m.favorites && !vm_read(&m,PENDING);
    vm_close(&m);
    return ok && !m.failed;
}

static int screen_button(uint8_t *image, const SDProject *p, unsigned env,
                         unsigned mask, unsigned gesture) {
    for (unsigned asleep=0; asleep<2; ++asleep) {
        VM m;
        if (!context(&m,image,env,asleep)) return 0;
        int just_tap=asleep && p->softlock==LOCK_WAKE;
        unsigned duration=gesture==2 && !just_tap ? 45 : 4;
        int twice=gesture==1 && !just_tap;
        for (unsigned i=0; i<=24+(twice ? 2*duration+3 : duration) && !m.failed; ++i)
            if (vm_tick(&m,pulse(i,duration,twice,mask))) m.failed=1;
        int ok=single_event(&m,asleep ? WAKE_EVENT : SLEEP_EVENT) && !vm_read(&m,PENDING);
        vm_close(&m);
        if (!ok || m.failed) return 0;
    }
    return 1;
}

static int dark_inputs(uint8_t *image, const SDProject *p, unsigned env) {
    static const unsigned slots[]={0,3,6,9,10}, masks[]={64,4,8,0x8000,0x4000};
    for (int i=0; i<5; ++i) {
        VM m;
        if (!context(&m,image,env,1)) return 0;
        unsigned slot=slots[i];
        for (int tick=0; tick<30 && !m.failed; ++tick) {
            if (slot>=9 && tick==1) {
                store8(&m,BUTTON_STATE+slot-7,1);
                vm_write(&m,BUTTON_STATE+8,1);
            }
            if (vm_tick(&m,slot<9 && tick>=1 && tick<=4 ? masks[i] : 0)) m.failed=1;
            if (m.nevents==1 && m.events[0]==WAKE_EVENT) vm_write(&m,ASLEEP,0);
        }
        unsigned expected=dark_event(p,binding(p,env,slot));
        int ok=single_event(&m,expected);
        if (p->softlock==LOCK_SELECTED && p->volume)
            ok=ok && vm_read(&m,POPUP+4)==(unsigned)(expected==VOLUME_UP || expected==VOLUME_DOWN);
        vm_close(&m);
        if (!ok || m.failed) return 0;
    }
    return 1;
}

typedef struct {
    VM m;
    unsigned commands[64], assets[32], ncommands, nassets;
} Display;

static void display_io(uc_engine *cpu, uint64_t addr, uint32_t size, void *ctx) {
    (void)size;
    Display *d=ctx;
    uint32_t r0=0;
    if (uc_reg_read(cpu,UC_ARM_REG_R0,&r0)) d->m.failed=1;
    if (addr==0x0307a022) {
        if (d->ncommands<64) d->commands[d->ncommands++]=r0;
        else d->m.failed=1;
    } else if (addr==0x0305228c) {
        if (d->nassets<32) d->assets[d->nassets++]=r0;
        else d->m.failed=1;
    }
    vm_ret(&d->m,0);
}

static int draw_level(Display *d, unsigned level) {
    d->nassets=0;
    store8(&d->m,0x0300c1a2,(uint8_t)level);
    vm_call(&d->m,0x0306b9a0,1);
    vm_call(&d->m,0x0306b9a0,0x26);
    vm_call(&d->m,0x03050138,0);
    return !d->m.failed && d->nassets>=5 &&
           d->assets[2]==0x13+level/100 && d->assets[3]==0x13+(level/10)%10 &&
           d->assets[4]==0x13+level%10;
}

static int popup_poll(VM *m, unsigned ticks) {
    vm_write(m,TICKS,vm_read(m,TICKS)+ticks);
    uint32_t top=0x03040000;
    if (uc_reg_write(m->cpu,UC_ARM_REG_SP,&top) ||
        !vm_run(m,POPUP_CALL,POPUP_CALL+4,50000) ||
        uc_reg_read(m->cpu,UC_ARM_REG_SP,&top) || top!=0x03040000) return 0;
    for (unsigned i=0; i<m->nevents; ++i)
        if (m->events[i]==WAKE_EVENT) return 0;
    return !m->failed && (vm_read(m,ASLEEP)&255)==(ticks!=0);
}

static int popup(uint8_t *image, const SDProject *p) {
    Display d={0};
    VM *m=&d.m;
    if (!vm_init(m,image,4,0)) return 0;
    vm_write(m,0x03075650,0x0307a04b);
    vm_write(m,0x03075654,0x0307a067);
    store8(m,0x0300c3e2,0);
    if (p->saver) store8(m,SAVER_PREF,1);
    vm_write(m,ASLEEP,1);
    vm_write(m,TICKS,0xfffffff0u);
    static const unsigned hooks[]={
        0x0307a022,0x0305228c,0x030653f8,0x03055638,0x03059490,0x030594ca,0x030554ec
    };
    for (unsigned i=0; i<sizeof(hooks)/sizeof(hooks[0]); ++i) {
        uc_hook h;
        if (uc_hook_add(m->cpu,&h,UC_HOOK_CODE,display_io,&d,hooks[i],hooks[i])) m->failed=1;
    }
    int ok=draw_level(&d,30) && !d.ncommands && vm_call(m,MARK,9)==9 && !d.ncommands &&
           draw_level(&d,31) && d.ncommands && d.commands[d.ncommands-1]==0xaf;
    d.ncommands=0;
    ok=ok && popup_poll(m,99) && vm_call(m,MARK,10)==10 && draw_level(&d,30) &&
       popup_poll(m,99) && !d.ncommands && popup_poll(m,1) && popup_poll(m,1) &&
       d.ncommands==3 && d.commands[0]==0xae && d.commands[1]==0xad && d.commands[2]==0x8b &&
       !vm_read(m,POPUP+4);
    if (ok) {
        d.ncommands=0;
        vm_call(m,MARK,9);
        ok=draw_level(&d,31);
        vm_call(m,0x0305639c,0);
        d.ncommands=0;
        ok=ok && popup_poll(m,0) && !d.ncommands && !vm_read(m,POPUP+4);
    }
    vm_close(m);
    return ok && !m->failed;
}

const char *sd_power_check(const uint8_t *stock, uint8_t *image, const SDProject *p, FILE *log) {
    if (!stock || !image || !p || p->shutdown>3 || p->softlock>2)
        return "Invalid power control settings.";
    if (!p->custom || !p->shutdown) {
        if (!native_scanner(stock,image,p->custom))
            return "The shutdown handler does not match the selected layout.";
        if (!p->custom) {
            if (log) fputs("PASS: original shutdown scanner retained.\n",log);
            return NULL;
        }
    } else {
        unsigned mask=shutdown_mask[p->shutdown];
        if (!scanner(image,KNOB,0,p->safeguard) || !scanner(image,mask,0,p->safeguard) ||
            (mask!=SELECT && !scanner(image,mask^12,1,p->safeguard)))
            return "The shutdown button failed startup, rotation or release checks.";
        if (log) fputs("PASS: assigned shutdown button, knob hold and emergency shutdown setting.\n",log);
    }
    for (unsigned env=0; env<4; ++env) {
        for (int g=0; g<3; ++g) {
            if ((g==1 && !p->doubles[env]) || (g==2 && !p->shutdown)) continue;
            if (!knob_action(image,p,env,g)) {
                if (log) fprintf(log,"FAIL: power environment %u gesture %d.\n",env,g);
                return "The power button did not perform its configured action.";
            }
        }
        static const unsigned masks[]={SELECT,4,8};
        for (unsigned slot=0; slot<9; ++slot) {
            if (binding(p,env,slot)==SCREEN && !screen_button(image,p,env,masks[slot/3],slot%3)) {
                if (log) fprintf(log,"FAIL: display event in environment %u slot %u.\n",env,slot);
                return "A screen button did not turn the display off and on exactly once.";
            }
        }
        if (p->softlock && !dark_inputs(image,p,env)) {
            if (log) fprintf(log,"FAIL: dark input in environment %u.\n",env);
            return "Screen Softlock did not respect the selected controls.";
        }
    }
    if (!shutdown_hold(image,p,shutdown_mask[p->shutdown],PRIMARY) ||
        (p->shutdown && p->safeguard && !shutdown_hold(image,p,KNOB,EMERGENCY)))
        return "Playback shutdown timing or pause behavior changed.";
    if (p->shutdown && p->hold[PLAYBACK]==2 && !early_back(image))
        return "Holding the playback knob did not return to the browser.";
    if (log) fputs("PASS: ARM power gestures, display wake and shutdown timing.\n",log);
    if (p->softlock && log) fputs("PASS: Screen Softlock input permissions.\n",log);
    if (p->softlock==LOCK_SELECTED && p->volume) {
        if (!popup(image,p)) return "Screen Softlock volume popup failed.";
        if (log) fputs("PASS: Screen Softlock volume popup, repeated changes, timeout and explicit wake.\n",log);
    }
    return NULL;
}
