/* Exercise the ARM handlers that the project actually ships. No hardware I/O. */
#include "check_vm.h"
#include "studio.h"

#define CHECK(expr) do { if(!(expr)||m.failed){fprintf(log,"Failed %s at %d\n",#expr,__LINE__);vm_close(&m);return "A native menu or control test failed: " #expr;} }while(0)
#define INIT(module,mode) do{vm_close(&m);CHECK(vm_init(&m,image,(module),(mode)));}while(0)
#define HOOK(pc,fn) CHECK(!uc_hook_add(m.cpu,&h,UC_HOOK_CODE,(fn),&m,(pc),(pc)))
static void stub(uc_engine *cpu,uint64_t address,uint32_t size,void *ud){
    (void)cpu;(void)address;(void)size;vm_ret(ud,0);
}
static void setreg(VM *m,int r,uint32_t v){if(uc_reg_write(m->cpu,r,&v))m->failed=1;}
static void put16(VM *m,uint32_t addr,uint16_t v){if(uc_mem_write(m->cpu,addr,&v,2))m->failed=1;}
static int has(const uint32_t *a,unsigned n,uint32_t v){
    for(unsigned i=0;i<n;i++)if(a[i]==v)return 1;
    return 0;
}
static unsigned expected_key(const SDProject *p,unsigned env,unsigned key){
    const uint8_t basic[]={1,0,2,4,0,4,3,0,3,3,4}, playing[]={5,6,2,9,0,9,10,14,10,7,8};
    const uint8_t reserve[]={255,2,8,5};
    unsigned code=key==reserve[p->shutdown]?0:p->bindings[env][key];
    if(key==5||key==8){
        unsigned tap=expected_key(p,env,key-2);
        if(env==2&&(code==255||!code)&&(tap==1||tap==2))return tap;
        if(env!=1&&!code&&(tap==3||tap==4))return tap;
    }
    if(code==255)return env==1?playing[key]:basic[key];
    if(code==16||code==17)return env==2?18-code:code-13;
    return code>=18?code-15:code;
}
static const char *gesture_tests(uint8_t *image,const SDProject *p,FILE *log){
    VM m={0};uc_hook h;
    const unsigned raw[]={0x40,0x10,0x20,0x8000,0x4000},modules[]={21,27,32,31};
    const uint32_t keys[]={0,0x40000040,0x20000040,0x40000008,0x40000004};
    const uint32_t events[16]={[5]=0x1b7,[6]=0x113,[7]=0x1b5,[8]=0x1b6,[9]=0x1d6,[10]=0x1d7,[15]=0x17};
    for(unsigned env=0;env<4;env++)for(unsigned slot=0;slot<11;slot++){
        INIT(modules[env],0);
        if(env==3)m.caller=0x03058a92;
        uint32_t track[]={0x12345678,0xabcdef};
        CHECK(!uc_mem_write(m.cpu,0x0300c868,track,sizeof track));
        unsigned x=slot<9?slot%3:0, key=raw[slot<9?slot/3:slot-6];
        unsigned act=expected_key(p,env,slot);int separate=x==1&&!act;
        if(separate)act=expected_key(p,env,slot-1);
        uint32_t input[24]={0},out[24]={0};unsigned count;
        if(slot>=9){input[0]=0x40000000|key;count=1;}
        else if(x==2){
            input[0]=0x10000000|key;input[1]=0x20000000|key;input[2]=0x40000000|key;count=3;
        }else{
            input[0]=0x10000000|key;input[1]=0x40000000|key;count=22;
            if(x){input[2]=input[0];input[3]=input[1];count=24;}
        }
        for(unsigned i=0;i<count;i++){
            vm_write(&m,0x0300c170,vm_read(&m,0x0300c170)+2);
            out[i]=vm_key(&m,input[i]);
        }
        CHECK(act<16);
        if(act==14){
            CHECK(env==1&&m.favorites==(separate?2u:1u)&&!memcmp(m.saved[0],track,8));
            CHECK((vm_read(&m,0x0300c1c8)&65535)==(separate?0u:1u));
            CHECK((vm_read(&m,0x03004ce4)&0x1c0200)==(separate?0x1c0000:0xc0000));
            if(separate)CHECK(!sd_u32(m.saved[1])&&!sd_u32(m.saved[1]+4));
        }else if(act&&act<=4){CHECK(has(out,count,keys[act]));}
        else if(events[act]){CHECK(has(m.events,m.nevents,events[act]));}
        else {
            CHECK(!m.nwindows);
            for(unsigned i=0;i<count;i++)CHECK(!out[i]);
            for(unsigned i=0;i<m.nevents;i++)CHECK(!has(events,16,m.events[i]));
        }
        if(act!=14)CHECK(!m.favorites);
        if(x==2)CHECK(!out[count-1]);
    }
    fputs("PASS: all 44 configured gestures, favorites and hold releases.\n",log);
    INIT(32,0);HOOK(0x0306a3b0,stub);HOOK(0x030713d4,stub);
    for(unsigned k=0;k<3;k++){
        unsigned flip=k&1;
        setreg(&m,UC_ARM_REG_R1,flip);vm_call(&m,0x0307d090,0x126+flip);
        CHECK(vm_read(&m,0x0300bedc)==1-flip);
        const uint32_t physical[]={4,8,12,64};
        for(unsigned phase=1;phase<=4;phase++)for(unsigned i=0;i<4;i++){
            unsigned key=physical[i],logical=flip&&key<12?key^12:key;
            vm_queue(&m,(phase<<28)|key);
            CHECK(vm_call(&m,0x03063322,0)==(key==12?0:(phase<<28)|logical));
        }
    }
    INIT(9,0);
    for(unsigned i=0;i<4;i++){
        vm_write(&m,0x0300c170,vm_read(&m,0x0300c170)+2);
        vm_key(&m,i&1?0x40000040:0x10000040);
    }
    CHECK(((vm_read(&m,0x03004ce4)>>9)&1)==!p->uac);
    vm_close(&m);
    fputs("PASS: screen rotation and DAC double press.\n",log);
    return NULL;
}
static void label_hook(uc_engine *cpu,uint64_t addr,uint32_t n,void *arg){
    (void)addr;(void)n;
    VM *m=arg;
    if(m->nwindows||uc_reg_read(cpu,UC_ARM_REG_R0,&m->windows[0]))m->failed=1;
    m->nwindows=1;vm_ret(m,0);
}
static const char *menus(const uint8_t *stock,uint8_t *image,const SDProject *p,FILE *log) {
    static const uint32_t icons[]={0x03072f63,0x03072f13,0x03072ec3,0x03072eeb,0x03072f3b,0x0307a86c};
    VM m={0};uc_hook h;
    unsigned count=0,initial=0,slots[6]={0};
    for(unsigned i=0;i<6;i++){
        unsigned id=p->order[i];if(!p->enabled[id])continue;
        slots[id]=count;
        if(id==(p->home==255?2u:p->home))initial=count;
        uint8_t *row=sd_addr(image,21,0x0300e6c0+8*count);
        CHECK(sd_u16(row+6)==(id==5?0x85:sd_u16(sd_addr((uint8_t*)stock,21,0x0300e6c0+8*id)+6)));
        CHECK(sd_u32(sd_addr(image,p->shuffle?21:0,(p->shuffle?0x0307a854:0x03004164)+4*count))==icons[id]);
        count++;
    }
    CHECK(count);
    INIT(21,0);
    for(unsigned i=0;i<count;i++){
        put16(&m,0x0300e6f0,(uint16_t)i);
        setreg(&m,UC_ARM_REG_R4,0);setreg(&m,UC_ARM_REG_R5,0x03020000);
        vm_write(&m,0x03020000,0);vm_write(&m,0x03020004,0);
        CHECK(vm_run(&m,0x0307b2b8,0x0307b2b4,100));
        CHECK((vm_read(&m,0x0300e6f0)&65535)==(i+1)%count);
    }
    if(p->custom)for(unsigned i=0;i<=count;i++){
        INIT(21,0);
        if(i<count){vm_write(&m,0x03004100,i);put16(&m,0x0300e6f0,(uint16_t)i);}
        vm_call(&m,0x0307a768,0);vm_call(&m,0x0307afe8,0);
        CHECK(!m.nwindows&&(vm_read(&m,0x0300e6f0)&65535)==(i<count&&p->memory?i:initial));
    }
    for(unsigned cat=1;cat<=2;cat++){
        if(!p->enabled[cat])continue;
        INIT(22,1);vm_write(&m,0x03004100,slots[cat]);
        vm_call(&m,0x0307a768,0x03020000);
        if(p->stock_library){CHECK((vm_read(&m,0x0300e898)&255)==9);continue;}
        const uint8_t types[]={0,1,2,9,3,4,5,10,14,7,6},sequence[]={0,1,255,2,8,3,4,5,6,9,7};
        unsigned n=0;
        for(unsigned k=0;k<11;k++){
            if(sequence[k]==255?p->hide_favorites:!p->rows[cat][sequence[k]])continue;
            CHECK((vm_read(&m,0x0300e724+6*n)&65535)==types[k]);
            CHECK(vm_call(&m,0x0307a826,types[k])==n);
            n++;
        }
        CHECK((vm_read(&m,0x0300e898)&255)==n);
    }
    if(!p->rows[0][0]||!p->rows[0][1]){
        INIT(31,9);HOOK(0x030690f0,label_hook);
        vm_write(&m,0x03004e8c,0x03020000);vm_call(&m,0x0307ba66,0);
        CHECK(m.nwindows==1 && m.windows[0]==(p->rows[0][0]?0x50u:0x52u));
        CHECK((vm_read(&m,0x03004e94)&65535)==1);
        CHECK((vm_read(&m,0x0300e706)&65535)==(p->rows[0][0]?2u:4u));
    }
    vm_close(&m);
    fputs("PASS: menu order, icon tables, home selection, library views and storage roots.\n",log);
    return NULL;
}

#include "labels.inc"
#include "features.inc"

const char *sd_verify_features(const uint8_t *stock,uint8_t *image,const SDProject *p,FILE *log){
    const char *error=menus(stock,image,p,log);
    if(!error&&p->custom)error=gesture_tests(image,p,log);
    if(error)return error;
    uint32_t base=sd_u32(stock+0xf8);
    for(size_t k=0;k<sizeof localized/sizeof localized[0];k++){
        if((localized[k].mode==1&&!p->shuffle)||(localized[k].mode==2&&p->stock_library))continue;
        size_t offset=base+sd_u32(stock+base+2+4*localized[k].lang)+localized[k].sid*258+58;
        if(offset>SD_IMAGE_SIZE-200||memcmp(image+offset,localized[k].text,200)){
            fprintf(log,"Mismatch in locale %u row %u\n",localized[k].lang,localized[k].sid);
            return "Localized player label mismatch.";
        }
    }
    fputs("PASS: localized labels in 21 player languages.\n",log);
    if(p->wide){
        for(const SDPatch *patch=wide_menus;patch->length;patch++)
            if(memcmp(image+patch->offset,patch->bytes,patch->length))return "Wide menu layout mismatch.";
        fputs("PASS: wide scrolling menus.\n",log);
    }
    return NULL;
}
