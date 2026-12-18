"""Local V3 menu, gesture and drawing tests. Model storage reads and physical I/O."""
import struct
from firmware import stock_image
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)

BASE = stock_image()
TICKS = 0x0300c170
STATE = 0x0300bec0
ORIENTATION = STATE + 0x1c
LAST_MENU = 0x03004100
RAW, FLAGS = 0x0300c090, 0x0300c0ac
CALLER = {21:0x0307aff2, 22:0x0307b3b6, 27:0x0307cfae, 31:0x0307da66,
          32:0x0307b660, 9:0x0307dac4}
RETURN = 0x03040000


class Machine:
    def __init__(self, mod, mode, image):
        self.image, self.mod = image, mod
        self.cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB)
        self.cpu.mem_map(0x03000000,0x100000)
        self.events, self.windows, self.physical = [], [], 0
        self.favorite_saves = []
        self.load(0)
        if mod:
            self.load(mod)
        # These fixtures enter after the settings restore. Disabled is encoded as 1.
        self.write32(ORIENTATION,1)
        self.cpu.mem_write(0x0300c3e2,b'\x01')
        self.write32(0x0300c48c, next(s['offset'] for s in image.sections if s['name']=='lang'))
        self.cpu.mem_write(0x0300c1a0,b'\x02')
        self.cpu.mem_write(0x0300c1b0,b'\x01')  # 430-record language layout
        self.cpu.mem_write(0x0300c1be,b'\x0a\0')
        self.cpu.mem_write(0x0300c844,bytes([mode]))
        for addr in (0x0306b9a0,0x0306bbca,0x030675ec,0x0306a282,0x03071f44,0x0307070e):
            self.cpu.hook_add(UC_HOOK_CODE,self.hook,begin=addr,end=addr)

    def load(self,index):
        desc=self.image.modules[index]
        for kind in ('code','data'):
            off=self.image.l2f(desc[kind+'_load'])
            self.cpu.mem_write(desc[kind+'_exec'],bytes(self.image.d[off:off+desc[kind+'_len']]))
        self.cpu.mem_write(desc['bss_exec'],bytes(desc['bss_len']))

    def read32(self,a):
        return struct.unpack('<I',self.cpu.mem_read(a,4))[0]

    def write32(self,a,x):
        self.cpu.mem_write(a,struct.pack('<I',x & 0xffffffff))

    def ret(self,value=0):
        self.cpu.reg_write(UC_ARM_REG_R0,value)
        self.cpu.reg_write(UC_ARM_REG_PC,self.cpu.reg_read(UC_ARM_REG_LR))

    def hook(self,cpu,a,n,data):
        r0,r1,r2=(cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        if a==0x0306b9a0:
            self.events.append(r0)
            return
        if a==0x0306bbca:
            self.windows.append((r0,r1))
        elif a==0x0307070e:
            # Snapshot the real list at the device's flash-write boundary.
            self.favorite_saves.append(bytes(cpu.mem_read(0x03075674,0x1000)))
        elif a==0x030675ec:
            self.write32(r0,self.physical)
        elif a==0x0306a282:
            if r0+r2>len(self.image.d):
                raise ValueError('Invalid storage read')
            cpu.mem_write(r1,bytes(self.image.d[r0:r0+r2]))
        self.ret()

    def call(self,addr,r0=0,limit=25000):
        self.cpu.reg_write(UC_ARM_REG_R0,r0)
        self.cpu.reg_write(UC_ARM_REG_SP,RETURN)
        self.cpu.reg_write(UC_ARM_REG_LR,RETURN|1)
        self.cpu.emu_start(addr|1,RETURN,count=limit)
        self.check_return(RETURN)
        return self.cpu.reg_read(UC_ARM_REG_R0)

    def check_return(self,target):
        pc=self.cpu.reg_read(UC_ARM_REG_PC)
        if pc!=target or self.cpu.reg_read(UC_ARM_REG_SP)!=RETURN:
            raise ValueError(f'Unexpected return at {pc:#x}, expected {target:#x}')

    def queue(self,value):
        self.write32(RAW,value)
        self.write32(FLAGS,self.read32(FLAGS)|1)

    def get_key(self,value,caller=None):
        if value is not None:
            self.queue(value)
        start=caller or CALLER[self.mod]
        self.cpu.reg_write(UC_ARM_REG_SP,RETURN)
        self.cpu.emu_start(start|1,start+4,count=50000)
        self.check_return(start+4)
        return self.cpu.reg_read(UC_ARM_REG_R0)

    def tick(self,physical):
        self.physical=physical
        self.write32(TICKS,self.read32(TICKS)+2)
        self.call(0x0306772a)
        return self.get_key(None)

    def settings(self,parent,cursor=0):
        header=0x0300e942
        self.cpu.reg_write(UC_ARM_REG_R1,header)
        self.call(0x03069218,parent)
        self.write32(0x03005164,header)
        self.cpu.mem_write(0x0300515a,struct.pack('<H',cursor))
