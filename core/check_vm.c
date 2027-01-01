/* Execute the selected player's actual Thumb handlers with bounded input,
 * isolated device RAM, and only the hardware/storage boundary stubbed out. */
#include "check_vm.h"
#include <stdlib.h>

#define RETURN_PC 0x03040000u
#define TICKS 0x0300c170u
#define INPUT 0x0300c090u
#define FLAGS 0x0300c0acu

static uint32_t reg(VM *m,int r){
    uint32_t v=0;
    if(uc_reg_read(m->cpu,r,&v))m->failed=1;
    return v;
}
static void set(VM *m,int r,uint32_t v){
    if(uc_reg_write(m->cpu,r,&v))m->failed=1;
}
uint32_t vm_read(VM *m,uint32_t addr){
    uint32_t v=0;if(uc_mem_read(m->cpu,addr,&v,4))m->failed=1;return v;
}
void vm_write(VM *m,uint32_t addr,uint32_t value){
    if(uc_mem_write(m->cpu,addr,&value,4))m->failed=1;
}
void vm_ret(VM *m,uint32_t result){
    set(m,UC_ARM_REG_R0,result);set(m,UC_ARM_REG_PC,reg(m,UC_ARM_REG_LR));
}
static void hook(uc_engine *cpu,uint64_t a,uint32_t size,void *ud){
    (void)size;VM *m=ud;
    uint32_t r0=reg(m,UC_ARM_REG_R0),r1=reg(m,UC_ARM_REG_R1),r2=reg(m,UC_ARM_REG_R2);
    switch(a){
    case 0x0306b9a0:
        if(m->nevents<128)m->events[m->nevents++]=r0;else m->failed=1;
        return;
    case 0x0306bbca:
        if(m->nwindows<32){
            m->params[m->nwindows]=r1;m->windows[m->nwindows++]=r0;
        }else m->failed=1;
        break;
    case 0x0307070e:
        if(m->favorites<2 && uc_mem_read(cpu,0x03075674,m->saved[m->favorites],8))m->failed=1;
        ++m->favorites;break;
    case 0x030675ec:vm_write(m,r0,m->physical);break;
    case 0x0306a282:
        if(r0>SD_IMAGE_SIZE||r2>SD_IMAGE_SIZE-r0||uc_mem_write(cpu,r1,m->image+r0,r2))m->failed=1;
        break;
    }
    vm_ret(m,0);
}
int vm_load(VM *m,unsigned module){
    if(module>=91)return 0;
    const uint8_t *row=m->image+0x208+module*32;
    for(unsigned i=0;i<2;i++,row+=12){
        uint32_t load=sd_u32(row),base=sd_u32(m->image+0x200),addr=sd_u32(row+4),size=sd_u32(row+8);
        if(!size)continue;
        if(load<base||load-base>SD_CODE_END-512||size>SD_CODE_END-512-(load-base)||
           uc_mem_write(m->cpu,addr,m->image+512+(load-base),size))return 0;
    }
    uint32_t size=sd_u32(row+4);
    if(size>0x100000)return 0;
    if(size){
        uint8_t *bss=calloc(1,size);
        int ok=bss&&!uc_mem_write(m->cpu,sd_u32(row),bss,size);
        free(bss);if(!ok)return 0;
    }
    return 1;
}
void vm_close(VM *m){if(m->cpu)uc_close(m->cpu);m->cpu=NULL;}
int vm_init(VM *m, uint8_t *image,unsigned module,unsigned mode){
    static const uint32_t caller[91]={[21]=0x0307aff2,[22]=0x0307b3b6,[27]=0x0307cfae,
            [31]=0x0307da66,[32]=0x0307b660,[9]=0x0307dac4};
    memset(m,0,sizeof *m);
    if(module>=91||uc_open(UC_ARCH_ARM,UC_MODE_THUMB,&m->cpu))return 0;
    m->image=image;m->caller=caller[module];
    if(uc_mem_map(m->cpu,0x03000000,0x100000,UC_PROT_ALL)||!vm_load(m,0)||
       (module&&!vm_load(m,module)))goto fail;
    vm_write(m,0x0300bedc,1);
    vm_write(m,0x0300c48c,sd_u32(image+0xf8));
    const uint8_t bytes[]={1,2,1,10,0,(uint8_t)mode};
    const uint32_t addr[]={0x0300c3e2,0x0300c1a0,0x0300c1b0,0x0300c1be,0x0300c1bf,0x0300c844};
    for(unsigned i=0;i<sizeof bytes;i++)if(uc_mem_write(m->cpu,addr[i],bytes+i,1))goto fail;
    const uint32_t a[]={0x0306b9a0,0x0306bbca,0x030675ec,0x0306a282,0x03071f44,0x0307070e};
    uc_hook handle;
    for(unsigned i=0;i<sizeof a/sizeof *a;i++)
        if(uc_hook_add(m->cpu,&handle,UC_HOOK_CODE,hook,m,a[i],a[i]))goto fail;
    if(!m->failed)return 1;
fail:
    vm_close(m);m->failed=1;return 0;
}
int vm_run(VM *m,uint32_t addr,uint32_t stop,unsigned limit){
    if(!m->failed && (uc_emu_start(m->cpu,addr|1,stop,0,limit)||reg(m,UC_ARM_REG_PC)!=stop))m->failed=1;
    return !m->failed;
}
uint32_t vm_call(VM *m,uint32_t addr,uint32_t r0){
    set(m,UC_ARM_REG_R0,r0);set(m,UC_ARM_REG_SP,RETURN_PC);set(m,UC_ARM_REG_LR,RETURN_PC|1);
    if(!vm_run(m,addr,RETURN_PC,25000)||reg(m,UC_ARM_REG_SP)!=RETURN_PC)m->failed=1;
    return reg(m,UC_ARM_REG_R0);
}
void vm_queue(VM *m,uint32_t value){
    vm_write(m,INPUT,value);vm_write(m,FLAGS,vm_read(m,FLAGS)|1);
}
static uint32_t dispatch(VM *m){
    set(m,UC_ARM_REG_SP,RETURN_PC);
    if(!vm_run(m,m->caller,m->caller+4,50000)||reg(m,UC_ARM_REG_SP)!=RETURN_PC)m->failed=1;
    return reg(m,UC_ARM_REG_R0);
}
uint32_t vm_key(VM *m,uint32_t value){vm_queue(m,value);return dispatch(m);}
uint32_t vm_tick(VM *m,uint32_t physical){
    m->physical=physical;vm_write(m,TICKS,vm_read(m,TICKS)+2);
    vm_call(m,0x0306772a,0);return dispatch(m);
}
