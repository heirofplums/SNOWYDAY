/* Independently decode V3 artwork and execute the generated Thumb routines.
 * All flash reads, GPIO changes and LCD writes stay in simulated memory.
 * Firmware V3.0.0 addresses are fixed by the official image fingerprint. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <unicorn/unicorn.h>
#include <stdlib.h>
#include "verify.h"

enum {
    RAM = 0x03000000, RAM_LEN = 0x100000, STACK = 0x03040000,
    KEY_PORT = 0x50030000, SCREEN = 0x030697a8, PRESENT = 0x0306a736,
    DELAY = 0x0306a9ec, WATCHDOG = 0x03067090, PHYSICAL = 0x030675ec,
    FONT_READ = 0x0306a282, RAW_READ = 0x0305652c, REGION = 0x03069cc2,
    IMAGES = 0x0300c490, TICKS = 0x0300c170, PREFERENCE = 0x0300c3ec,
    DIM = 0x0307317c, POWERED_OFF = 0x0300c800, PANEL = 0x0307a022,
    INIT = 0x030505f0, SCAN = 0x0307b792, ROOT = 129, DATA_START = 161,
    SECTOR = 512, PIXELS = 4096, NATIVE_ROWS = 240, NATIVE_INTRO = 36
};
#define LENGTH(a) (sizeof(a) / sizeof((a)[0]))
#define REQUIRE(condition, message) do { if (!(condition)) return (message); } while (0)
#define TRY(expr) do { const char *problem = (expr); if (problem) return problem; } while (0)

/* Resolve only the packaged DLL beside this executable. Avoid DLL search
 * through the build output directory or any mounted player volume. */
#define UNICORN_FUNCTIONS(F) \
    F(open) F(close) F(mem_map_ptr) F(reg_read) F(reg_write) \
    F(hook_add) F(emu_start) F(emu_stop) F(strerror)
typedef struct {
    HMODULE library;
#define FIELD(name) __typeof__(&uc_##name) name;
    UNICORN_FUNCTIONS(FIELD)
#undef FIELD
} Unicorn;

static const char *unicorn_open(Unicorn *u) {
    wchar_t path[32768];
    DWORD n = GetModuleFileNameW(NULL, path, (DWORD)LENGTH(path));
    REQUIRE(n && n < LENGTH(path), "Cannot locate the packaged ARM verifier.");
    wchar_t *name = wcsrchr(path, L'\\');
    REQUIRE(name && (size_t)(name + 1 - path) + LENGTH(L"unicorn.dll") <= LENGTH(path),
            "Invalid ARM verifier path.");
    memcpy(name + 1, L"unicorn.dll", sizeof(L"unicorn.dll"));
    u->library = LoadLibraryExW(path, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    REQUIRE(u->library, "Cannot open the packaged ARM verifier (unicorn.dll).");
#define LOAD(name) do { \
    FARPROC fn = GetProcAddress(u->library, "uc_" #name); \
    REQUIRE(fn != NULL, "Incomplete ARM verifier library."); \
    memcpy(&u->name, &fn, sizeof(fn)); \
} while (0);
    UNICORN_FUNCTIONS(LOAD)
#undef LOAD
    return NULL;
}

typedef struct {
    const SDProject *p;
    const uint8_t *stock, *image, *stock_res, *res, *file;
    size_t file_len;
    uint32_t area, room, count;
    uint32_t boot, embedded, shutdown, animated, saver, period, flags;
    const uint8_t *edits[245], *frames, *outro, *idle;
    FILE *log;
} Check;

static const uint8_t *row(const uint8_t *res, unsigned i) {
    return res + 32 + 16u * i;
}
static const uint8_t *pixels(const uint8_t *res, unsigned i) {
    return res + sd_u32(row(res, i) + 12);
}
static int frame_matches(const uint8_t *packed, const uint8_t *bits, const uint8_t *words) {
    for (unsigned i = 0; i < PIXELS; ++i) {
        unsigned x = i % 128, y = i / 128;
        int lit = (packed[x * 4 + y / 8] >> (y % 8)) & 1;
        if (lit != (bits ? bits[i] == '0' : sd_u16(words + i * 2) != 0xffff))
            return 0;
    }
    return 1;
}

/* Locate stock module 0 icon ROM independently of the reordered carousel. */
static uint32_t locate_icon(const uint8_t *stock, uint32_t addr, size_t n) {
    for (unsigned kind = 0; kind < 2; ++kind) {
        const uint8_t *module = stock + 0x208 + kind * 12;
        uint32_t exec = sd_u32(module + 4), len = sd_u32(module + 8);
        if (addr < exec || n > len || addr - exec > len - n) continue;
        uint64_t offset = 512ULL + sd_u32(module) - sd_u32(stock + 0x200) + (addr - exec);
        if (offset <= SD_IMAGE_SIZE - n) return (uint32_t)offset;
    }
    return 0;
}

static const char *compare_bitmaps(Check *c) {
    static const unsigned panels[][2] = {{6,148},{7,127},{3,0},{4,131},{5,130}};
    uint32_t icon_table = locate_icon(c->stock, 0x03004164, 20);
    REQUIRE(icon_table, "Cannot locate the original icon table.");
    for (unsigned i = 0; i < 5; ++i) {
        uint32_t icon = locate_icon(c->stock, sd_u32(c->stock + icon_table + 4*i), 40);
        REQUIRE(icon, "Invalid carousel icon location.");
        const uint8_t *bits = c->edits[240+i];
        if (!bits) {
            REQUIRE(!memcmp(c->stock+icon,c->image+icon,40), "Unedited carousel icon changed.");
            continue;
        }
        for (unsigned j = 0; j < 320; ++j) {
            unsigned b = (j / 160) * 20 + j % 20;
            unsigned mask = 1u << ((j/20)%8);
            REQUIRE(!!(c->image[icon+b] & mask) == (bits[j]=='0'), "Carousel artwork differs from the project.");
        }
    }
    for (unsigned i = 0; i < NATIVE_ROWS; ++i) {
        const uint8_t *a = row(c->stock_res,i), *b = row(c->res,i);
        REQUIRE(!memcmp(a,b,12), "Original bitmap geometry changed.");
        const uint8_t *original = pixels(c->stock_res,i), *actual = pixels(c->res,i);
        const uint8_t *bits = c->edits[i], *icon = NULL;
        for (unsigned j=0; j<5; ++j)
            if (i && (i==panels[j][0] || i==panels[j][1])) icon = c->edits[240+j];
        unsigned width = sd_u16(a), n = sd_u32(a+8)/2;
        int empty = i==1 && c->shutdown==0;
        if (i==1 && c->shutdown==1) bits = c->outro;
        if (!bits && !icon && !empty) {
            REQUIRE(!memcmp(actual,original,n*2), "Unedited bitmap changed.");
            continue;
        }
        for (unsigned j=0; j<n; ++j) {
            int dark = empty || (bits ? bits[j]=='1' : sd_u16(original + 2*j)==0xffff);
            unsigned x = j%width, y = j/width;
            if (icon && x>=3 && x<27 && y>=4 && y<23)
                dark = x>=5 && x<25 && y>=6 && y<22 && icon[(y-6)*20+(x-5)]=='0';
            REQUIRE(sd_u16(actual+2*j)==(dark ? 0xffff : 0), "Bitmap or sidebar icon differs from the project.");
        }
    }
    return NULL;
}

static const char *decode(Check *c, const uint8_t *art, size_t n) {
    REQUIRE(art && n>=28 && !memcmp(art,"ART1",4), "Invalid artwork verification request.");
    uint32_t edited = sd_u32(art+4);
    c->boot = sd_u32(art+8);
    c->shutdown = sd_u32(art+12);
    c->saver = sd_u32(art+16);
    c->period = sd_u32(art+20);
    c->flags = sd_u32(art+24);
    uint32_t shutdown = c->shutdown==UINT32_MAX ? 0 : c->shutdown;
    REQUIRE(edited<=245 && c->boot<=65295 && shutdown<=65295 && c->saver<=65295 &&
            c->period>=17 && c->period<=1000 && c->flags<=15, "Invalid animation metadata.");
    c->embedded = c->file_len ? 0 : c->boot;
    c->animated = shutdown>1 ? shutdown : 0;
    c->count = NATIVE_ROWS + c->embedded + c->animated + c->saver;
    c->area = sd_u32(c->stock+0x14c);
    c->room = sd_u32(c->stock+0x150);
    REQUIRE(!memcmp(c->stock+4,c->image+4,508) &&
            !memcmp(c->stock+SD_CODE_END+512,c->image+SD_CODE_END+512,SD_IMAGE_SIZE-SD_CODE_END-516),
            "V3 layout or trailing data changed.");
    REQUIRE(c->area==9890228 && c->room==963226 && c->count<=65535, "Invalid image section.");
    c->stock_res=c->stock+c->area;
    c->res=c->image+c->area;
    REQUIRE(!memcmp(c->res,c->stock_res,16) && sd_u32(c->res+16)==c->count &&
            !memcmp(c->res+20,c->stock_res+20,12), "Unexpected image directory.");
    uint32_t start = 32 + c->count*16;
    uint32_t end = sd_u32(row(c->stock_res,239)+8) + sd_u32(row(c->stock_res,239)+12);
    REQUIRE(start<=end && end<=c->room && !memcmp(c->res+end,c->stock_res+end,c->room-end),
            "Image directory exceeds bitmap area.");
    for (uint32_t i=0; i<c->count; ++i) {
        const uint8_t *r = row(c->res,i);
        uint32_t pos=sd_u32(r+12), size=sd_u32(r+8);
        REQUIRE(pos>=start && pos<=end && size<=end-pos, "Bitmap outside verified image bounds.");
        if (i>=240)
            REQUIRE(sd_u16(r)==128 && sd_u16(r+2)==32 && !sd_u32(r+4) && size==512,
                    "Invalid packed animation frame geometry.");
    }
    n-=28; art+=28;
    for (uint32_t i=0; i<edited; ++i) {
        REQUIRE(n>=8, "Truncated edit.");
        unsigned id=sd_u32(art), size=sd_u32(art+4);
        REQUIRE(id<245 && !c->edits[id] && size<=n-8 &&
                size==(id>=240 ? 320 : sd_u32(row(c->stock_res,id)+8)/2), "Invalid edit record.");
        c->edits[id]=art+8;
        art+=8+size; n-=8+size;
    }
    REQUIRE(n==(size_t)(c->boot+shutdown+c->saver)*PIXELS, "Incomplete animation sequence.");
    c->frames=art;
    c->outro=art+(size_t)c->boot*PIXELS;
    c->idle=c->outro+(size_t)shutdown*PIXELS;
    TRY(compare_bitmaps(c));
    for (uint32_t i=0; i<c->count-240; ++i) {
        const uint8_t *bits=i<c->embedded ? c->frames+i*PIXELS :
            i<c->embedded+c->animated ? c->outro+(i-c->embedded)*PIXELS :
            c->idle+(i-c->embedded-c->animated)*PIXELS;
        REQUIRE(frame_matches(pixels(c->res,i+240),bits,NULL), "Embedded frame differs from the project.");
    }
    fprintf(c->log, "PASS: %u edited bitmaps and %u embedded animation frames verified.\n",edited,c->count-240);
    if (!c->file_len) return NULL;
    unsigned prefix=(c->flags&ART_REPLACE)?0:NATIVE_INTRO;
    unsigned frames=prefix+c->boot;
    uint8_t hdr[512]={ 'S','D','B','1' };
    sd_put32(hdr+4,frames);
    sd_put32(hdr+8,c->period);
    hdr[12]=(c->flags&ART_SKIP)?((c->flags&ART_VOLUME)?12:64):0;
    hdr[13]=hdr[12] && (c->flags&ART_BOOST);
    REQUIRE(c->file && c->boot && c->file_len==(size_t)(frames+1)*512 &&
            !memcmp(c->file,hdr,sizeof(hdr)), "Invalid SNOWBOOT.BIN length, settings or header.");
    for (unsigned i=0; i<frames; ++i) {
        const uint8_t *data=c->file+(size_t)(i+1)*SECTOR;
        const uint8_t *bits=i<prefix ? NULL : c->frames+(i-prefix)*PIXELS;
        REQUIRE(frame_matches(data,bits,bits?NULL:pixels(c->res,204+i)), "Streamed frame differs from the project.");
    }
    fprintf(c->log,"PASS: SNOWBOOT.BIN contains %u frames in project order, %u ms per frame.\n",frames,c->period);
    return NULL;
}

/* Spin up the same ARM core as the player. The 1 MiB RAM window and GPIO
 * page are private, page-aligned host allocations for the lifetime of the VM. */
typedef struct VM VM;
struct VM {
    Unicorn api;
    Check *check;
    uc_engine *cpu;
    uint8_t *ram;
    const char *failure;
    void (*observe)(VM *, unsigned);
    void *state;
    unsigned physical;
};
static uint8_t *ram(VM *vm, unsigned addr, size_t n) {
    if (addr<RAM || n>RAM_LEN || addr-RAM>RAM_LEN-n) return NULL;
    return vm->ram + (addr-RAM);
}
#define AT(vm,addr) ((vm)->ram + ((addr) - RAM))
static void fail_vm(VM *v,const char *why) {
    if (!v->failure) v->failure=why;
    if (v->cpu) v->api.emu_stop(v->cpu);
}
static unsigned reg(VM *v, int id) {
    uint32_t val=0;
    if (v->api.reg_read(v->cpu,id,&val)!=UC_ERR_OK) fail_vm(v,"ARM register read failed.");
    return val;
}
static void put(VM *v, int id, uint32_t val) {
    if (v->api.reg_write(v->cpu,id,&val)!=UC_ERR_OK) fail_vm(v,"ARM register write failed.");
}
static void ret(VM *v, unsigned result) {
    put(v,UC_ARM_REG_R0,result);
    put(v,UC_ARM_REG_PC,reg(v,UC_ARM_REG_LR));
}
static void hook(uc_engine *cpu,uint64_t address,uint32_t size,void *arg) {
    (void)cpu; (void)size;
    VM *v=arg;
    if (address==PHYSICAL) {
        uint8_t *dest=ram(v,reg(v,UC_ARM_REG_R0),4);
        if (!dest) return fail_vm(v,"Invalid GPIO read.");
        sd_put32(dest,v->physical);
        ret(v,0);
    } else if (address==FONT_READ || address==RAW_READ) {
        unsigned offset=reg(v,UC_ARM_REG_R0),addr=reg(v,UC_ARM_REG_R1),n=reg(v,UC_ARM_REG_R2);
        uint8_t *dest=ram(v,addr,n);
        Check *c=v->check;
        if (!dest || offset>SD_IMAGE_SIZE || n>SD_IMAGE_SIZE-offset ||
            (address==RAW_READ && (offset<c->area || offset+n>c->area+c->room)))
            return fail_vm(v,"ARM renderer attempted an out-of-bounds flash read.");
        memcpy(dest,c->image+offset,n);
        ret(v,0);
    } else if (address==0x0306bbca || address==0x03071f44 || address==0x0307070e) {
        ret(v,0);
    } else if (v->observe) v->observe(v,(unsigned)address);
    else ret(v,0);
}
static const char *module(VM *v,unsigned index,int code_only) {
    const uint8_t *image=v->check->image, *m=image+0x208+32*index;
    REQUIRE(!memcmp(m,v->check->stock+0x208+32*index,32),"Unexpected V3 display module layout.");
    for (unsigned i=0; i<(code_only?1u:2u); ++i,m+=12) {
        uint32_t n=sd_u32(m+8);
        if (!n) continue;
        uint8_t *to=ram(v,sd_u32(m+4),n);
        uint32_t load=sd_u32(m),base=sd_u32(image+0x200);
        REQUIRE(to && load>=base && (uint64_t)(load-base)+512+n<=SD_CODE_END,"Invalid ARM module range.");
        memcpy(to,image+512+(load-base),n);
    }
    if (!code_only && sd_u32(m+4)) {
        uint8_t *to=ram(v,sd_u32(m),sd_u32(m+4));
        REQUIRE(to,"Invalid ARM BSS range.");
        memset(to,0,sd_u32(m+4));
    }
    return NULL;
}
static const char *watch(VM *v,const unsigned *addresses,size_t n) {
    uc_hook id;
    for (size_t i=0; i<n; ++i)
        REQUIRE(v->api.hook_add(v->cpu,&id,UC_HOOK_CODE,(void *)hook,v,addresses[i],addresses[i])==UC_ERR_OK,
                "Cannot monitor display hardware.");
    return NULL;
}
static void teardown(VM *v) {
    if (v->cpu) v->api.close(v->cpu);
    v->cpu=NULL;
}
static const char *start(VM *v, unsigned mod, void (*observe)(VM *, unsigned), void *state) {
    teardown(v);
    memset(v->ram,0,RAM_LEN+4096);
    v->observe=observe;
    v->failure=NULL;
    v->state=state;
    v->physical=0;
    REQUIRE(v->api.open(UC_ARCH_ARM,UC_MODE_THUMB,&v->cpu)==UC_ERR_OK && v->cpu,
            "Cannot initialize ARM emulator.");
    REQUIRE(v->api.mem_map_ptr(v->cpu,RAM,RAM_LEN,UC_PROT_ALL,v->ram)==UC_ERR_OK &&
            v->api.mem_map_ptr(v->cpu,KEY_PORT,4096,UC_PROT_READ|UC_PROT_WRITE,v->ram+RAM_LEN)==UC_ERR_OK,
            "Cannot map simulated player memory.");
    TRY(module(v,0,0));
    if (mod) TRY(module(v,mod,0));
    sd_put32(AT(v,0x0300bedc),1);
    *AT(v,0x0300c3e2)=1;
    sd_put32(AT(v,0x0300c48c),sd_u32(v->check->image+0xf8));
    *AT(v,0x0300c1a0)=2;
    *AT(v,0x0300c1b0)=1;
    *AT(v,0x0300c1be)=10;
    static const unsigned common[]={PHYSICAL,FONT_READ,0x0306bbca,0x03071f44,0x0307070e};
    return watch(v,common,LENGTH(common));
}
static const char *run_to(VM *v,uint32_t pc,uint32_t stop,size_t limit,int full_return) {
    if (v->failure) return v->failure;
    put(v,UC_ARM_REG_SP,STACK);
    uc_err e=v->api.emu_start(v->cpu,pc|1,stop,0,limit);
    uint32_t at=reg(v,UC_ARM_REG_PC);
    if (e!=UC_ERR_OK || v->failure || at!=stop || (full_return && reg(v,UC_ARM_REG_SP)!=STACK)) {
        fprintf(v->check->log,"ARM entry 0x%08x, stopped 0x%08x, target 0x%08x: %s\n",pc,at,stop,v->api.strerror(e));
        return v->failure ? v->failure : "Unexpected ARM display routine return or instruction limit.";
    }
    return NULL;
}
static const char *call(VM *v,uint32_t pc,unsigned r0,size_t limit) {
    put(v,UC_ARM_REG_R0,r0);
    put(v,UC_ARM_REG_LR,STACK|1);
    return run_to(v,pc,STACK,limit,1);
}
static const char *invoke(VM *v,uint32_t pc,unsigned r0) {
    return call(v,pc,r0,25000);
}

/* Capture display IDs and all waits at the driver boundary. The original
 * untimed logo has its own initial draw before the bounded intro loop. */
typedef struct {
    unsigned first, draws, waits, period, next;
    int init, still;
} Timeline;
static void observe_timeline(VM *v,unsigned address) {
    Timeline *s=v->state;
    unsigned val=reg(v,UC_ARM_REG_R0);
    if (address==SCREEN) {
        if (val!=s->first+(s->still?0:s->draws)) return fail_vm(v,"Display frame order mismatch.");
        ++s->draws;
        sd_put32(v->ram+RAM_LEN+0x50,(s->draws%4)<<14);
    } else if (address==DELAY) {
        unsigned expected=s->init&&!s->waits ? 10 : s->waits==(unsigned)s->init ? s->period : s->next;
        if (val!=expected) return fail_vm(v,"Display frame timing mismatch.");
        ++s->waits;
    }
    ret(v,0);
}
static const char *boot(VM *v) {
    Check *c=v->check;
    int stream=c->file_len!=0, replace=stream || (c->flags&ART_REPLACE);
    int skip=!stream && (c->flags&ART_SKIP), timed=replace || c->p->boot_timed;
    if (!(replace || skip || timed || c->embedded || c->animated || c->saver)) return NULL;
    static const unsigned addrs[]={0x030691ac,SCREEN,PRESENT,DELAY,0x03055638,0x03059490,0x0306aa12,WATCHDOG};
    static const unsigned keys[]={0,4,8,64};
    for (unsigned j=0; j<(skip?4u:1u); ++j) {
        Timeline t={.first=replace?240:204,.init=1,.period=c->period,.next=c->period};
        if (skip && (c->flags&ART_BOOST)) t.next=(c->period+2)/5;
        TRY(start(v,0,observe_timeline,&t));
        TRY(watch(v,addrs,LENGTH(addrs)));
        v->physical=keys[j];
        TRY(call(v,INIT,0,1000*(36+c->embedded)));
        REQUIRE(!reg(v,UC_ARM_REG_R0),"Unexpected startup display return code.");
        unsigned expected=c->embedded+(replace?0:36);
        int skipped=skip && (keys[j] & ((c->flags&ART_VOLUME)?12:64));
        if (skipped && expected) expected=timed?1:2;
        REQUIRE(t.draws==expected && t.waits==(skipped?1:expected+(timed?1:0)),
                "Early logo, boot timing or skip control differs from the project.");
    }
    if (stream) fprintf(c->log,"test_early_startup_does_not_draw_before_the_sidecar ... ok\n");
    fprintf(c->log,"test_boot_frames_skip_key_and_knob ... ok\n");
    return NULL;
}
static const char *power_off(VM *v) {
    Check *c=v->check;
    if (c->shutdown==UINT32_MAX) return NULL;
    static const unsigned paths[][2]={{0x0306503a,0x0306509a},{0x03065080,0x0306509a},
                                      {0x03064cb8,0x03064cf8},{0x03064cdc,0x03064cf8}};
    static const unsigned addrs[]={WATCHDOG,SCREEN,PRESENT,DELAY,0x0306aa12,
                                  0x03055638,0x03059490,0x030594ca,0x03066df0,0x0306ba00};
    for (unsigned i=0; i<LENGTH(paths); ++i) {
        unsigned period=c->animated ? sd_u16(c->p->shutdown_ms) : 250;
        Timeline t={.first=c->animated ? 240+c->embedded : 1,.still=!c->animated,.period=period,.next=period};
        TRY(start(v,0,observe_timeline,&t));
        TRY(watch(v,addrs,LENGTH(addrs)));
        put(v,UC_ARM_REG_R5,STACK-4);
        TRY(run_to(v,paths[i][0],paths[i][1],400+30*c->shutdown,1));
        unsigned expected=c->animated ? c->animated : (i%2?10:11);
        REQUIRE(t.draws==expected && t.waits==expected,"Incomplete or repeated shutdown animation.");
    }
    fprintf(c->log,"test_shutdown_frames_on_each_poweroff_path ... ok\n");
    return NULL;
}
static const char *renderer(VM *v) {
    Check *c=v->check;
    if (c->count==240 && c->shutdown==UINT32_MAX && !c->edits[1]) return NULL;
    /* Samples include a small stock icon, a partial-chunk stock bitmap,
     * shutdown still, and the boundaries of all three packed sequences. */
    unsigned list[12]={1,8,17}, n=3;
    unsigned first=240;
    unsigned counts[]={c->embedded,c->animated,c->saver};
    for (unsigned i=0; i<LENGTH(counts); ++i) {
        if (counts[i]) {
            list[n++]=first;
            if (counts[i]>2) list[n++]=first+counts[i]/2;
            if (counts[i]>1) list[n++]=first+counts[i]-1;
        }
        first+=counts[i];
    }
    static const unsigned addrs[]={RAW_READ,REGION};
    for (unsigned j=0; j<n; ++j) for (unsigned invert=0; invert<2; ++invert) {
        TRY(start(v,0,NULL,NULL));
        TRY(watch(v,addrs,LENGTH(addrs)));
        unsigned frame=list[j],index=invert*2;
        const uint8_t *descriptor=row(c->res,frame), *bitmap=pixels(c->res,frame);
        int left=(int16_t)sd_u16(descriptor+4),top=(int16_t)sd_u16(descriptor+6);
        unsigned w=sd_u16(descriptor),h=sd_u16(descriptor+2);
        uint8_t *bank=ram(v,sd_u32(AT(v,0x0306a0cc))+(index<<14),16384);
        uint8_t *selector=ram(v,sd_u32(AT(v,0x0306a0d0)),2);
        REQUIRE(bank && selector,"Invalid LCD bank address.");
        *AT(v,0x0300c6f0)=(uint8_t)(invert<<1);
        sd_put16(selector,index);
        sd_put32(AT(v,IMAGES),c->area);
        for (unsigned x=0; x<128; ++x) memset(bank+x*128,0x5a,5);
        TRY(call(v,SCREEN,frame,500000));
        uint8_t expected[128*5];
        memset(expected,0x5a,sizeof(expected));
        for (unsigned i=0; i<w*h; ++i) {
            int x=left+(int)(i%w),y=top+(int)(i/w);
            if (x<0 || x>=128 || y<0 || y>=40) continue;
            int lit=frame<240 ? sd_u16(bitmap+2*i)!=65535 :
                ((bitmap[4*(i%128)+(i/128)/8]>>(i/128%8))&1);
            uint8_t *p=expected+5*x+y/8,bit=(uint8_t)(1u<<(y%8));
            if (lit^(int)invert) *p|=bit; else *p&=(uint8_t)~bit;
        }
        for (unsigned x=0; x<128; ++x)
            REQUIRE(!memcmp(bank+x*128,expected+x*5,5),"Native LCD pixel or inversion mismatch.");
    }
    fprintf(c->log,"test_animation_pixels_reach_the_native_framebuffer ... ok\n");
    return NULL;
}

/* A complete FAT16 volume without allocating the empty part of the disk.
 * Header and frames use the exact post-write bytes. The test fragmentation
 * pattern crosses both cluster and FAT-sector boundaries on long projects. */
enum { FULL, VALID, INVERT, SELECT_SKIP, VOL_SKIP, NO_SKIP, MISSING, INVALID,
       TRUNCATED, READ_ERROR, UNMOUNTED, PENDING, WHEEL, CASES };
typedef struct {
    unsigned test, draws, waits, reads, count, period;
    const uint8_t *file;
    size_t size;
    uint8_t boot[512], dir[512], small[1536], fat[64*512];
    uint16_t position[16384];
} Volume;
static const uint8_t *sector(Volume *d, unsigned id) {
    if (id==0) return d->boot;
    if (id<ROOT) return d->fat+((id-1)%64)*512;
    if (id==ROOT) return d->dir;
    if (id<DATA_START) return NULL;
    unsigned cluster_size=d->test==FULL?8:1;
    unsigned cl=(id-DATA_START)/cluster_size+2;
    if (cl>=LENGTH(d->position) || !d->position[cl]) return NULL;
    size_t i=(d->position[cl]-1)*cluster_size+(id-DATA_START)%cluster_size;
    return i<d->size/512 ? d->file+512*i : NULL;
}
static void disk_hook(VM *v,unsigned addr) {
    Volume *d=v->state;
    if (addr==0x0306c076) {
        unsigned lba=reg(v,UC_ARM_REG_R1),count=reg(v,UC_ARM_REG_R2),dest=reg(v,UC_ARM_REG_R3);
        if (reg(v,UC_ARM_REG_R0)!=0x30002 || !count || count>=128 || lba>=131072 || count>131072-lba)
            return fail_vm(v,"Invalid simulated FAT16 read.");
        ++d->reads;
        if (d->test==READ_ERROR && lba==DATA_START+2) return ret(v,1);
        uint8_t *p=ram(v,dest,count*512);
        if (!p) return fail_vm(v,"Invalid FAT16 sector destination.");
        for (unsigned i=0; i<count; ++i) {
            const uint8_t *src=sector(d,lba+i);
            if (src) memcpy(p+i*512,src,512); else memset(p+i*512,0,512);
        }
    } else if (addr==0x0306c0be) {
        return fail_vm(v,"Boot animation attempted a disk write.");
    } else if (addr==PRESENT) {
        uint8_t *bank=ram(v,sd_u32(AT(v,0x0306a0cc)),16384);
        if (!bank || d->draws>=d->count) return fail_vm(v,"Unexpected LCD refresh during boot.");
        const uint8_t *frame=d->file+512*(1+d->draws);
        uint32_t invert=d->test==INVERT ? UINT32_MAX : 0;
        for (unsigned x=0; x<128; ++x) {
            if (sd_u32(bank+x*128)!=(sd_u32(frame+4*x)^invert)) {
                fprintf(v->check->log,"Streamed frame %u, LCD column %u mismatch.\n",d->draws+1,x);
                return fail_vm(v,"SNOWBOOT.BIN framebuffer mismatch.");
            }
        }
        if (d->test==WHEEL) sd_put32(v->ram+RAM_LEN+0x50,((d->draws+1)%4)<<14);
        ++d->draws;
    } else if (addr==DELAY) {
        unsigned expected=d->test==WHEEL && d->waits ? d->period/4 : d->period;
        if (reg(v,UC_ARM_REG_R0)!=expected) return fail_vm(v,"Streamed frame period mismatch.");
        ++d->waits;
    }
    ret(v,0);
}
static const char *stream_case(VM *v,Volume *d,unsigned test) {
    static const unsigned addrs[]={0x0306c076,0x0306c0be,0x0306031c,WATCHDOG,REGION,PRESENT,
                                    DELAY,0x0306ad6e,0x0306adc6};
    memset(d,0,sizeof(*d));
    d->test=test;
    int full=test==FULL;
    if (full) {
        d->file=v->check->file;
        d->size=v->check->file_len;
    } else {
        d->file=d->small;
        d->size=sizeof(d->small);
        memcpy(d->small,test==INVALID?"BAD!":"SDB1",4);
        sd_put32(d->small+4,2);
        sd_put32(d->small+8,33);
        d->small[12]=test==VOL_SKIP?12:test==NO_SKIP?0:64;
        d->small[13]=test==WHEEL;
        for (unsigned i=0; i<512; ++i) {
            d->small[512+i]=(uint8_t)(i+5);
            d->small[1024+i]=(uint8_t)(i+93);
        }
    }
    d->count=sd_u32(d->file+4);
    d->period=sd_u32(d->file+8);
    memcpy(d->boot,"\xeb\x3c\x90SNOWDAY ",11);
    sd_put16(d->boot+11,512);
    d->boot[13]=full?8:1;
    d->boot[14]=1;
    d->boot[16]=2;
    sd_put16(d->boot+17,512);
    if (full) sd_put32(d->boot+32,131072); else sd_put16(d->boot+19,16384);
    d->boot[21]=248; d->boot[22]=64; d->boot[24]=32; d->boot[26]=64;
    d->boot[38]=0x29;
    memcpy(d->boot+43,"SNOWYDAY   FAT16   ",19);
    d->boot[510]=0x55; d->boot[511]=0xaa;
    if (test!=MISSING) {
        memcpy(d->dir,"SNOWBOOTBIN",11);
        d->dir[11]=0x20;
        sd_put16(d->dir+26,2);
        sd_put32(d->dir+28,test==TRUNCATED?1024:(uint32_t)d->size);
    }
    sd_put16(d->fat,0xfff8); sd_put16(d->fat+2,0xffff);
    unsigned n=full?(unsigned)((d->size+4095)/4096):3;
    unsigned prev=0;
    for (unsigned i=0; i<n; ++i) {
        unsigned cl=full?2+(i*3)%16000:(i==0?2:i==1?6:4);
        d->position[cl]=(uint16_t)(i+1);
        if (prev) sd_put16(d->fat+2*prev,cl);
        prev=cl;
    }
    sd_put16(d->fat+2*prev,0xffff);
    TRY(start(v,0,disk_hook,d));
    TRY(watch(v,addrs,LENGTH(addrs)));
    TRY(module(v,1,1));
    v->physical=test==VOL_SKIP?4:(test==NO_SKIP || test==SELECT_SKIP)?64:0;
    *AT(v,0x0300c6f0)=test==INVERT?2:0;
    sd_put16(AT(v,0x0300c7d8),0);
    if (test!=UNMOUNTED) {
        sd_put32(AT(v,0x03077e7c),0x30002);
        *AT(v,0x03077e75)=2;
        TRY(call(v,0x0305abfc,0,120000));
        REQUIRE(!reg(v,UC_ARM_REG_R0),"Player rejected the simulated FAT16 volume.");
        TRY(invoke(v,0x0305be84,0));
    }
    if (test==PENDING) TRY(invoke(v,0x0306b9a0,0x19b));
    d->reads=0;
    TRY(run_to(v,SCAN,SCAN+4,700000ull+(size_t)d->count*12000,1));
    int skipped=test==SELECT_SKIP || test==VOL_SKIP;
    int absent=test==MISSING || test==UNMOUNTED || test==PENDING || test==INVALID || test==TRUNCATED;
    if (test==UNMOUNTED || test==PENDING)
        REQUIRE(!d->reads,"Storage was accessed before mount or during an update.");
    unsigned expected=absent?0:skipped || test==READ_ERROR?1:d->count;
    REQUIRE(d->draws==expected && d->waits==(skipped?0:expected),
            "Incomplete streamed boot playback or incorrect fallback.");
    REQUIRE(!*AT(v,0x030789b8),"Boot file handle left open.");
    return NULL;
}
static const char *stream(VM *v) {
    if (!v->check->file_len) return NULL;
    FILE *log=v->check->log;
    fprintf(log,"test_sidecar_matches_every_project_pixel ... ok\n");
    Volume *d=malloc(sizeof(*d));
    REQUIRE(d,"Insufficient memory for simulated FAT16.");
    const char *error=NULL;
    for (unsigned test=0; test<CASES; ++test) {
        error=stream_case(v,d,test);
        if (error) {
            fprintf(log,"Boot simulation %u failed after %u draws: %s\n",test,d->draws,error);
            break;
        }
        if (test==FULL) fprintf(log,"test_full_animation_from_internal_storage_to_display ... ok\n");
    }
    free(d);
    if (!error) fprintf(log,"test_read_only_fragmented_file_and_fallbacks ... ok\n");
    return error;
}

/* Simulate the display driver, inactivity timer, live brightness, settings and
 * input wake routines against the generated firmware. */
typedef struct {
    uint32_t commands[64], frames[64], key;
    unsigned command_count, frame_count;
} Panel;
static const uint8_t oled[][5]={{10,36,97,245,255},{5,21,37,53,80}};

static void panel_hook(VM *v,unsigned addr) {
    Panel *s=v->state;
    if (addr==PANEL) {
        if (s->command_count>=LENGTH(s->commands)) return fail_vm(v,"Excess panel writes.");
        s->commands[s->command_count++]=reg(v,UC_ARM_REG_R0);
    } else if (addr==SCREEN) {
        if (s->frame_count>=LENGTH(s->frames)) return fail_vm(v,"Excess screensaver draws.");
        s->frames[s->frame_count++]=reg(v,UC_ARM_REG_R0);
    } else if (addr==0x0307b68c) {
        uint8_t *sp=ram(v,reg(v,UC_ARM_REG_SP),36);
        if (!sp) return fail_vm(v,"Invalid settings stack.");
        sd_put32(sp+32,s->key);
        return;
    }
    ret(v,0);
}
static const char *poll_display(VM *v,unsigned ticks) {
    sd_put32(AT(v,TICKS),sd_u32(AT(v,TICKS))+ticks);
    return invoke(v,0x0306aa54,0);
}
static const char *sleep_display(VM *v,Panel *s,int manual) {
    TRY(invoke(v,0x0305639c,0));
    if (manual) {
        TRY(invoke(v,0x0306b9a0,0x17));
        TRY(poll_display(v,0));
    } else {
        TRY(poll_display(v,1500));
        REQUIRE(!s->command_count && !s->frame_count && !*AT(v,POWERED_OFF),"Premature idle timeout.");
        TRY(poll_display(v,1));
    }
    REQUIRE(*AT(v,POWERED_OFF)==1,"Failed to enter display sleep.");
    return NULL;
}
static int wake_brightness(Panel *s) {
    if (!s->command_count || s->commands[s->command_count-1]!=0xaf) return 0;
    for (unsigned i=1; i<s->command_count; ++i)
        if (s->commands[i-1]==0x81 && s->commands[i]==0x24) return 1;
    return 0;
}
static const char *screensaver(VM *v) {
    Panel s={0};
    Check *c=v->check;
    unsigned level=c->p->brightness-1,first=240+c->embedded+c->animated;
    REQUIRE(level<5,"Invalid screensaver brightness.");
    TRY(start(v,4,panel_hook,&s));
    static const unsigned watches[]={PANEL,SCREEN,0x03055638,0x03059490,0x030594ca,0x030554ec};
    TRY(watch(v,watches,LENGTH(watches)));
    sd_put32(AT(v,0x03075640),0x0307a3e5);
    sd_put32(AT(v,0x03075650),0x0307a04b);
    sd_put32(AT(v,0x03075654),0x0307a067);
    *AT(v,0x0300c3e2)=0;
    *AT(v,0x0300c1a7)=1;
    for (unsigned disabled=0; disabled<=(c->saver!=0); ++disabled) {
        sd_put16(AT(v,PREFERENCE),disabled+(level<<8));
        for (int manual=0; manual<2; ++manual) {
            TRY(sleep_display(v,&s,manual));
            if (c->saver && !disabled) {
                REQUIRE(s.command_count==2 && s.commands[0]==0x81 && s.commands[1]==oled[0][level] &&
                        s.frame_count==1 && s.frames[0]==first,"Incorrect screensaver startup or brightness.");
                for (unsigned i=0; i<100; ++i) TRY(poll_display(v,1));
                unsigned expected=c->saver==1?1:1u+sd_u16(c->p->saver_rate)/100u;
                REQUIRE(s.frame_count==expected,"Incorrect screensaver frame timing.");
                for (unsigned i=0; i<expected; ++i)
                    REQUIRE(s.frames[i]==first+i%c->saver,"Incorrect screensaver frame order.");
                if (c->saver>1) {
                    sd_put32(AT(v,DIM),first+c->saver-1);
                    TRY(poll_display(v,100));
                    REQUIRE(s.frame_count==expected+1 && s.frames[expected]==first,"Incorrect screensaver loop.");
                }
            } else {
                TRY(poll_display(v,100));
                REQUIRE(s.command_count==3 && s.commands[0]==0xae && s.commands[1]==0xad &&
                    s.commands[2]==0x8b && !s.frame_count,"Display failed to turn off with screensaver disabled.");
            }
            s.command_count=s.frame_count=0;
            TRY(invoke(v,0x0305639c,0));
            TRY(poll_display(v,100));
            REQUIRE(!*AT(v,POWERED_OFF) && !s.frame_count && wake_brightness(&s),"Display wake failure.");
            s.command_count=0;
        }
    }
    if (c->saver) {
        static const unsigned keys[]={4,8,64,0x8000,0x4000};
        sd_put16(AT(v,PREFERENCE),level<<8);
        for (unsigned i=0; i<LENGTH(keys); ++i) {
            TRY(sleep_display(v,&s,1));
            s.command_count=s.frame_count=0;
            if (i<3) {
                sd_put32(AT(v,0x0300c090),0x10000000|keys[i]);
                *AT(v,0x0300c0ac)|=1;
            } else {
                *AT(v,0x0300bec0+(i==3?2:3))=1;
                sd_put32(AT(v,0x0300bec8),1);
            }
            TRY(invoke(v,0x03063322,0));
            REQUIRE(!*AT(v,POWERED_OFF) && !sd_u32(AT(v,DIM)) && wake_brightness(&s),
                    "Input failed to stop the screensaver or restore brightness.");
            TRY(invoke(v,0x03064d36,0));
            TRY(poll_display(v,100));
            REQUIRE(!s.frame_count,"Screensaver continued after user input.");
        }
    }
    fprintf(c->log,"PASS: screensaver (%u frames), manual display off, idle timeout and wake brightness.\n",c->saver);
    return NULL;
}

static const char *settings(VM *v,Panel *s) {
    TRY(start(v,32,panel_hook,s));
    *AT(v,0x0300c844)=10;
    if (s) {
        TRY(module(v,4,0));
        sd_put32(AT(v,0x03075640),0x0307a3e5);
        static const unsigned addrs[]={PANEL,0x0307b68c,0x030713d4};
        TRY(watch(v,addrs,LENGTH(addrs)));
    }
    put(v,UC_ARM_REG_R1,0x0300e942);
    TRY(invoke(v,0x03069218,0x123));
    sd_put32(AT(v,0x03005164),0x0300e942);
    sd_put16(AT(v,0x0300515a),v->check->p->rows[4][0]);
    return NULL;
}
static const char *preview(VM *v) {
    static const unsigned levels[]={3,4,0,1,0,4};
    for (unsigned type=0; type<2; ++type) for (unsigned save=0; save<2; ++save) {
        Panel s={0};
        TRY(settings(v,&s));
        *AT(v,0x0300c3e2)=(uint8_t)type;
        *AT(v,0x0300c1a7)=1;
        sd_put32(AT(v,PREFERENCE),0x00530200);
        TRY(invoke(v,0x0307b308,0x113));
        REQUIRE(!s.command_count,"Unexpected brightness change entering screensaver settings.");
        sd_put16(AT(v,0x0300515a+24),1);
        TRY(invoke(v,0x0307b308,0x117));
        REQUIRE(s.command_count==2 && s.commands[0]==0x81 && s.commands[1]==oled[type][2],
                "Incorrect initial brightness.");
        for (unsigned i=0; i<LENGTH(levels); ++i) {
            s.command_count=0;
            s.key=i<4?0x40000004:0x40000008;
            TRY(invoke(v,0x0307b60c,0));
            REQUIRE(s.command_count==2 && s.commands[0]==0x81 && s.commands[1]==oled[type][levels[i]] &&
                    *AT(v,0x0300c1a7)==1 && *AT(v,PREFERENCE+1)==2,"Incorrect live brightness preview.");
        }
        s.command_count=0;
        s.key=save?0x40000040:0x20000040;
        TRY(call(v,0x0307b60c,0,130000));
        REQUIRE(s.command_count==2 && s.commands[0]==0x81 && s.commands[1]==oled[type][1] &&
                *AT(v,0x0300c1a7)==1 && sd_u32(AT(v,PREFERENCE))==(save?0x00530400u:0x00530200u),
                "Screensaver brightness save or cancel failed.");
    }
    fprintf(v->check->log,"test_screen_saver_brightness_preview ... ok\n");
    return NULL;
}
static const char *restore(VM *v,unsigned saved,unsigned update,unsigned *value) {
    static const uint8_t raw[]={1,255,2,3,4,5,6,7},expected[]={1,1,2,3,4,5,6,7,12,1};
    TRY(start(v,1,NULL,NULL));
    put(v,UC_ARM_REG_R12,0x0300c190);
    put(v,UC_ARM_REG_R0,1);
    memcpy(AT(v,STACK+0x2c8+0x252),raw,sizeof(raw));
    sd_put32(AT(v,STACK+0x2c8+0x25c),saved);
    sd_put16(AT(v,STACK+0x2c8+0x2d2),update);
    sd_put16(AT(v,0x0300c190+0x25a),0x010c);
    TRY(run_to(v,0x0307ab54,0x0307ab9c,64,0));
    REQUIRE(!memcmp(AT(v,0x0300c190+0x252),expected,sizeof(expected)),"Display restore changed neighboring settings.");
    *value=sd_u32(AT(v,PREFERENCE));
    return NULL;
}
static const char *enter(VM *v,unsigned id,unsigned stop) {
    put(v,UC_ARM_REG_R0,id);
    put(v,UC_ARM_REG_LR,STACK|1);
    return run_to(v,0x0307b308,stop,125000,0);
}
static const char *preferences(VM *v) {
    if (!v->check->saver) return NULL;
    unsigned defaults,actual;
    TRY(restore(v,0,0,&defaults));
    REQUIRE((defaults&65535)==((unsigned)v->check->p->brightness-1)*256,"Incorrect default screensaver setting.");
    TRY(restore(v,defaults|65535,0,&actual));
    REQUIRE(actual==defaults,"Invalid display preferences did not reset.");
    static const unsigned changes[][2]={{0,1},{1,0},{1,4},{0,0}};
    unsigned saved=defaults;
    for (unsigned i=0; i<LENGTH(changes); ++i) {
        unsigned index=changes[i][0],choice=changes[i][1],shift=index*8;
        TRY(settings(v,NULL));
        sd_put32(AT(v,PREFERENCE),saved);
        *AT(v,0x0300c1a7)=3;
        *AT(v,PREFERENCE-1)=1;
        TRY(enter(v,0x113,0x0307b51a));
        sd_put16(AT(v,0x0300515a+24),index);
        TRY(enter(v,index?0x117:0x114,0x0307b51a));
        REQUIRE(sd_u16(AT(v,0x0300515a+48))==((saved>>shift)&255),"Incorrect restored screensaver cursor.");
        sd_put16(AT(v,0x0300515a+48),choice);
        TRY(enter(v,(index?0x118:0x115)+choice,0x03071424));
        uint8_t *block=ram(v,reg(v,UC_ARM_REG_SP),0x260);
        saved=(saved&~(255u<<shift))|(choice<<shift);
        REQUIRE(block && block[0x17]==3 && block[0x25b]==1 && sd_u32(block+0x25c)==saved,
                "Incorrect screensaver preferences written to storage.");
        TRY(restore(v,saved,0,&actual));
        REQUIRE(actual==saved,"Screensaver preferences did not persist.");
        if (!i) {
            TRY(restore(v,saved,300,&actual));
            REQUIRE(actual==defaults,"Stale screensaver settings after update.");
        }
    }
    fprintf(v->check->log,"test_screen_saver_preferences ... ok\n");
    return preview(v);
}

const char *sd_verify_runtime(const uint8_t *stock,const uint8_t *image,
                              const SDProject *p,const uint8_t *art,size_t art_len,
                              const uint8_t *sidecar,size_t sidecar_len,FILE *log) {
    REQUIRE(stock && image && p && log,"Invalid firmware verification request.");
    Check c={.stock=stock,.image=image,.p=p,.file=sidecar,.file_len=sidecar_len,.log=log};
    TRY(decode(&c,art,art_len));
    VM v={.check=&c};
    const char *error=unicorn_open(&v.api);
    if (!error) {
        v.ram=VirtualAlloc(NULL,RAM_LEN+4096,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
        if (!v.ram) error="Cannot allocate ARM test memory.";
    }
    if (!error) error=boot(&v);
    if (!error) error=stream(&v);
    if (!error) error=power_off(&v);
    if (!error) error=renderer(&v);
    if (!error) error=screensaver(&v);
    if (!error) error=preferences(&v);
    teardown(&v);
    if (v.ram) VirtualFree(v.ram,0,MEM_RELEASE);
    if (v.api.library) FreeLibrary(v.api.library);
    if (error) fprintf(log,"FAIL: %s\n",error);
    return error;
}
