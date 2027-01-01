#pragma once
#include "engine.h"
#include <stdio.h>
#include <unicorn/unicorn.h>
typedef struct VM {
    uc_engine *cpu;
    uint8_t *image;
    uint32_t caller,events[128],windows[32],physical;
    unsigned nevents,nwindows,favorites;
    int failed;
    uint32_t params[32];
    uint8_t saved[2][8];
} VM;
int vm_init(VM *m, uint8_t *image,unsigned module,unsigned mode);
void vm_close(VM *m);
uint32_t vm_read(VM *m,uint32_t addr);
void vm_write(VM *m,uint32_t addr,uint32_t value);
void vm_queue(VM *m,uint32_t value);
uint32_t vm_call(VM *m,uint32_t addr,uint32_t r0);
uint32_t vm_key(VM *m,uint32_t value);
uint32_t vm_tick(VM *m,uint32_t physical);
int vm_run(VM *m,uint32_t addr,uint32_t stop,unsigned limit);
void vm_ret(VM *m,uint32_t result);
int vm_load(VM *m,unsigned module);
