"""Simulate the V3 driver across overlay swaps with an in-memory music database."""
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
from unicorn import Uc, UC_HOOK_CODE, UC_MODE_MCLASS
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R4, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_SP, UC_ARM_REG_PC)


class Scan(unittest.TestCase):
    def test_auto_refresh_setting_and_scan_dispatch(self):
        import verify_music
        old=dict(firmware.DEFAULT)
        old.pop('autoRefresh')
        self.assertFalse(firmware.validate_project(old)['autoRefresh'])
        with self.assertRaises(ValueError):
            firmware.validate_project(dict(old,autoRefresh=1))
        with self.assertRaises(ValueError):
            firmware.validate_project(dict(old,refreshSource='both'))
        off=firmware.validate_project(old)
        on=firmware.validate_project(dict(old,autoRefresh=True))
        self.assertNotEqual(firmware.project_hash(off),firmware.project_hash(on))
        for project in (off,on,dict(on,refreshSource='flash')):
            _,image,changes,*_=firmware.compose(project)
            self.assertEqual(any(c['kind']=='auto_refresh_call' for c in changes),project['autoRefresh'])
            check=next(t for t in verify_music.tests(native,image,project)
                       if t._testMethodName=='test_auto_refresh_after_upgrade')
            check.debug()
        for drive in (2,4):
            m=native.Machine(5,0,image)
            cpu=m.cpu
            config=0x0300c190
            cpu.mem_write(config+0xe,bytes([drive]))
            cpu.mem_write(0x03004908,b'\0')
            cpu.mem_write(config+0x42,b'\1')
            for addr in (0x030705a2,0x0307065c):
                cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(),begin=addr,end=addr)
            cpu.emu_start(0x0307a92b,0x0307a954,count=128)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC),0x0307a954)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_R0),0)
            self.assertEqual(cpu.mem_read(config+0xe,1)[0],drive)
            self.assertEqual(cpu.mem_read(config+0x42,2),bytes(2))
            self.assertEqual(cpu.mem_read(0x03004908,1),bytes(1))
            cpu.emu_start(0x0307a92b,0x0307a960,count=64)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC),0x0307a960)

    def test_scan_refresh_newest_folder_first_and_restore_audio_overlay(self):
        p = dict(firmware.DEFAULT, gaplessPlayback=True)
        _,image,*_ = firmware.compose(p)
        # The driver uses Cortex-M interrupt-mask instructions around the file reader.
        with patch.object(native,'Uc',lambda arch,mode:Uc(arch,mode|UC_MODE_MCLASS)):
            m=native.Machine(5,0,image)
        cpu=m.cpu
        m.load(45)
        m.write32(0x0300c1be,3)
        m.write32(0x0300c1c4,3)
        db=32
        m.write32(0x0300c174,db)
        original_reader=bytes(cpu.mem_read(0x0305c4a2,4))
        original_music=bytes(cpu.mem_read(0x03087c30,2066))
        modules=[]
        entries=[struct.pack('<4H',i,1,0,0) for i in range(3)]
        disk={0x52160:b''.join(entries),0x52140:struct.pack('<3H',0,1,2)}
        for i,date in enumerate((4,9,6)):
            disk[4*i+1]=bytes(0xf8)+struct.pack('<I',date)
        written={}
        def service(cpu,addr,size,user):
            a,b,c,d=(cpu.reg_read(r) for r in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3))
            if addr==0x0306c01c:
                modules.append(a)
                m.load(a)
            elif addr==0x0307d186:
                self.assertNotEqual(cpu.mem_read(0x0305c4a2,4),original_reader)
            elif addr==0x0307dc20:
                self.assertEqual(cpu.mem_read(0x0305c4a2,4),original_reader)
            elif addr==0x0307c9b2:
                self.assertEqual(m.read32(a+8),0x100)
                self.assertEqual(m.read32(0x0309d150),db+0x52820)
                m.write32(d,2)
            elif addr==0x0306bccc:
                self.assertEqual(a,0x30001)
                cpu.mem_write(d,disk.get(b//512-db,b'').ljust(c,b'\0'))
            elif addr==0x0306c0be:
                self.assertEqual(a,0x30001)
                written[b-db]=bytes(cpu.mem_read(d,c*512))
            elif addr==0x03057a50:
                cpu.mem_write(a,bytes(b))
            m.ret()
        for addr in (0x0306c01c,0x0307d186,0x0307dc20,0x0307a768,0x0307cb7c,0x0307c9b2,
                     0x0306bccc,0x0306c0be,0x03057a50,0x03067090):
            cpu.hook_add(UC_HOOK_CODE,service,begin=addr,end=addr)
        for reg,value in ((UC_ARM_REG_SP,native.RETURN),(UC_ARM_REG_R4,0x0300c190),
                          (UC_ARM_REG_R7,native.TICKS),(UC_ARM_REG_R8,0x0300c174)):
            cpu.reg_write(reg,value)
        cpu.emu_start(0x0307a80f,0x0307a83a,count=500000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC),0x0307a83a)
        self.assertEqual(modules,[40,39,40])
        self.assertEqual(written[0x52380][:24],entries[1]+entries[2]+entries[0])
        self.assertEqual(written[0x52820][6:8],b'\2\0')
        self.assertEqual(cpu.mem_read(0x0305c4a2,4),original_reader)
        self.assertNotEqual(cpu.mem_read(0x03087c30,2066),original_music)
        m.load(33)
        m.load(45)
        self.assertEqual(cpu.mem_read(0x03087c30,2066),original_music)
