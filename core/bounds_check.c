/* Independently audit the final V3 image. Do not trust a linker write log or
 * accept the union of all optional patches. Select only enabled objects and
 * their relocations, then compare every byte (including padding) with stock.
 * The other native verifiers check the values and behavior of relocations. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <capstone/capstone.h>
#include <stdlib.h>
#include "bounds_check.h"
#include "features.inc"
#include "controls.inc"
#include "animations.inc"

#define COUNT(a) (sizeof(a)/sizeof((a)[0]))
#define CHECK(test, why) do { if (!(test)) return (why); } while (0)
typedef struct {
    const uint8_t *stock, *image;
    uint8_t *expected;
    const char *error;
} Audit;

/* Resolve locations using the authenticated stock module map, never a table
 * from the candidate. Original and replacement overlays share RAM addresses. */
static size_t offset(const uint8_t *stock, unsigned module, uint32_t pc, size_t n) {
    const uint8_t *r = stock + 0x208 + module*32;
    for (int k=0; k<2; ++k, r+=12) {
        uint32_t start=sd_u32(r+4), size=sd_u32(r+8);
        if (pc<start || size<n || pc-start>size-n) continue;
        uint64_t off=512ULL+sd_u32(r)-sd_u32(stock+0x200)+pc-start;
        if (off<=SD_CODE_END-n) return (size_t)off;
    }
    return 0;
}
static void expect(Audit *a, const SDPatch *obj) {
    for (;obj->length;++obj) {
        if (obj->offset < 512 || obj->offset >= SD_CODE_END ||
            obj->length > SD_CODE_END-obj->offset) {
            a->error="Invalid V3 verifier object.";
            break;
        }
        memcpy(a->expected+obj->offset,obj->bytes,obj->length);
    }
}
static void field(Audit *a, size_t off, size_t n) {
    if (off<512 || off>=SD_CODE_END || n>SD_CODE_END-off)
        a->error="Invalid V3 relocation.";
    else memcpy(a->expected+off,a->image+off,n);
}
static void slot(Audit *a,unsigned module,unsigned pc,unsigned n) {
    field(a,offset(a->stock,module,pc,n),n);
}
static void imm16(Audit *a, unsigned module, unsigned pc) {
    /* A MOVW relocation may change only the operand, never Rd or the opcode. */
    size_t off=offset(a->stock,module,pc,4);
    if (!off || ((sd_u32(a->image+off)^sd_u32(a->expected+off))&0x8f00fbf0u))
        a->error="Unexpected instruction at a V3 MOVW relocation.";
    else field(a,off,4);
}

static size_t language_start(const uint8_t *base, unsigned lang) {
    unsigned table=sd_u32(base+0xf8);
    return table+sd_u32(base+table+2+lang*4);
}
static void menu_links(Audit *a,const SDProject *p,unsigned menu) {
    static const unsigned kids[2][9]={
        {0xf1,0xfa,0x103,0x109,0x10a,0x10b,0x10e},
        {0x124,0x136,0x75,0x146,0x15c,0x15d,0x15e,0x15f,0x160}
    };
    unsigned id[11], n=0, slots=menu==3?7:9, parent=menu==3?0xf0:0x123;
    for (unsigned i=0;i<slots;++i) {
        if (p->rows[menu][i]) id[n++]=kids[menu-3][i];
        if (menu==4 && i==0 && p->saver) id[n++]=0x113;
        if (menu==4 && i==1 && !p->custom) id[n++]=0x143;
    }
    if (menu==3 && n==6 && !p->gapless) return;
    for (unsigned lang=0;lang<21;++lang) {
        size_t base=language_start(a->stock,lang), root=base+258*parent;
        unsigned cap=sd_u16(a->expected+root+14);
        if (cap<slots) cap=slots;
        if (cap<n) cap=n;
        if (cap>21) { a->error="Invalid V3 settings capacity."; return; }
        field(a,root+6,2);
        field(a,root+14,2+2*cap);
        for (unsigned i=0;i<n;++i) {
            field(a,base+258*id[i]+4,2);
            field(a,base+258*id[i]+8,4);
        }
    }
}
static unsigned carousel(Audit *a,const SDProject *p) {
    unsigned count=0;
    int reordered=0;
    for (unsigned i=0;i<6;++i) {
        unsigned id=p->order[i];
        if (id>=6) { a->error="Invalid menu ID."; return 0; }
        if (p->enabled[id]) {
            if (id!=count) reordered=1;
            count++;
        }
    }
    if (p->custom) slot(a,0,0x03004100,4);
    if (!p->memory) slot(a,21,0x0307a76c,4);
    if (reordered || count!=5) {
        slot(a,21,0x0300e6c0,count>5?48:40);
        slot(a,21,0x0307ae84,count);
        if (p->shuffle) {
            slot(a,21,0x0307a854,24);
            slot(a,21,0x0307b828,4);
        } else slot(a,0,0x03004164,20);
        static const uint32_t limits[]={0x0307b100,0x0307b2c0,0x0307b680,
                                       0x0307b6c2,0x0307b786,0x0307b7a0};
        for (unsigned i=0;i<COUNT(limits);++i) slot(a,21,limits[i],2);
        slot(a,21,p->enabled[2]?0x0307b032:0x0307b028,2);
    }
    return count;
}

/* Distinguish shared display handling from a plain tap assignment. Do not
 * grant write access to unused hold/double-press handlers or wake policies. */
static int input_objects(Audit *a,const SDProject *p) {
    static const uint8_t reserved[]={11,2,8,5};
    unsigned early=p->shutdown && p->hold[1]==2;
    int shared=p->softlock || early, alternate=0, remap=0;
    for (unsigned e=0;e<4;++e) {
        if (p->doubles[e]) shared=1;
        if (p->press[e]!=15 && p->press[e]!=255) remap=1;
        for (unsigned i=0;i<11;++i)
            if (i!=reserved[p->shutdown] && p->bindings[e][i]==15) alternate=1;
    }
    expect(a,ctl_init);
    expect(a,ctl_base);
    if (p->memory) expect(a,ctl_memory);
    if (p->shuffle) expect(a,ctl_shuffle);
    slot(a,0,CTL_BINDINGS,64);
    int screen=alternate || shared || p->shutdown;
    if (screen) expect(a,(p->saver?ctl_screen_1:ctl_screen_0)[p->softlock]);
    if (shared) {
        unsigned policy=0;
        if (p->softlock==1) policy=1+p->volume+2*p->play_pause+4*p->tracks;
        if (p->softlock==2) policy=9;
        expect(a,p->shutdown?ctl_double_hold:ctl_double);
        expect(a,(p->saver?ctl_dark_1:ctl_dark_0)[policy]);
        if (p->softlock==2) expect(a,ctl_wake);
        if (p->softlock==1 && p->volume) expect(a,p->saver?ctl_popup_1:ctl_popup_0);
        slot(a,0,CTL_POWER,16);
    } else if (remap || p->shutdown) {
        expect(a,p->shutdown?ctl_hold:alternate?ctl_tap_alias:ctl_tap);
        slot(a,0,CTL_POWER,p->shutdown?8:4);
    } else if (alternate) expect(a,ctl_alias);
    expect(a,p->shutdown?ctl_scanners[(p->shutdown-1)*4+2*p->safeguard+early]:ctl_knob);
    return screen;
}
static int selected_features(Audit *a,const SDProject *p) {
    expect(a,labels);
    if (p->uac) expect(a,charging);
    if (p->gapless || p->trim) expect(a,p->trim?(p->gapless?audio_3:audio_2):audio_1);
    menu_links(a,p,3);
    if (p->saver) expect(a,saver_menu[p->brightness]);
    menu_links(a,p,4);
    unsigned menus=carousel(a,p);
    int context=p->custom || (!p->stock_library && memcmp(p->rows[1],p->rows[2],10));
    if (!p->stock_library) {
        expect(a,scanner);
        expect(a,library_views);
        if (context && !p->custom) expect(a,library_context);
        imm16(a,22,0x0307a858);
        slot(a,22,0x0307a85c,1);
        imm16(a,22,0x0307a860);
        expect(a,resume);
    }
    if (p->refresh) expect(a,p->internal?refresh_flash:refresh_tf);
    if (p->clocks) expect(a,decoderClocks);
    if (p->idle) expect(a,idleSleep);
    if (p->wheel) expect(a,wheelPolling);
    if (!p->rows[0][0]) expect(a,browser_tf);
    if (!p->rows[0][1]) expect(a,browser_flash);
    int screen=p->custom && input_objects(a,p);
    if (!p->stock_library || p->refresh) expect(a,context?notice_1:notice_0);
    if (p->shuffle) {
        expect(a,shuffle);
        if (menus==6) expect(a,six_slots);
        slot(a,21,0x0307a8a2,1);
        slot(a,21,0x0307a86c,40);
    }
    if (p->wide) expect(a,wide_menus);
    if (p->short_label) field(a,language_start(a->stock,2)+303*258+58,200);
    return screen;
}

/* An embedded timeline repacks the directory. Grant space only for a dense
 * row stream, with references to identical earlier rows allowed. In particular
 * neither a bogus offset nor a spurious row can extend the allowed region. */
static const char *art_fields(Audit *a,const uint8_t *art,size_t len,unsigned count) {
    static const unsigned mirrors[][2]={{6,148},{7,127},{3,0},{4,131},{5,130}};
    unsigned area=sd_u32(a->stock+0x14c), edits=sd_u32(art+4);
    const uint8_t *rows=a->stock+area+32;
    uint8_t changed[245]={0};
    changed[1]=sd_u32(art+12)<=1;
    art+=28; len-=28;
    CHECK(edits<=245 && area==9890228,"Unexpected V3 asset inventory.");
    for (unsigned j=0;j<edits;++j) {
        CHECK(len>=8,"Missing bitmap edit.");
        unsigned id=sd_u32(art), n=sd_u32(art+4);
        CHECK(id<245 && n<=len-8,"Invalid bitmap edit.");
        changed[id]=1;
        if (id>=240) {
            unsigned i=id-240;
            uint32_t pc=sd_u32(a->stock+offset(a->stock,0,0x03004164+i*4,4));
            slot(a,0,pc,40);
            changed[mirrors[i][0]]=1;
            if (mirrors[i][1]) changed[mirrors[i][1]]=1;
        }
        art+=8+n; len-=8+n;
    }
    for (unsigned i=0;i<240;++i)
        if (changed[i]) field(a,area+sd_u32(rows+i*16+12),sd_u32(rows+i*16+8));
    if (count==240) return NULL;
    unsigned start=32+count*16, end=sd_u32(rows+12);
    unsigned limit=sd_u32(rows+239*16+12)+sd_u32(rows+239*16+8);
    CHECK(limit<=963226 && start<=limit && sd_u32(a->image+area+16)==count,
          "Invalid animation directory extent.");
    if (end<start) end=start;
    if (end>start) memset(a->expected+area+start,0,end-start);
    field(a,area+16,4);
    field(a,area+32,count*16);
    /* At most 240 originals and 963226/512 distinct packed frames fit. */
    uint32_t entries[240+963226/512], used=0;
    const uint8_t *data=a->image+area+32;
    for (unsigned i=0;i<count;++i) {
        const uint8_t *r=data+16*i;
        uint32_t size=sd_u32(r+8), pos=sd_u32(r+12);
        CHECK(size==(i<240?sd_u32(rows+16*i+8):512u),"Invalid bitmap length.");
        if (pos==end) {
            CHECK(end<=limit && size<=limit-end && used<COUNT(entries),"Bitmap exceeds artwork area.");
            entries[used++]=i;
            end+=size;
            field(a,area+pos,size);
        } else {
            unsigned lo=0, hi=used;
            while (lo<hi) {
                unsigned mid=(lo+hi)/2;
                if (sd_u32(data+16*entries[mid]+12)<pos) lo=mid+1;
                else hi=mid;
            }
            CHECK(lo<used && !memcmp(r+8,data+16*entries[lo]+8,8),"Invalid bitmap alias.");
        }
    }
    return NULL;
}
static const char *animation_objects(Audit *a,const SDProject *p,const uint8_t *art,
                                     size_t len,int stream,int screen) {
    uint32_t boot=stream?0:sd_u32(art+8), shutdown=sd_u32(art+12);
    uint32_t saver=sd_u32(art+16), flags=sd_u32(art+24);
    if (shutdown==UINT32_MAX || shutdown<2) shutdown=0;
    CHECK((uint64_t)boot+shutdown+saver<=UINT16_MAX-240,"Invalid animation frame count.");
    if (boot || shutdown || saver) expect(a,anim_renderer);
    if (shutdown) {
        expect(a,anim_shutdown);
        for (unsigned i=0;i<3;++i) imm16(a,0,0x0306508a+4*i);
    }
    int replace=flags&ART_REPLACE, skip=flags&ART_SKIP, boost=skip && (flags&ART_BOOST);
    if (stream || replace || p->boot_timed) expect(a,anim_suppress_logo);
    if (stream || (replace && !boot)) {
        expect(a,anim_empty_intro);
        if (stream) expect(a,anim_external);
    } else if (boot || skip || shutdown || saver || p->boot_timed) {
        expect(a,boost?anim_boost:skip?anim_skip:anim_plain);
        slot(a,0,0x03050628,1);
        imm16(a,0,skip?0x0305062a:0x03050638);
        imm16(a,0,boost?0x0305064a:skip?0x03050648:0x03050642);
        if (skip) slot(a,0,0x03050320,1);
        if (boost) slot(a,0,0x03050332,1);
    }
    if (saver) {
        expect(a,saver==1?anim_saver_still:(p->gapless||p->trim)?anim_saver_buffered:anim_saver_loop);
        if (!screen) expect(a,anim_saver_no_action);
        slot(a,0,0x03073116,1);
        imm16(a,0,0x03073140);
        imm16(a,0,0x0307315c);
        imm16(a,0,0x03073164);
        if (saver>1) imm16(a,0,0x0307319c);
    }
    return art_fields(a,art,len,240+boot+shutdown+saver);
}

/* Verified external edges into the ten retired V3 handlers. PC alone does not
 * identify a branch because many overlays execute at the same address. */
typedef struct { uint32_t module, pc, target; } Edge;
#define INPUT(mod,at) {mod,at,0x03063c68}
static const Edge callers[]={
    INPUT(0,0x03053272),INPUT(0,0x03058a92),INPUT(0,0x03058ede),INPUT(0,0x03060ef6),
    INPUT(6,0x0307a924),INPUT(6,0x0307b0f8),INPUT(9,0x0307d578),INPUT(9,0x0307dac4),
    INPUT(13,0x0307ab3c),INPUT(17,0x0307aa0c),INPUT(21,0x0307aff2),INPUT(22,0x0307b3b6),
    INPUT(23,0x0307cc7e),INPUT(25,0x0307d5f6),INPUT(26,0x0307d60c),INPUT(27,0x0307cfae),
    INPUT(28,0x0307a9f6),INPUT(28,0x0307b1c6),INPUT(28,0x0307c0f6),INPUT(28,0x0307c18a),
    INPUT(29,0x0307ad38),INPUT(30,0x0307af24),INPUT(30,0x0307c06c),INPUT(31,0x0307da66),
    INPUT(32,0x0307b660),INPUT(32,0x0307caf8),INPUT(32,0x0307d938),INPUT(32,0x0307da8e),
    INPUT(32,0x0307ddd2),INPUT(32,0x0307e058),INPUT(89,0x0307a792),INPUT(90,0x0307aed6),
    {0,0x03063982,0x03063ab0},{0,0x03063a04,0x03063ab0},{0,0x03063c5c,0x03063aa4},
    {21,0x0307ae76,0x03063b7c},{21,0x0307a76c,0x03063b74} /* last only with tab memory */
};
#undef INPUT
static int retired(uint32_t address) {
    static const uint32_t bins[][2]={
        {0x030638dc,116},{0x03063986,86},{0x03063aa4,30},{0x03063b04,82},
        {0x03063b74,30},{0x03063b94,22},{0x03063bae,22},{0x03063c1c,64},{0x03063c68,180}
    };
    if (address-0x030500f6u<66) return 1;
    if (address<0x030638dc || address>=0x03063d1c) return 0;
    for (unsigned i=0;i<COUNT(bins);++i)
        if (address-bins[i][0]<bins[i][1]) return 1;
    return 0;
}
#define CAPSTONE_FUNCTIONS(F) F(version) F(open) F(close) F(option) F(malloc) F(free) F(disasm_iter)
typedef struct {
    HMODULE dll;
#define FUNC(name) __typeof__(&cs_##name) name;
    CAPSTONE_FUNCTIONS(FUNC)
#undef FUNC
    csh handle;
    cs_insn *ins;
} Thumb;
static const char *open_decoder(Thumb *d) {
    wchar_t path[32768];
    DWORD n=GetModuleFileNameW(NULL,path,(DWORD)COUNT(path));
    CHECK(n && n<COUNT(path),"Cannot locate the Thumb verifier.");
    wchar_t *leaf=wcsrchr(path,L'\\');
    CHECK(leaf && (size_t)(leaf+1-path)+COUNT(L"capstone.dll")<=COUNT(path),
          "Invalid Thumb verifier path.");
    memcpy(leaf+1,L"capstone.dll",sizeof(L"capstone.dll"));
    d->dll=LoadLibraryExW(path,NULL,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
    CHECK(d->dll,"Cannot load the packaged Thumb verifier (capstone.dll).");
#define LOAD(name) do { \
    FARPROC fn=GetProcAddress(d->dll,"cs_" #name); \
    CHECK(fn,"Missing Capstone function."); \
    memcpy(&d->name,&fn,sizeof(fn)); \
} while (0);
    CAPSTONE_FUNCTIONS(LOAD)
#undef LOAD
    CHECK(d->version(NULL,NULL)==CS_MAKE_VERSION(CS_API_MAJOR,CS_API_MINOR),
          "Incorrect Capstone verifier version.");
    CHECK(d->open(CS_ARCH_ARM,CS_MODE_THUMB,&d->handle)==CS_ERR_OK &&
          d->option(d->handle,CS_OPT_DETAIL,CS_OPT_ON)==CS_ERR_OK &&
          d->option(d->handle,CS_OPT_SKIPDATA,CS_OPT_ON)==CS_ERR_OK,"Cannot initialize Thumb decoder.");
    d->ins=d->malloc(d->handle);
    CHECK(d->ins,"Cannot allocate Thumb decoder.");
    return NULL;
}
static const char *inspect_thumb(Thumb *d,const Audit *a,int memory,FILE *log) {
    const unsigned total=COUNT(callers)-!memory;
    unsigned seen[COUNT(callers)]={0};
    uint32_t base=sd_u32(a->stock+0x200);
    for (unsigned mod=0;mod<91;++mod) {
        const uint8_t *r=a->image+0x208+32*mod;
        if (sd_u32(r+4)-0x03000000u>=0x100000) continue;
        for (unsigned kind=0;kind<2;++kind,r+=12) {
            uint64_t pc=sd_u32(r+4);
            if (pc<0x03000000 || pc>=0x03100000) continue;
            uint64_t pos=512ULL+sd_u32(r)-base;
            size_t n=sd_u32(r+8);
            CHECK(pos<=SD_CODE_END && n<=SD_CODE_END-pos,"Invalid overlay location.");
            for (size_t i=0;i+4<=n;i+=2)
                CHECK(!retired(sd_u32(a->stock+pos+i)&~1u),"V3 pointer aliases the control handlers.");
            if (kind) continue;
            const uint8_t *code=a->image+pos;
            cs_insn *ins=d->ins;
            while (d->disasm_iter(d->handle,&code,&n,&pc,ins)) {
                uint32_t at=(uint32_t)ins->address;
                if (!ins->id || (!mod && retired(at))) continue;
                const cs_detail *det=ins->detail;
                CHECK(det,"Missing Thumb operand details.");
                const cs_arm *arm=&det->arm;
                if (!arm->op_count) continue;
                const cs_arm_op *last=&arm->operands[arm->op_count-1];
                if (last->type==ARM_OP_IMM && retired(last->imm)) {
                    for (unsigned g=0;g<det->groups_count;++g) {
                        if (det->groups[g]!=CS_GRP_CALL && det->groups[g]!=CS_GRP_JUMP) continue;
                        unsigned j=0;
                        while (j<total && (mod!=callers[j].module || at!=callers[j].pc ||
                               (uint32_t)last->imm!=callers[j].target)) ++j;
                        CHECK(j<total,"Unexpected branch into the control handlers.");
                        seen[j]=1;
                    }
                }
                if (arm->op_count>1 && !strncmp(ins->mnemonic,"ldr",3) &&
                    arm->operands[1].type==ARM_OP_MEM && arm->operands[1].mem.base==ARM_REG_PC) {
                    uint32_t target=((at+4)&~3u)+arm->operands[1].mem.disp;
                    CHECK(!retired(target),"A PC-relative load aliases the control handlers.");
                }
            }
            CHECK(n<2,"Incomplete Thumb disassembly.");
        }
    }
    for (unsigned i=0;i<total;++i)
        CHECK(seen[i],"Missing branch to a required control handler.");
    fprintf(log,"PASS: %u Thumb control entries, literal loads and overlay pointers verified.\n",total);
    return NULL;
}
const char *sd_bounds_check(const uint8_t *stock,uint8_t *image,const SDProject *p,
                            const uint8_t *art,size_t art_len,size_t sidecar_len,FILE *log) {
    CHECK(art_len>=28 && !memcmp(art,"ART1",4) && p->brightness>=1 && p->brightness<=5 &&
          p->softlock<=2 && p->shutdown<=3 && p->safeguard<=1 && p->volume<=1 &&
          p->play_pause<=1 && p->tracks<=1,"Invalid bounds check request.");
    Audit a={stock,image,malloc(SD_IMAGE_SIZE),NULL};
    CHECK(a.expected,"Cannot allocate V3 verification buffer.");
    memcpy(a.expected,stock,SD_IMAGE_SIZE);
    int screen=selected_features(&a,p);
    const char *error=animation_objects(&a,p,art,art_len,sidecar_len!=0,screen);
    if (!error) error=a.error;
    /* Date fields and trailer CRC are validated with the header and CRC checks. */
    memcpy(a.expected,image,4);
    memcpy(a.expected+SD_CODE_END,image,4);
    memcpy(a.expected+SD_IMAGE_SIZE-4,image+SD_IMAGE_SIZE-4,4);
    if (!error && memcmp(a.expected,image,SD_IMAGE_SIZE)) {
        size_t i=0;
        while (i<SD_IMAGE_SIZE && a.expected[i]==image[i]) ++i;
        fprintf(log,"FAIL: undeclared firmware change at file offset 0x%zx.\n",i);
        error="Firmware contains changes outside the selected project.";
    }
    free(a.expected);
    if (error) return error;
    fputs("PASS: selected V3 objects, mutation boundaries and module layout verified.\n",log);
    if (!p->custom) return NULL;
    Thumb d={0};
    error=open_decoder(&d);
    if (!error) error=inspect_thumb(&d,&a,p->memory,log);
    if (d.ins) d.free(d.ins,1);
    if (d.handle) d.close(&d.handle);
    if (d.dll) FreeLibrary(d.dll);
    return error;
}
