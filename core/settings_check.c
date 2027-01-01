/* Check the generated settings rows against the editor selections, then run
 * the player's menu, USB picker and disconnect paths in isolated ARM RAM. */
#include "settings_check.h"
#include "check_vm.h"

enum {
    LANGUAGES=21, SLOTS=430, SLOT_SIZE=258, DIRECTORY=86, HEADER=58, NONE=0xffff,
    MUSIC=0xf0, SYSTEM=0x123, UAC=0x75, SAVER=0x113, MODE=0x114, BRIGHTNESS=0x117,
    CONFIG=0x0300c190, HEADER_READ=0x03069218, SETTINGS_ENTER=0x0307b308,
    SETTINGS_READY=0x0307b51a, CURSOR=0x03005172, SESSION=0x0300e730,
    SCAN_REQUEST=CONFIG+0x42, UPDATE_EVENT=0x19b
};

static const unsigned modes[]={0x79,0x7a,0x7b};

static void put8(VM *m, uint32_t addr, uint8_t n) {
    if (uc_mem_write(m->cpu,addr,&n,1)) m->failed=1;
}
static void put16(VM *m, uint32_t addr, uint16_t n) {
    if (uc_mem_write(m->cpu,addr,&n,2)) m->failed=1;
}
static void setreg(VM *m, int r, uint32_t n) {
    if (uc_reg_write(m->cpu,r,&n)) m->failed=1;
}
static uint32_t reg(VM *m, int r) {
    uint32_t n=0;
    if (uc_reg_read(m->cpu,r,&n)) m->failed=1;
    return n;
}

/* Each resource is both a language string and a doubly linked menu node. */
static int check_list(const uint8_t *base, unsigned parent, const unsigned *ids, unsigned n) {
    const uint8_t *root=base+parent*SLOT_SIZE;
    if (sd_u16(root)!=parent || sd_u16(root+6)!=(n?ids[0]:NONE) || sd_u16(root+14)!=n) return 0;
    for (unsigned i=0; i<n; ++i) {
        const uint8_t *row=base+ids[i]*SLOT_SIZE;
        if (sd_u16(root+16+2*i)!=ids[i] || sd_u16(row)!=ids[i] || sd_u16(row+2)!=parent ||
            sd_u16(row+4)!=i || sd_u16(row+8)!=(i?ids[i-1]:NONE) ||
            sd_u16(row+10)!=(i+1<n?ids[i+1]:NONE) || !sd_u16(row+HEADER)) return 0;
    }
    return 1;
}

/* Ask the actual resource loader for the menu that the player will display. */
static int descriptor(uint8_t *image, unsigned parent, unsigned n) {
    VM m;
    if (!vm_init(&m,image,32,10)) return 0;
    const uint32_t address=0x0300e942;
    setreg(&m,UC_ARM_REG_R1,address);
    vm_call(&m,HEADER_READ,parent);
    int ok=(vm_read(&m,address)&65535)==parent && (vm_read(&m,address+14)&65535)==n;
    vm_close(&m);
    return ok && !m.failed;
}

static const char *resources(const uint8_t *stock, uint8_t *image, const SDProject *p) {
    unsigned offset=sd_u32(image+0xf8), size=DIRECTORY+LANGUAGES*SLOTS*SLOT_SIZE;
    if (offset!=sd_u32(stock+0xf8) || offset>SD_IMAGE_SIZE-size ||
        sd_u32(image+0xfc)!=size || sd_u16(image+offset)!=LANGUAGES)
        return "Unexpected V3 language directory.";
    const uint8_t *table=image+offset;
    static const unsigned music_ids[]={0xf1,0xfa,0x103,0x109,0x10a,0x10b};
    static const unsigned system_ids[]={0x146,0x15c,0x15d,0x15e,0x15f,0x160};
    static const unsigned saver_ids[]={MODE,BRIGHTNESS}, switches[]={0x115,0x116};
    static const unsigned levels[]={0x118,0x119,0x11a,0x11b,0x11c};
    unsigned music[7], system[11], a=0, b=0;
    for (unsigned i=0; i<6; ++i) if (p->rows[3][i]) music[a++]=music_ids[i];
    if (p->gapless) music[a++]=0x10e;
    if (p->rows[4][0]) system[b++]=0x124;
    if (p->saver) system[b++]=SAVER;
    if (p->rows[4][1]) system[b++]=0x136;
    if (!p->custom) system[b++]=0x143;
    if (p->uac) system[b++]=UAC;
    for (unsigned i=0; i<6; ++i) if (p->rows[4][3+i]) system[b++]=system_ids[i];
    if (p->rows[3][6]!=p->gapless || p->rows[4][2]!=p->uac ||
        (!a && p->enabled[3]) || (!b && p->enabled[4]))
        return "The settings rows disagree with the selected functions.";
    for (unsigned lang=0; lang<LANGUAGES; ++lang) {
        unsigned start=sd_u32(table+2+lang*4);
        if (start!=DIRECTORY+lang*SLOTS*SLOT_SIZE) return "Invalid V3 language offsets.";
        const uint8_t *base=table+start;
        if (!check_list(base,MUSIC,music,a)) return "Incorrect Music Settings links or labels.";
        if (!check_list(base,SYSTEM,system,b)) return "Incorrect System Settings links or labels.";
        if (p->uac && !check_list(base,UAC,modes,3)) return "Incorrect UAC settings links or labels.";
        if (p->saver && (!check_list(base,SAVER,saver_ids,2) || !check_list(base,MODE,switches,2) ||
                         !check_list(base,BRIGHTNESS,levels,5)))
            return "Incorrect screensaver settings links or labels.";
    }
    if (!descriptor(image,MUSIC,a) || !descriptor(image,SYSTEM,b))
        return "The player read a different number of settings rows.";
    return NULL;
}

/* Stop at the actual USB data, DAC or picker route before hardware I/O. */
static void stop_usb(uc_engine *cpu, uint64_t pc, uint32_t length, void *arg) {
    (void)length;
    VM *m=arg;
    if ((pc==0x0307da22 || pc==0x0307da10 || pc==0x0307d9e6) && uc_emu_stop(cpu)) m->failed=1;
}

static int picker(uint8_t *image, int in_settings, unsigned usb, unsigned twice, unsigned row) {
    VM m;
    uc_hook hook;
    if (!vm_init(&m,image,9,0)) return 0;
    setreg(&m,UC_ARM_REG_SP,0x030ff000);
    setreg(&m,UC_ARM_REG_LR,0x030f0001);
    put8(&m,CONFIG+0x247,usb);
    put8(&m,CONFIG+0x256,row);
    put8(&m,0x0300c167,0);
    vm_write(&m,0x0300c05c,0);
    put8(&m,0x0300c060,0);
    vm_write(&m,0x03004ce4,twice<<9);
    if (uc_hook_add(m.cpu,&hook,UC_HOOK_CODE,stop_usb,&m,0x0307d9e6,0x0307da22) ||
        uc_emu_start(m.cpu,0x0307d999,0,0,600)) m.failed=1;
    unsigned pc=reg(&m,UC_ARM_REG_PC), state=vm_read(&m,0x0300c05d);
    unsigned open=usb && twice && !in_settings;
    int ok=(pc==0x0307da22 || pc==0x0307da10 || pc==0x0307d9e6) &&
           (state&255)==open && (!open || ((state>>8)&255)==row);
    vm_close(&m);
    return ok && !m.failed;
}

static void settings_read(uc_engine *cpu, uint64_t pc, uint32_t length, void *arg) {
    (void)length;
    VM *m=arg;
    uint32_t sid=reg(m,UC_ARM_REG_R0);
    if (pc==HEADER_READ) {
        const uint8_t *base=m->image+sd_u32(m->image+0xf8)+DIRECTORY+2*SLOTS*SLOT_SIZE;
        if (sid>=SLOTS || uc_mem_write(cpu,reg(m,UC_ARM_REG_R1),base+sid*SLOT_SIZE,HEADER))
            m->failed=1;
    }
    vm_ret(m,sid);
}

static int select_row(uint8_t *image, unsigned id, unsigned pref, unsigned row) {
    VM m;
    uc_hook h;
    if (!vm_init(&m,image,32,0)) return 0;
    const uint8_t zero[72]={0};
    if (uc_mem_write(m.cpu,0x0300e8fc,zero,32) || uc_mem_write(m.cpu,0x03005150,zero,72) ||
        uc_hook_add(m.cpu,&h,UC_HOOK_CODE,settings_read,&m,HEADER_READ,HEADER_READ) ||
        uc_hook_add(m.cpu,&h,UC_HOOK_CODE,settings_read,&m,0x0306b9e2,0x0306b9e2)) m.failed=1;
    put8(&m,CONFIG+pref,row);
    vm_write(&m,0x03005164,0x030e0000);
    put16(&m,0x030e0010,id);
    setreg(&m,UC_ARM_REG_SP,0x030ff000);
    setreg(&m,UC_ARM_REG_LR,0x030f0001);
    setreg(&m,UC_ARM_REG_R0,id);
    int ok=vm_run(&m,SETTINGS_ENTER,SETTINGS_READY,600) && (vm_read(&m,CURSOR)&65535)==row;
    if (ok && id==UAC) {
        unsigned next=(row+1)%3;
        put16(&m,CURSOR,next);
        setreg(&m,UC_ARM_REG_R0,modes[next]);
        ok=vm_run(&m,SETTINGS_ENTER,0x0307c27c,600) && (vm_read(&m,CONFIG+pref)&255)==next &&
           vm_read(&m,reg(&m,UC_ARM_REG_SP))==(modes[next]|((0x76+next)<<16));
    }
    vm_close(&m);
    return ok && !m.failed;
}

enum { READ, WRITE, ABSENT, MOUNT_ERROR, NO_DISK, UPGRADE, UNCONFIGURED, FLUSH=8, UNREGISTER };
typedef struct {
    VM vm;
    unsigned scenario, calls[4], n;
} Usb;

static void record(Usb *u, unsigned value) {
    if (u->n<4) u->calls[u->n++]=value;
    else u->vm.failed=1;
}

/* Mock only callbacks to card detection, volume mounting and USB hardware.
 * The firmware must release the old drive before requesting a library scan. */
static void storage(uc_engine *cpu, uint64_t pc, uint32_t length, void *arg) {
    (void)cpu; (void)length;
    Usb *u=arg;
    VM *m=&u->vm;
    unsigned drive=reg(m,UC_ARM_REG_R0);
    if (vm_read(m,SCAN_REQUEST)&65535) m->failed=1;
    switch (pc) {
    case 0x030594ea:
        if (drive || reg(m,UC_ARM_REG_R1)!=11) m->failed=1;
        vm_ret(m,u->scenario==ABSENT);
        return;
    case 0x0305ae1e:
        if ((vm_read(m,CONFIG+14)&255)!=drive) m->failed=1;
        record(u,drive);
        if (u->scenario==NO_DISK || (u->scenario==MOUNT_ERROR && drive==4)) {
            vm_ret(m,UINT32_MAX);
            return;
        }
        break;
    case 0x0306c0be: record(u,FLUSH); break;
    case 0x0306c2da: record(u,UNREGISTER); break;
    }
    vm_ret(m,0);
}

static int disconnect(Usb *u, unsigned drive) {
    static const uint32_t ports[]={0x0307a9dc,0x0307ad90,0x0306c0be,0x0306c2da,
        0x030594ea,0x0305ae1e,0x030705a2,0x0307065c,0x0307a768};
    const uint32_t packet=0x03031000, device=0x03031010, state=0x03031100;
    VM *m=&u->vm;
    unsigned test=u->scenario;
    if (!vm_load(m,12)) return 0;
    for (unsigned i=0; i<sizeof ports/sizeof *ports; ++i) {
        uc_hook h;
        if (uc_hook_add(m->cpu,&h,UC_HOOK_CODE,storage,u,ports[i],ports[i])) return 0;
    }
    vm_write(m,SESSION,1);
    vm_write(m,device+0x2c,state);
    vm_write(m,state+0x7c,state+0x80);
    put16(m,CONFIG+14,(6-drive)*257);
    /* Repeated SET_CONFIGURATION packets should still schedule just one scan. */
    for (unsigned i=test==UNCONFIGURED?2:0; i<3; ++i) {
        unsigned enabled=i<2;
        vm_write(m,packet,0x900|(enabled<<16));
        vm_write(m,packet+4,0);
        setreg(m,UC_ARM_REG_R1,device);
        if (vm_call(m,0x0307cd52,packet) || (vm_read(m,state+0x15)&255)!=enabled) return 0;
    }
    if (test==WRITE) {
        vm_call(m,0x0307c548,0);
        put8(m,0x0303145c,0x2a);
    }
    if (test==UPGRADE) vm_call(m,0x0306b9a0,UPDATE_EVENT);
    if ((vm_read(m,SCAN_REQUEST)&65535) || u->n || m->failed) return 0;
    vm_call(m,vm_read(m,0x0300e6bc+12),0);
    unsigned ordinary=test==UNCONFIGURED || test==UPGRADE;
    unsigned expected[4], n=0;
    if (test==WRITE) expected[n++]=FLUSH;
    expected[n++]=UNREGISTER;
    expected[n++]=ordinary || test==ABSENT ? 2 : drive;
    if (drive==4 && (test==MOUNT_ERROR || test==NO_DISK)) expected[n++]=2;
    if (u->n!=n || memcmp(u->calls,expected,n*sizeof *expected) ||
        !m->nevents || m->events[m->nevents-1]!=0x196 || vm_read(m,SESSION+4) ||
        vm_call(m,0x0306ba00,UPDATE_EVENT)!=(test==UPGRADE)) return 0;
    unsigned scan=!ordinary && test!=NO_DISK;
    if ((vm_read(m,SCAN_REQUEST)&65535)!=scan) return 0;
    if (scan && (!vm_load(m,5) || !vm_run(m,0x0307a92a,0x0307a7f4,128) ||
                 (vm_read(m,SCAN_REQUEST)&65535) || (vm_read(m,CONFIG+15)&255)!=expected[n-1] ||
                 !vm_run(m,0x0307a92a,0x0307a960,64))) return 0;
    return !m->failed;
}

const char *sd_settings_check(const uint8_t *stock, uint8_t *image, const SDProject *p, FILE *log) {
    if (!stock || !image || !p) return "Missing settings verification input.";
    const char *error=resources(stock,image,p);
    if (error) return error;
    if (log) fputs("PASS: settings checkboxes and links in 21 languages, native descriptor reads.\n",log);
    static const unsigned cases[][3]={{0,1,0},{1,0,0},{1,1,0},{1,1,1},{1,1,2}};
    for (unsigned i=0; i<sizeof cases/sizeof *cases; ++i)
        if (!picker(image,p->uac,cases[i][0],cases[i][1],cases[i][2]))
            return "Unexpected USB DAC menu or shortcut.";
    static const unsigned rows[][3]={{0x103,0x244,2},{0x143,0x255,1},{0x10b,0x245,1},{0x128,0x18,4}};
    for (unsigned i=0; i<sizeof rows/sizeof *rows; ++i)
        if (!select_row(image,rows[i][0],rows[i][1],rows[i][2]))
            return "Incorrect saved row in an adjacent settings menu.";
    if (p->uac) for (unsigned i=0; i<3; ++i)
        if (!select_row(image,UAC,0x256,i)) return "Incorrect charging mode selection or feedback.";
    if (log) fputs("PASS: USB data and DAC routes, charging mode selection and adjacent settings.\n",log);
    if (p->refresh) {
        for (unsigned i=READ; i<=UNCONFIGURED; ++i) {
            Usb u={.scenario=i};
            if (!vm_init(&u.vm,image,10,0)) return "Unable to initialize the USB refresh test.";
            int ok=disconnect(&u,p->internal?2:4);
            vm_close(&u.vm);
            if (!ok) {
                static const char *names[]={"read","write","card absent","mount error",
                                            "no disk","upgrade","unconfigured"};
                if (log) fprintf(log,"USB disconnect failed (%s).\n",names[i]);
                return "Unexpected USB remount or library refresh behavior.";
            }
        }
        if (log) fputs("PASS: USB refresh after disconnect, storage selection, fallback and update priority.\n",log);
    }
    return NULL;
}
