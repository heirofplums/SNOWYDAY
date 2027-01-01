/* Native Thumb regression checks for the V3 player, using only simulated I/O.
 * Each test loads the selected image and calls the player's own entry points.
 * All execution is bounded. Only synthetic PCM and metadata are used here. */
#include "playback_check.h"
#include <unicorn/unicorn.h>
#include <stdlib.h>

enum {
    STACK=0x03040000, TICKS=0x0300c170, MODE=0x0300c1fd, PL=0x0300c834,
    TRACK=0x0303d000, MS=0x030394e8, CODEC=0x03039c74, BBS=0x03039c00,
    SOURCE=0x03041000, TOGGLE=0x0303509c, BUF_A=0x0302309c, BUF_B=0x0302c09c,
    PREF=0x0300c3eb, GLB=0x03089140, GLD=GLB+0x60, GL_MAGIC=0x314c4721,
    PEND=0x03087c40, SHIM=0x03087c44, RESET=0x03087c4c, PREFETCH=0x03087c54,
    FLAC_GATE=0x03087c5c, INFO=0x010529b0, RING=GLD+0x300, SEG=0x03092138-RING,
    RING_SIZE=SEG+(0x0309fe00-0x03093390), MP3_EXTRA=0xd800, MP3_SEG=0x6c00, GUARD=0x0302e49c,
    HEAD_BLOCKS=12,
    LOOP=0x03083774, CHECK_MSG=0x0306ba00, READ_DB=0x0306bccc, TAGS=0x03039708
};
#define LEN(a) (sizeof(a)/sizeof((a)[0]))
#define CHECK(expr) do { if (!(expr) || v->fault) { \
    fprintf(v->log, "FAIL: V3 %s at line %d, PC %08x: %s\n", \
            __func__, __LINE__, v->cpu ? reg(v,UC_ARM_REG_PC) : 0, #expr); return 0; \
} } while (0)

typedef struct {
    const uint8_t *image;
    const SDProject *p;
    FILE *log;
    uc_engine *cpu;
    unsigned fault, events[32], n, window, arg, drawn, flushed, reads;
    unsigned cue, commands, record[5];
    uint8_t tags[1024];
    const uint32_t *next;
} VM;

static void put(VM *v, uint32_t addr, const void *buf, size_t len) {
    if (len && uc_mem_write(v->cpu, addr, buf, len)) v->fault = 1;
}
static void get(VM *v, uint32_t addr, void *buf, size_t len) {
    if (uc_mem_read(v->cpu, addr, buf, len)) {
        memset(buf, 0, len);
        v->fault = 1;
    }
}
static void w(VM *v, uint32_t addr, uint32_t x) { put(v,addr,&x,4); }
static void byte(VM *v, uint32_t addr, uint8_t x) { put(v,addr,&x,1); }
static uint32_t r(VM *v, uint32_t addr) {
    uint32_t x;
    get(v,addr,&x,4);
    return x;
}
static int same(VM *v, uint32_t addr, const void *buf, size_t len) {
    uint8_t actual[8192];
    if (len > sizeof(actual)) return 0;
    get(v,addr,actual,len);
    return !memcmp(actual,buf,len);
}
static uint32_t reg(VM *v, int which) {
    uint32_t val = 0;
    if (uc_reg_read(v->cpu,which,&val)) v->fault = 1;
    return val;
}
static void set(VM *v, int which, uint32_t val) {
    if (uc_reg_write(v->cpu,which,&val)) v->fault = 1;
}
#define R(i) reg(v,UC_ARM_REG_R##i)
#define SET(i,x) set(v,UC_ARM_REG_R##i,(x))
static void ret(VM *v, uint32_t val) {
    SET(0,val);
    set(v,UC_ARM_REG_PC,reg(v,UC_ARM_REG_LR));
}

static void simulated_io(uc_engine *cpu, uint64_t pc, uint32_t size, void *user) {
    VM *v = user;
    uint32_t a=R(0), b=R(1), c=R(2), d=R(3);
    (void)size;
    switch (pc) {
    case 0x0306b9a0: /* Let the real event queue process this message. */
        if (v->n < LEN(v->events)) v->events[v->n++] = a;
        else v->fault=1;
        return;
    case 0x0306bbca: v->window=a; v->arg=b; break;
    case 0x030675ec: w(v,a,0); break;
    case 0x0306a282:
        if (a > SD_IMAGE_SIZE || c > SD_IMAGE_SIZE-a) v->fault=1;
        else put(v,b,v->image+a,c);
        break;
    case 0x0305228c: if (b==104 && c==25) v->drawn=a; break;
    case 0x030653f8: if (!a && !b && c==128) ++v->flushed; break;
    case 0x0305d1cc: ret(v,12); return;
    case CHECK_MSG:
        if (v->cue) {
            if (a!=0x1db) v->fault=1;
            break;
        }
        /* fall through */
    case LOOP:
    case 0x030605b6: uc_emu_stop(cpu); return;
    case 0x030862b0:
    case 0x030862b8:
        if (v->cue) {
            if (a!=7) v->fault=1;
            v->commands++;
            w(v,b,30008);
            break;
        }
        ++v->reads;
        if (v->next) {
            unsigned side=r(v,TOGGLE)&1, dest=side?BUF_B:BUF_A;
            byte(v,TOGGLE,side^1); put(v,dest,v->next,4608);
            w(v,SOURCE-8,dest); w(v,SOURCE-4,1152); ret(v,1); return;
        }
        w(v,SOURCE-8,SOURCE); w(v,SOURCE-4,1152); ret(v,1); return;
    case READ_DB:
        if (v->cue) {
            uint16_t slot=7;
            uint32_t base=100*512+slot*2048;
            if (a!=0x30001) v->fault=1;
            if (b==10*512+26 && c==2) put(v,d,&slot,2);
            else if (b>=base && b-base<20 && c<=20-(b-base))
                put(v,d,(uint8_t *)v->record+(b-base),c);
            else if (b>=base+1024 && b-base<2048 && c<=2048-(b-base))
                put(v,d,v->tags+(b-base-1024),c);
            else v->fault=1;
            v->reads++;
        } else {
            static const uint16_t titles[3][128] = {u"Echo 2",u"Echo 10",u"ECHO 2"};
            if (b%2048!=0x600 || b/2048>=3) v->fault=1;
            else put(v,d,titles[b/2048],256);
        }
        break;
    }
    ret(v,0);
}

static int hooks(VM *v, const unsigned *addresses, unsigned n) {
    for (unsigned i=0; i<n; ++i) {
        uc_hook hook;
        CHECK(!uc_hook_add(v->cpu,&hook,UC_HOOK_CODE,(void *)simulated_io,v,addresses[i],addresses[i]));
    }
    return 1;
}
#define HOOKS(...) do { const unsigned entries[]={__VA_ARGS__}; CHECK(hooks(v,entries,LEN(entries))); } while (0)

static int load(VM *v, unsigned index) {
    const uint8_t *entry=v->image+0x208+32*index;
    for (int i=0; i<2; ++i,entry+=12) {
        unsigned base=sd_u32(v->image+0x200), addr=sd_u32(entry), n=sd_u32(entry+8);
        CHECK(addr>=base && n<=SD_CODE_END-512 && addr-base<=SD_CODE_END-512-n);
        put(v,sd_u32(entry+4),v->image+512+(addr-base),n);
    }
    static const uint8_t zero[4096]={0};
    uint32_t target=sd_u32(entry), n=sd_u32(entry+4);
    CHECK(n<=0x100000);
    for (unsigned i=0;i<n;i+=4096) put(v,target+i,zero,n-i<4096?n-i:4096);
    return !v->fault;
}

static int start(VM *v, unsigned mod) {
    if (v->cpu) uc_close(v->cpu);
    *v=(VM){.image=v->image,.log=v->log,.p=v->p};
    CHECK(!uc_open(UC_ARCH_ARM,UC_MODE_THUMB,&v->cpu));
    CHECK(!uc_mem_map(v->cpu,0x03000000,0x100000,UC_PROT_ALL));
    CHECK(load(v,0) && load(v,mod));
    byte(v,0x0300c3e2,1);
    w(v,0x0300c48c,sd_u32(v->image+0xf8));
    byte(v,0x0300c1a0,2); byte(v,0x0300c1b0,1); byte(v,0x0300c1be,10);
    byte(v,0x0300c844,mod==32 ? 10 : 0);
    HOOKS(0x0306b9a0,0x0306bbca,0x030675ec,0x0306a282,0x03071f44,0x0307070e);
    return 1;
}

static int run(VM *v, unsigned from, unsigned end, unsigned limit) {
    CHECK(!uc_emu_start(v->cpu,from|1,end,0,limit));
    return !v->fault;
}
static uint32_t call(VM *v, unsigned from, unsigned arg) {
    SET(0,arg);
    set(v,UC_ARM_REG_SP,STACK); set(v,UC_ARM_REG_LR,STACK|1);
    if (!run(v,from,STACK,100000) || reg(v,UC_ARM_REG_PC)!=STACK ||
        reg(v,UC_ARM_REG_SP)!=STACK) v->fault=1;
    return R(0);
}
static uint32_t step(VM *v, unsigned addr) {
    set(v,UC_ARM_REG_SP,STACK);
    if (!run(v,addr,addr+4,50000) || reg(v,UC_ARM_REG_PC)!=addr+4 ||
        reg(v,UC_ARM_REG_SP)!=STACK) v->fault=1;
    return R(0);
}

static int repeat(VM *v) {
    if (!v->p->custom) return 1;
    const unsigned title=0x03004dfc;
    for (unsigned mode=0;mode<8;++mode) {
        unsigned next=(mode+1)&3, shuffle=(mode&3)==3;
        CHECK(start(v,27));
        w(v,MODE,mode|(shuffle<<16)); byte(v,0x0300c331,mode>>2);
        set(v,UC_ARM_REG_SP,STACK-16); w(v,STACK-4,STACK|1); SET(6,1);
        CHECK(run(v,0x03063b04,STACK,128) && reg(v,UC_ARM_REG_PC)==STACK &&
              reg(v,UC_ARM_REG_SP)==STACK);
        CHECK((r(v,MODE)&0xff00ff)==((mode&4)|next|((next==3)<<16)));
        unsigned change=shuffle!=(next==3);
        CHECK(v->n==2+change && (!change || v->events[0]==0x114) &&
              v->events[change]==0x113 && v->events[1+change]==0x43);
        w(v,title,(300<<16)|3); w(v,title+0x14,8); w(v,title+0x2c,35); w(v,TICKS,10);
        HOOKS(0x03069194,0x03069170,0x03052a76,0x0305228c,0x030653f8);
        call(v,0x0307ccc2,0);
        CHECK(v->drawn==0x7b+next && v->flushed && r(v,title+0x2c)==36);
        for (unsigned j=0;j<v->n;j++) CHECK(v->events[j]!=0x49);
    }
    return 1;
}

static int navigation(VM *v) {
    if (v->p->stock_library) return 1;
    const unsigned saved=STACK+0x2c8, settings=0x0300c190, track=0x03022fb8;
    uint8_t restored[17][3];
    CHECK(start(v,1));
    for (unsigned i=0;i<17;++i) {
        unsigned mode=i?((i-1)>>1):3, visible=i?mode:2;
        put(v,saved+0x6d,(uint8_t[]){mode,0,i?((i-1)&1):1},3);
        set(v,UC_ARM_REG_SP,STACK);
        if (!i) { SET(1,2); CHECK(run(v,0x0307aa6a,0x0307aa6e,4)); }
        SET(4,saved); SET(7,settings);
        CHECK(run(v,0x0307ae26,0x0307ae62,32) && reg(v,UC_ARM_REG_PC)==0x0307ae62);
        get(v,settings+0x6d,restored[i],3);
        CHECK(restored[i][0]==visible && restored[i][1]==visible && restored[i][2]==((visible&3)==3));
    }
    CHECK(start(v,33));
    HOOKS(0x0305d1cc,0x030605b6);
    for (unsigned i=0;i<17;++i) {
        unsigned shuffle=restored[i][2];
        put(v,settings+0x6d,restored[i],3);
        for (int browser=0;browser<2;++browser) {
            w(v,PL+12,!shuffle); w(v,track+0x20,!shuffle);
            set(v,UC_ARM_REG_SP,STACK);
            SET(4,track); SET(6,settings); SET(8,PL);
            CHECK(run(v,0x030834dc,0x030834e8,8));
            CHECK(r(v,track+0x1c)==restored[i][0] && r(v,track+0x20)==shuffle);
            w(v,PL+0xf2,browser?10:0);
            unsigned end=browser?0x030604c0:0x0308356e;
            CHECK(run(v,0x0308355a,end,64) && reg(v,UC_ARM_REG_PC)==end && (r(v,PL+12)&65535)==shuffle);
            for (int direction=-1;direction<=1;direction+=2) {
                w(v,PL,12|(6<<16)); set(v,UC_ARM_REG_SP,STACK); SET(0,PL); SET(1,direction);
                CHECK(run(v,0x03060554,0x030608e8,64));
                CHECK(reg(v,UC_ARM_REG_PC)==(shuffle?0x030605b6:0x030608e8));
                CHECK(shuffle || (r(v,PL)>>16)==(unsigned)(6+direction));
            }
        }
    }
    return 1;
}

static int shuffle(VM *v) {
    if (!v->p->shuffle) return 1;
    unsigned pos=0;
    for (unsigned i=0;i<6 && v->p->order[i]!=5;++i) {
        CHECK(v->p->order[i]<6);
        pos+=v->p->enabled[v->p->order[i]];
    }
    const unsigned opens[][2]={{0,0},{0x0307d6a8,0x0307db4c},{0x0307db4c,0x0307d844},{0x0307cf50,0x0307cf50}};
    for (unsigned t=0;t<4;++t) {
        unsigned n=t<2?t:77;
        CHECK(start(v,21));
        for (unsigned i=0;i<320;i++) {
            unsigned b=i/160*20+i%20, mask=1u<<(i/20%8);
            CHECK(!!(r(v,0x0307a86c+b)&mask)==(v->p->shuffle_icon[i]=='0'));
        }
        w(v,0x0300e6f0,pos); w(v,0x0300c1c0,n);
        call(v,0x0307ae6e,0);
        CHECK(v->window==(n?2:1));
        if (!n) { CHECK(!(r(v,MODE)&0xff0003)); continue; }
        CHECK(r(v,v->arg)==0x850000 && load(v,23));
        CHECK(!uc_mem_map(v->cpu,0xe000e000,4096,UC_PROT_ALL));
        w(v,0x0300e7f4,0x85); w(v,0x0300ea58,n); w(v,MODE,4);
        w(v,0xe000e018,0x891); w(v,TICKS,0x741);
        CHECK(step(v,0x0307cc82)==0x40000040 && (r(v,0x0300ea64)&65535)==(0x891^0x741)%n);
        CHECK((r(v,MODE)&0xff00ff)==0x10007 && (r(v,0x0300e7f4)&65535)==0x5a);
        CHECK(v->n>=2 && v->events[v->n-2]==0x113 && v->events[v->n-1]==0x114);
        SET(0,0); CHECK(step(v,0x0307cc82)==0 && load(v,24));
        for (unsigned turn=0;turn<2;turn++) {
            unsigned entry=opens[t][turn];
            if (entry==0x0307d844) CHECK(load(v,31));
            SET(0,3); step(v,entry);
            CHECK(v->window==3 && (r(v,0x03004102)&255)==1-turn && (r(v,MODE)&0xff00ff)==(turn?4:0x10007));
        }
    }
    return 1;
}

static int power_saving(VM *v, const uint8_t *stock) {
    /* Only the selected codec rows may request alternate clock rates. */
    CHECK(start(v,1));
    const uint8_t *module=stock+0x208;
    unsigned off=512+sd_u32(module)-sd_u32(stock+0x200);
    unsigned base=sd_u32(module+4);
    CHECK(off<=SD_CODE_END && base<=0x03064fcc && 0x03077674+36*28-base<=SD_CODE_END-off);
    for (unsigned i=0;i<36;i++) {
        unsigned addr=0x03077674+i*28;
        unsigned mhz=(i>=5 && i<=11)?96:(i>=14 && i<=16)?192:(i==19 || i==20)?240:0;
        uint32_t expected[]={i,0,0,0,0,mhz*1000000,mhz*1000000};
        const void *row=stock+off+(addr-base);
        if (mhz && v->p->clocks) row=expected;
        CHECK(same(v,addr,row,28));
    }
    CHECK(same(v,0x03064fcc,v->p->idle?(const uint8_t *)"\x1f\x20":stock+off+(0x03064fcc-base),2));
    CHECK(same(v,0x03064fd4,v->p->idle?(const uint8_t *)"\x08\xd0":stock+off+(0x03064fd4-base),2));
    static const unsigned wheel[][2]={{0,0x0306bc2c},{1,0x0307b378},{9,0x0307d806},{33,0x03083748}};
    for (unsigned i=0;i<LEN(wheel);++i) {
        unsigned mod=wheel[i][0], a=wheel[i][1];
        module=stock+0x208+32*mod;
        if (mod) CHECK(load(v,mod));
        unsigned orig=512+sd_u32(module)-sd_u32(stock+0x200)+(a-sd_u32(module+4));
        CHECK(orig<=SD_CODE_END-4);
        CHECK(r(v,a)==(v->p->wheel?0x727af44fu:sd_u32(stock+orig)));
    }
    return 1;
}

static int file_notice(VM *v) {
    const unsigned notice=0x0300465c, player=0x0300e6a4;
    CHECK(start(v,27));
    if (v->p->stock_library && !v->p->refresh) {
        CHECK(r(v,notice+8)==0x03061003);
        return 1;
    }
    CHECK(r(v,notice+8)==0x0307306d);
    HOOKS(0x0306a75e,0x0306a770,0x0306a7fa,0x0306a78a,0x0306a736);
    w(v,0x0300cbf4,0x03023084); w(v,0x03023094,0x0306103b);
    w(v,PL,(3<<16)|8); w(v,PL+0xf2,10); w(v,MS+12,TRACK); w(v,TRACK+0x1c,2);
    call(v,0x0306b9a0,0x55); call(v,r(v,player+8),0);
    CHECK(r(v,player)==notice);
    w(v,0x0300c090,0x40000040); w(v,0x0300c0ac,r(v,0x0300c0ac)|1);
    call(v,r(v,notice+8),0);
    CHECK(!r(v,player));
    call(v,r(v,player+8),0);
    CHECK(v->window==9 && (r(v,v->arg+1)&65535)==3 && !r(v,0x0300cbf4));
    return 1;
}

static int library(VM *v) {
    const unsigned raw=0x03038000, live=0x0300c190;
    const uint16_t counts[]={3,65535,0,42,65535,65534,1}, restored[]={3,0,0,42,0,65534,1};
    static const unsigned cases[][3]={{300,0,0},{300,2,1},{0,0,0},{0,2,1},{65535,1,0}};
    for (unsigned i=0;i<LEN(cases);++i) {
        unsigned marker=cases[i][0], mode=cases[i][1], requested=cases[i][2];
        CHECK(start(v,1));
        uint8_t zero[0x2d8]={0};
        put(v,raw,zero,sizeof(zero)); put(v,live,zero,sizeof(zero));
        put(v,raw+0x2e,counts,sizeof(counts)); put(v,raw+0x2d2,&marker,2);
        byte(v,raw+0x240,mode); byte(v,raw+0x42,requested);
        w(v,raw+0x249,0x55aa); byte(v,live+0x2a,2); byte(v,0x03004908,0);
        SET(0,1); SET(1,2); SET(4,raw); SET(6,0); SET(7,live);
        CHECK(run(v,0x0307b0b6,0x0307b152,256) && reg(v,UC_ARM_REG_PC)==0x0307b152);
        CHECK(same(v,live+0x2e,restored,sizeof(restored)) && !(r(v,live+0x2d2)&65535));
        SET(4,0); SET(5,live);
        CHECK(run(v,0x0307b6d8,0x0307b6e4,256) && reg(v,UC_ARM_REG_PC)==0x0307b6e4);
        unsigned full=v->p->refresh && marker==300, drive=v->p->internal?2:4;
        if (v->p->refresh) CHECK(r(v,0x0307b104)==(full?drive:0));
        CHECK((r(v,live+0x2a)&255)==(full?drive:2) && !(r(v,0x03004908)&255) &&
              (r(v,live+0x240)&255)==mode && (r(v,live+0x42)&65535)==(unsigned)(full || (mode==2 && requested)));
    }
    if (v->p->stock_library) return 1;
    CHECK(start(v,40));
    uint8_t block[0x0309f258-0x0309d168];
    memset(block,0x5a,sizeof(block)); put(v,0x0309d168,block,sizeof(block));
    call(v,0x0307d148,0);
    memset(block,0,sizeof(block)); get(v,0x0307d184,block,0x0309debc-0x0309d168);
    CHECK(same(v,0x0309d168,block,0x0309debc-0x0309d168));
    CHECK(same(v,0x0309debc,block+(0x0309debc-0x0309d168),0x0309f258-0x0309debc));
    w(v,0x0300c174,0); w(v,0x0300e708,0x600); w(v,0x0300e70c,0);
    HOOKS(READ_DB);
    static const uint16_t sort[][3]={{0,1,0},{1,0,2},{0,2,1}};
    for (unsigned i=0;i<LEN(sort);++i) {
        for (unsigned j=0;j<2;j++) {
            uint16_t name[]={'E','C','H','O',sort[i][j]};
            put(v,0x03034000+j*256,name,sizeof(name));
        }
        SET(1,0x03034100);
        CHECK(call(v,0x0307c270,0x03034000)==sort[i][2]);
    }
    for (unsigned title=0x88; title<=0x8a; ++title) {
        CHECK(start(v,23));
        HOOKS(0x0307c624);
        w(v,0x03030000,title<<16); SET(4,0x03030000);
        w(v,0x0300e824,77); w(v,0x0300e834,11);
        step(v,0x0307b2da);
        CHECK(r(v,0x0300e834)==(title==0x88?77+0x52820:title==0x8a?77+0x52380:11));
        for (int j=0;j<2;++j) {
            w(v,0x0300e7f4,title); w(v,0x03030000,3); SET(1,0x03030000);
            step(v,j?0x0307d4c0:0x0307d346);
            CHECK(r(v,0x03030000)==(title==0x88?9:title==0x8a?7:3));
        }
        if (title==0x88) CHECK((r(v,0x0300e828)&65535)==0x100 &&
            r(v,0x0300e830)==77+0x52800 && r(v,0x0300e838)==77+0x528a0);
    }
    return 1;
}

static int gapless_menu(VM *v) {
    const unsigned title=0x10e, enabled=0x10f, disabled=0x110;
    unsigned row=0;
    for (unsigned lang=0;lang<21;++lang) {
        unsigned off=sd_u32(v->image+0xf8);
        CHECK(off==7560402);
        unsigned records=sd_u32(v->image+off+2+4*lang);
        CHECK(records==86+430*258*lang);
        const uint8_t *base=v->image+off+records, *parent=base+0xf0*258, *sub=base+title*258;
        unsigned count=sd_u16(parent+14);
        CHECK(count>=1 && count<=7);
        row=count-1;
        CHECK(sd_u16(parent+16+2*row)==title && sd_u16(sub)==title && sd_u16(sub+2)==0xf0 &&
              sd_u16(sub+4)==row && sd_u16(sub+6)==enabled && sd_u16(sub+14)==2 &&
              sd_u16(sub+16)==enabled && sd_u16(sub+18)==disabled && sd_u16(sub+58));
        for (unsigned i=0;i<2;++i) {
            const uint8_t *item=base+(enabled+i)*258;
            CHECK(sd_u16(item)==enabled+i && sd_u16(item+2)==title && sd_u16(item+4)==i &&
                  sd_u16(item+6)==65535 && sd_u16(item+8)==(i?enabled:65535) &&
                  sd_u16(item+10)==(i?65535:disabled) &&
                  !memcmp(item+58,base+(0xf9-i)*258+58,200));
        }
    }
    for (unsigned i=0;i<3;++i) {
        unsigned old=i==2?255:i, choice=i!=1;
        CHECK(start(v,1));
        SET(12,0x0300c190); set(v,UC_ARM_REG_SP,STACK);
        put(v,STACK+0x522,(uint8_t[]){12,old,0},3); byte(v,PREF+1,20);
        CHECK(run(v,0x0307ab9c,0x0307aba4,2));
        uint8_t saved[3]; get(v,PREF-1,saved,3);
        CHECK(saved[0]==12 && saved[1]==old && saved[2]==20);
        CHECK(start(v,32));
        SET(1,0x0300e942); call(v,0x03069218,0xf0);
        w(v,0x03005164,0x0300e942); put(v,0x0300515a,&row,2); put(v,PREF-1,saved,3);
        for (unsigned j=0;j<2;++j) {
            unsigned stop=j?0x0307d30e:0x0307b51a;
            SET(0,j?enabled+choice:title); set(v,UC_ARM_REG_SP,STACK); set(v,UC_ARM_REG_LR,STACK|1);
            CHECK(run(v,0x0307b308,stop,20000) && reg(v,UC_ARM_REG_PC)==stop);
            if (!j) {
                CHECK((r(v,0x03005172)&65535)==(unsigned)(old==1));
                put(v,0x03005172,&choice,2);
            }
        }
        CHECK(same(v,PREF-1,(uint8_t[]){12,choice,20},3));
    }
    return 1;
}

static int cue_join(VM *v) {
    /* Only the library and decoder mailbox are virtual. Execute V3's
     * chapter, metadata, clock and refill handlers in order. */
    for (unsigned t=0;t<3;++t) {
        CHECK(start(v,33) && load(v,45));
        v->cue=1;
        static const uint16_t tags[4][128]={u"Chapter two",u"Artist",u"Album",u"Genre"};
        memcpy(v->tags,tags,sizeof(tags));
        memcpy(v->record,(unsigned[]){47,9+(t==1),1,30000,61000},sizeof(v->record));
        if (t==2) byte(v,PREF,1);
        w(v,GLD,GL_MAGIC); w(v,CODEC,6); w(v,MS+12,TRACK);
        w(v,TRACK,90000); w(v,TRACK+4,29990); w(v,TRACK+0x1c,2);
        w(v,PL,3|(1<<16)); w(v,PL+0x34,47); w(v,PL+0x38,9);
        w(v,PL+0x44,1); w(v,PL+0x4c,30000); w(v,PL+0xf2,3|(2<<16));
        w(v,PL+0xf8,100); w(v,PL+0xfc,10); w(v,PL+0x114,12);
        uint8_t before[0x140], old[1018];
        memset(old,0x5a,sizeof(old)); put(v,TAGS,old,sizeof(old)); get(v,PL,before,sizeof(before));
        HOOKS(READ_DB,0x030862b8,CHECK_MSG);
        SET(5,MS); set(v,UC_ARM_REG_SP,STACK);
        CHECK(run(v,0x03083bba,0x03083bd8,25000) && reg(v,UC_ARM_REG_PC)==0x03083bd8 &&
              reg(v,UC_ARM_REG_SP)==STACK && v->commands==1 && r(v,TRACK+4)==30008);
        if (t==0) {
            CHECK((r(v,PL)>>16)==2 && (r(v,PL+4)>>16)==2 && (r(v,PL+0x104)&65535)==1 &&
                  r(v,PL+0x48)==30000 && r(v,PL+0x4c)==61000);
            CHECK(v->n==4 && !memcmp(v->events,(unsigned[]){0xf7,0x23,0x110,0x39},4*sizeof(unsigned)));
            for (unsigned i=0;i<4;++i) CHECK(same(v,TAGS+254*i,tags[i],254));
        } else {
            CHECK(!v->n && same(v,PL,before,sizeof(before)) && same(v,TAGS,old,sizeof(old)));
            if (t==2) CHECK(!v->reads);
        }
        SET(8,MS+12); SET(1,PL);
        CHECK(run(v,0x0306444e,0x03064476,5) && reg(v,UC_ARM_REG_PC)==(t?0x0306445a:0x03064476));
    }
    return 1;
}

static void flac_fixture(VM *v) {
    put(v,INFO,(uint32_t[]){44100,2,16,4096},16);
    put(v,INFO+24,&(uint64_t){4*44100},8);
    put(v,INFO+40,&(uint64_t){3*44100},8);
    put(v,BBS+12,(uint32_t[]){16,44100,2},12);
}

static int flac(VM *v) {
    CHECK(start(v,33) && !uc_mem_map(v->cpu,0x01000000,0x60000,UC_PROT_ALL));
    CHECK(load(v,78) && load(v,45));
    flac_fixture(v); w(v,INFO+40,0);
    unsigned context=r(v,0x01004694);
    const uint64_t samples[]={0,0x1234f6,(1ULL<<32)+2,(1ULL<<36)-1};
    for (unsigned i=0;i<LEN(samples);++i) {
        uint8_t meta[34]={0x10,0,0x10,0};
        uint64_t packed=(44100ULL<<44)|(1ULL<<41)|(15ULL<<36)|samples[i];
        for (int j=0;j<8;++j) meta[17-j]=(uint8_t)(packed>>(j*8));
        put(v,0x01055000,meta,sizeof(meta)); SET(1,0x01055000); call(v,0x0100399e,context);
        CHECK(same(v,INFO+24,&samples[i],8) && call(v,FLAC_GATE,0)==(samples[i]!=0));
    }
    const unsigned block[]={4608,4609,8192,16384};
    for (unsigned i=0;i<LEN(block);++i) {
        w(v,INFO+12,block[i]); CHECK(call(v,FLAC_GATE,0)==(block[i]<=4608));
    }
    w(v,INFO+12,4096); put(v,INFO+40,&(uint64_t){1ULL<<36},8);
    CHECK(!call(v,FLAC_GATE,0));
    put(v,INFO+40,&(uint64_t){0},8); w(v,BBS+16,48000);
    CHECK(!call(v,FLAC_GATE,0));
    return 1;
}

enum { MPEG_PCM=0x0103e1a0, CURSOR=0x010429f8, STREAM=0x01042a40, INDEX=0x01043bb4,
       INPUT=0x01046050, FRAME_GUARD=0x01003238, STATE=GLB+0x38,
       MP3_TRAILER_BYTES=0x01004ae0 };
static unsigned reply(VM *v, unsigned i) {
    w(v,INDEX,i); w(v,CURSOR,(i?i:1)*1152);
    w(v,BBS+28,MPEG_PCM); w(v,BBS+32,1152); w(v,BBS+36,0);
    SET(0,BBS); SET(4,1); SET(5,0);
    step(v,i?0x03082776:0x03082736);
    if (r(v,BBS+36)!=1) v->fault=1;
    return r(v,BBS+32);
}

static int mp3(VM *v) {
    CHECK(start(v,33) && load(v,45) && !uc_mem_map(v->cpu,0x01000000,0x50000,UC_PROT_ALL) && load(v,73));
    /* A synthetic MPEG-1 Info tag. The delay and padding leave 176400 samples. */
    put(v,INPUT,"\xff\xfb\x90\0",4);
    put(v,INPUT+36,"Info\0\0\0\x0f\0\0\0\x9b\0\0\xfe\xb0",16);
    put(v,INPUT+156,"LAME3.100",9); put(v,INPUT+177,"\x24\x06\x30",3);
    put(v,INPUT+184,"\0\0\xfe\xb0\0\0\x6a\x79",8);
    put(v,PL+28,"MP3",3); put(v,BBS+12,(uint32_t[]){16,44100,2},12);
    w(v,BBS+52,65245); w(v,0x01024314,45); w(v,STREAM,INPUT); w(v,STREAM+4,INPUT+2048);
    w(v,STREAM+20,INPUT); w(v,STREAM+24,INPUT+417);
    CHECK(reply(v,0)==1152 && r(v,STATE)==155 && r(v,STATE+4)==1 && !r(v,CURSOR));
    unsigned first=reply(v,1);
    CHECK(first==47 && r(v,BBS+28)==MPEG_PCM+1105*4);
    w(v,STATE+16,153); CHECK(reply(v,154)==1152);
    unsigned data=STREAM-0x3c;
    w(v,data,INPUT); uint8_t pad[10]; memset(pad,0xaa,sizeof(pad));
    put(v,INPUT+1044,pad,10); SET(0,42); SET(4,data); SET(5,1003); step(v,0x01002e08);
    memset(pad+1,0,8);
    CHECK(r(v,data+4)==1053 && !r(v,FRAME_GUARD) && same(v,INPUT+1044,pad,10));
    CHECK(first+153*1152+reply(v,155)==176400);
    /* APEv2 artwork plus ID3v1. Accept only the exact total from the
     * decoder's footer scan, even if the timing tag itself has a valid CRC. */
    w(v,BBS+52,65245+300259); w(v,MP3_TRAILER_BYTES,300258);
    CHECK(reply(v,0)==1152 && !r(v,STATE) && !r(v,FRAME_GUARD));
    w(v,MP3_TRAILER_BYTES,300259);
    CHECK(reply(v,0)==1152 && r(v,STATE)==155 && reply(v,1)==47);
    w(v,MP3_TRAILER_BYTES,0); w(v,BBS+52,65245);
    w(v,FRAME_GUARD,1); w(v,INPUT+36,0);
    CHECK(reply(v,0)==1152 && !r(v,STATE) && !r(v,FRAME_GUARD) &&
          reply(v,1)==1152 && r(v,BBS+28)==MPEG_PCM);
    return 1;
}

static void block(VM *v, const void *samples) {
    if (samples) put(v,SOURCE,samples,4608);
    put(v,BBS+28,(uint32_t[]){SOURCE,1152,1,0,!samples},20);
}
static unsigned refill(VM *v) {
    SET(1,SOURCE-8); SET(2,SOURCE-4);
    return call(v,SHIM,10);
}
static int output(VM *v, const void *expected) {
    return r(v,SOURCE-4)==1152 && same(v,r(v,SOURCE-8),expected,4608);
}

static int startup(VM *v) {
    CHECK(start(v,33) && load(v,45));
    HOOKS(0x0306a9c8,0x03071bac,0x03071b80,0x030862b0,0x030862b8);
    w(v,CODEC,0); put(v,PL+28,"MP3",3);
    put(v,BBS+12,(uint32_t[]){16,44100,2},12); w(v,0x0300c018,0);
    /* The right channel's last bit is the only nonzero sample in the block.
     * Leading silence can be skipped, but a soft attack must be retained. */
    uint8_t silent[4608]={0}, attack[4608]={0}; attack[4606]=1;
    call(v,RESET,0); block(v,attack);
    SET(0,SOURCE-8); SET(1,SOURCE-4); step(v,0x03082146);
    for (unsigned i=0;i<4;++i) {
        if (i) CHECK(refill(v)==1);
        CHECK(output(v,silent) && !v->reads);
    }
    CHECK(refill(v)==1 && v->reads==1 && output(v,attack));
    if (!v->p->trim) return 1;
    block(v,silent); CHECK(refill(v)==1 && output(v,silent));
    w(v,GLB+0x2c,1);
    CHECK(refill(v)==2 && v->reads==2);
    block(v,attack); CHECK(refill(v)==1 && output(v,attack));
    call(v,RESET,0); w(v,GLB+12,2);
    const uint8_t *packets[]={attack,silent,attack,silent,silent};
    for (unsigned i=0;i<LEN(packets);++i) {
        block(v,packets[i]); call(v,PREFETCH,0);
    }
    w(v,BBS+0x24,1); w(v,BBS+0x2c,1); call(v,PREFETCH,0);
    for (unsigned i=0;i<3;++i) CHECK(refill(v)==1 && output(v,packets[i]));
    block(v,attack);
    CHECK(refill(v)==1 && output(v,attack) && !r(v,GLB+8));
    for (unsigned codec=3;codec<=6;codec+=3) {
        w(v,CODEC,codec); put(v,PL+28,codec==3?"WAV":"FLA",3);
        for (unsigned active=0;active<3;++active) {
            call(v,RESET,0); block(v,silent); SET(0,SOURCE-8); SET(1,SOURCE-4); step(v,0x03082146);
            for (unsigned i=1;i<=2;i++) {
                const uint8_t *pcm=active==i?attack:silent;
                block(v,pcm);
                CHECK(refill(v)==1 && output(v,pcm));
            }
            block(v,silent);
            CHECK(refill(v)==(active?1:2));
        }
    }
    return 1;
}

static int joins(VM *v) {
    /* Compare every word across a staged MP3 handoff. Exercise both orders
     * of the end-of-stream indication relative to the final refill. */
    const uint32_t loud=10000u|((uint32_t)(uint16_t)-9000<<16);
    const uint32_t quiet=8u|((uint32_t)(uint16_t)-4<<16);
    const uint32_t mid=900u|((uint32_t)(uint16_t)-900<<16);
    uint32_t blocks[3456];
    for (unsigned test=0;test<5;test++) {
        CHECK(start(v,33) && load(v,45));
        HOOKS(0x0306a9c8,0x03071bac,0x03071b80,0x030862b0);
        unsigned marker=test!=1;
        for (unsigned i=0;i<3456;i++) {
            uint32_t sample=(i<557 || i>=3361)?loud:quiet;
            if (test==2) sample=quiet;
            if (test==3) sample=loud;
            if (test==4) sample=i<1000?loud:i<1200?mid:i<2904?quiet:i<3154?mid:loud;
            blocks[i]=sample;
        }
        v->next=blocks+2304;
        byte(v,TOGGLE,0); call(v,RESET,0); w(v,GLB+0x28,MP3_EXTRA); w(v,GLB+12,1);
        w(v,BBS+12,16); w(v,0x0300c018,0);
        for (unsigned i=0;i<2+marker;++i) {
            block(v,i==2?NULL:blocks+i*1152); call(v,PREFETCH,0);
        }
        CHECK(r(v,GLB+8)==9232+8*marker && r(v,GLB+16)==marker);
        w(v,GLB+12,HEAD_BLOCKS+2); w(v,GLB+16,0); block(v,blocks+2304); call(v,PREFETCH,0);
        CHECK(r(v,GLB+8)==3*4616+8*marker && r(v,GLB+12)==HEAD_BLOCKS+1 && !r(v,BBS+36) && r(v,BBS+40)==1);
        for (unsigned i=0;i<3;++i) {
            CHECK(refill(v)==1 && r(v,SOURCE-8)==(i==1?BUF_B:BUF_A) && output(v,blocks+i*1152));
        }
        CHECK(!r(v,GLB+8) && r(v,GLB+0x14)==marker);
    }
    CHECK(start(v,33) && load(v,45));
    for (unsigned i=0;i<2;++i) {
        unsigned tail=i?445:1105, head=i?95:47, size=(tail+head)*4+16;
        call(v,RESET,0); w(v,GLB+0x28,MP3_EXTRA);
        for (unsigned j=0;j<tail+head;++j) blocks[j]=j<tail?loud:quiet;
        w(v,RING,tail); w(v,RING+4,4*tail); put(v,RING+8,blocks,tail*4);
        w(v,RING+8+tail*4,head); w(v,RING+12+tail*4,4*head);
        put(v,RING+16+tail*4,blocks+tail,head*4);
        w(v,GLB+4,size); w(v,GLB+8,size); byte(v,TOGGLE,1); put(v,GUARD,"guard",5);
        SET(1,SOURCE); SET(2,SOURCE+4);
        CHECK(call(v,SHIM,10)==1 && r(v,SOURCE+4)==tail+head && !r(v,GLB+8) &&
              r(v,SOURCE)==BUF_B && same(v,BUF_B,blocks,(tail+head)*4));
        SET(1,SOURCE+4); call(v,0x03064310,BUF_B);
        CHECK(same(v,GUARD,"guard",5));
    }
    return 1;
}

static int audio(VM *v, const uint8_t *stock) {
    if (!v->p->gapless && !v->p->trim) {
        const unsigned codecs[]={45,73,76,78};
        for (unsigned i=0;i<LEN(codecs);i++) {
            unsigned row=0x208+32*codecs[i];
            CHECK(!memcmp(v->image+row,stock+row,32));
            unsigned pos=512+sd_u32(stock+row)-sd_u32(stock+0x200), size=sd_u32(stock+row+8);
            CHECK(pos<=SD_CODE_END && size<=SD_CODE_END-pos);
            CHECK(!memcmp(v->image+pos,stock+pos,size));
        }
        fputs("PASS: gapless omitted, original decoder modules retained\n",v->log);
        return 1;
    }
    if (v->p->gapless) CHECK(gapless_menu(v) && cue_join(v));
    CHECK(flac(v) && mp3(v));
    CHECK(start(v,33) && load(v,45));
    unsigned insn=r(v,0x03082086)&65535;
    CHECK((insn>>8)==0x49 && r(v,0x03082088+4*(insn&255))==(PEND|1));
    CHECK(r(v,0x030350a0)==(SHIM|1) && r(v,0x030350ac)==(SHIM|1) && r(v,0x030350b8)==(SHIM+5));
    w(v,MS+12,TRACK); w(v,TRACK,4000); w(v,TRACK+4,3100); w(v,TRACK+0x1c,2);
    w(v,PL,2); w(v,GLD,GL_MAGIC); w(v,TRACK+16,2); w(v,TRACK+0x9c,16);
    HOOKS(LOOP,CHECK_MSG);
    CHECK(!uc_mem_map(v->cpu,0x01052000,4096,UC_PROT_ALL));
    flac_fixture(v);
    static const struct { unsigned codec, disabled, eligible; const char *ext; } cases[]={
        {0,1,1,"MP3"},{3,1,1,"WAV"},{6,1,1,"FLA"},{1,0,0,"WMA"},
        {0,0,0,"MP2"},{0,0,1,"MP3"},{3,0,1,"WAV"},{6,0,1,"FLA"}
    };
    for (unsigned i=0;i<LEN(cases);++i) {
        byte(v,PREF,cases[i].disabled); w(v,GLD+4,0); w(v,GLB+12,0);
        put(v,PL+28,cases[i].ext,3); w(v,CODEC,cases[i].codec);
        set(v,UC_ARM_REG_SP,STACK);
        unsigned prefetch=cases[i].eligible && (v->p->trim || (v->p->gapless && !cases[i].disabled));
        CHECK(run(v,0x03083770,STACK,2000) && reg(v,UC_ARM_REG_PC)==(prefetch?CHECK_MSG:LOOP));
    }
    /* Refill across every segment boundary, including the two MP3 extensions. */
    HOOKS(0x0306a9c8,0x03071bac,0x03071b80);
    const unsigned edge[]={SEG,RING_SIZE,RING_SIZE,RING_SIZE+MP3_SEG,RING_SIZE+MP3_EXTRA};
    uint8_t pcm[4608];
    for (unsigned i=0;i<sizeof(pcm);++i) pcm[i]=(uint8_t)(i%253);
    for (unsigned i=0;i<LEN(edge);++i) {
        unsigned frames=i>=2?1152:465, bits=i==1?24:16, size=((frames*bits+15)/16)*4;
        put(v,SOURCE,pcm,size);
        put(v,GLB,(unsigned[]){edge[i]-18,edge[i]-18,0,1,0,0,0,0},32);
        w(v,GLB+0x28,i>=2?MP3_EXTRA:0); w(v,CODEC,i>=2?0:i==1?6:3); w(v,BBS+12,bits);
        put(v,BBS+28,(unsigned[]){SOURCE,frames,1,0,0},20);
        w(v,0x0300c018,0); call(v,PEND,0);
        CHECK(r(v,GLB+8)==size+8);
        SET(1,SOURCE-8); SET(2,SOURCE-4);
        CHECK(call(v,i==1?SHIM+4:SHIM,10)==1 && r(v,SOURCE-4)==frames &&
              same(v,r(v,SOURCE-8),pcm,size) && !r(v,GLB+8));
    }
    call(v,RESET,0); CHECK(!r(v,GLB+0x28));
    CHECK(joins(v) && startup(v));
    fprintf(v->log,"PASS: gapless=%s, trim silence=%s, %sFLAC sample count, MP3 timing and joined DMA transfers, "
            "MP3/WAV/FLAC dispatch, PCM buffers and partial blocks\n",
            v->p->gapless?"True":"False",v->p->trim?"True":"False",v->p->gapless?"same-file CUE, ":"");
    return 1;
}

const char *sd_playback_check(const uint8_t *stock, uint8_t *image, const SDProject *p, FILE *log) {
    VM machine={.image=image,.p=p,.log=log};
    VM *v=&machine;
    const char *error=NULL;
    if (!power_saving(v,stock)) error="Power-saving verification failed.";
    else if (!repeat(v) || !navigation(v) || !shuffle(v)) error="Playback navigation verification failed.";
    else if (!file_notice(v) || !library(v)) error="Media library verification failed.";
    else {
        fputs("PASS: play mode, track navigation, power options, file notices and refresh settings\n",log);
        if (!p->stock_library) fputs("PASS: refresh overlay and full title sort, artist and album tables\n",log);
        if (p->shuffle) fputs("PASS: Shuffle dispatch, first song, icon and manual override\n",log);
        if (p->custom) fputs("PASS: Repeat mode and scrolling playback title\n",log);
        if (!audio(v,stock)) error="Audio transition verification failed.";
    }
    if (v->cpu) uc_close(v->cpu);
    return error;
}
