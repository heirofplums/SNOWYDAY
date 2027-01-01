"""Drive the compiled V3 music service through late changes and decoder failures."""
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
from unicorn import UC_HOOK_CODE, UC_MODE_MCLASS
from unicorn.arm_const import (UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2)
import gapless_audio as gl
import gapless_flac as flac
import native_v3 as native


class Handoff(unittest.TestCase):
    ti = 0x0303D000
    pl = gl.G['PL']
    bbs = gl.G['BBS']

    @classmethod
    def setUpClass(cls):
        _, cls.image, *_ = firmware.compose(dict(firmware.DEFAULT, gaplessPlayback=True))

    def player(self, codec=3, handle=5, target=None):
        with patch.object(native, 'UC_MODE_THUMB', native.UC_MODE_THUMB | UC_MODE_MCLASS):
            m = self.m = native.Machine(33, 0, self.image)
        m.load(gl.GL_SLOT)
        m.write32(gl.G['MS']+12, self.ti)
        for offset, value in ((0,4000),(4,3500),(8,44100),(0x10,2),(0x1c,2),(0x9c,16)):
            m.write32(self.ti+offset, value)
        m.write32(self.pl, 0x10002)
        m.cpu.mem_write(self.pl+0x1c, b'FLA' if codec == 6 else b'WAV')
        m.write32(gl.GLD, gl.MAGIC)
        m.write32(gl.G['CODEC'], codec)
        m.write32(gl.G['CURH'], 2)
        if codec == 6:
            flac.fixture(m)
        self.closed = []
        self.opens = 0
        self.io = []
        self.clocks = []
        self.bb_ready = True
        self.rewind = True
        self.seek_status = 0
        self.next_format = (16, 44100, 2)
        self.next_total = 132300
        self.header = b'RIFF1234WAVE' if target == 3 else b'fLaC' + bytes(8)
        position = gl.G['FTAB'] + handle * 0x27e + 0x20
        def step():
            m.write32(self.pl, 0x20002)
            if target is not None:
                m.cpu.mem_write(self.pl+28, {0:b'MP3',3:b'WAV',6:b'FLA'}[target])
            m.ret()
        def close():
            self.closed.append(m.cpu.reg_read(UC_ARM_REG_R0))
            m.ret()
        def reopen():
            self.opens += 1
            m.write32(self.bbs+4, 3000)
            if target is not None:
                self.assertEqual(m.read32(gl.G['CODEC']), target)
                self.assertEqual(m.read32(gl.G['INITBLK']), handle)
                self.assertEqual(m.read32(gl.G['INITBLK']+8), 0)
                m.cpu.mem_write(self.bbs+12, struct.pack('<3I', *self.next_format))
            if m.read32(gl.G['CODEC']) == 6:
                m.write32(flac.CURSOR, 0)
                m.write32(flac.TOTAL, self.next_total)
            m.ret(1)
        def hook(addr, fn):
            m.cpu.hook_add(UC_HOOK_CODE, lambda *_:fn(), begin=addr, end=addr)
        m.write32(gl.G['FCLOSEP'], native.RETURN+0x101)
        hook(native.RETURN+0x100, close)
        hook(gl.F['SELSTEP'], step)
        hook(gl.F['FOPEN'], lambda:m.ret(handle))
        hook(gl.F['OPEN'], reopen)
        def read_header():
            self.assertEqual(m.cpu.reg_read(UC_ARM_REG_R2), handle)
            self.assertEqual(m.cpu.reg_read(UC_ARM_REG_R1), 12)
            m.cpu.mem_write(m.cpu.reg_read(UC_ARM_REG_R0), self.header)
            m.write32(position, len(self.header))
            m.ret(len(self.header))
        def seek():
            self.assertEqual(m.cpu.reg_read(UC_ARM_REG_R2), handle)
            self.assertEqual(m.cpu.reg_read(UC_ARM_REG_R0), 0)
            self.assertEqual(m.cpu.reg_read(UC_ARM_REG_R1), 0)
            if self.rewind:
                m.write32(position, 0)
            m.ret(self.seek_status)
        def service(name):
            self.io.append(name)
            if name in ('OVL_LOAD', 'LOAD_BB'):
                self.assertEqual(m.read32(gl.GLB+16), 1)
                self.assertEqual(m.read32(gl.G['CURH']), 2)
                ap = 52 if target == 3 else 54
                if name == 'OVL_LOAD':
                    self.assertEqual(m.cpu.reg_read(UC_ARM_REG_R0), ap)
                    self.assertEqual(m.cpu.reg_read(UC_ARM_REG_R1), 7)
                    m.load(ap)
                else:
                    self.assertEqual(m.cpu.reg_read(UC_ARM_REG_R0), ap+24)
                    m.write32(gl.G['BB_READY'], int(self.bb_ready))
            if name == 'META':
                self.assertEqual(m.read32(gl.G['CURH']), handle)
                self.assertEqual(m.read32(gl.GLD+4), gl.ST_IDLE)
                self.assertEqual(m.read32(gl.GLB+16), 0)
            m.ret()
        for offset, name, fn in ((0x104, 'FREADP', read_header),(0x108, 'FSEEKP', seek)):
            m.write32(gl.G[name], native.RETURN+offset+1)
            hook(native.RETURN+offset, fn)
        def clock(kind):
            self.clocks.append((kind, m.cpu.reg_read(UC_ARM_REG_R0)))
            m.ret()
        hook(0x0306b844, lambda:clock('acquire'))
        hook(gl.F['RELEASE_CLOCK'], lambda:clock('release'))
        for name in ('CheckMsg', 'SNIFF', 'CLOSE_CODEC', 'SEND65', 'PENDSV_SET',
                     'MBX_CMD', 'MBX_DAT', 'LYRICS', 'META','OVL_LOAD','LOAD_BB','DelayUs',
                     'FILE_CLOSEALL','SETVEC'):
            hook(gl.F[name], lambda name=name:service(name))
        return m

    def tick(self):
        cpu = self.m.cpu
        cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
        cpu.emu_start(0x03083771, gl.F['LOOP_CONT'], count=10000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), gl.F['LOOP_CONT'])
        return self.m.read32(gl.GLD+4)

    def test_reject_alias_and_invalid_file_handles(self):
        for handle in (2, 8, 9, 0xffffffff):
            m = self.player(handle=handle)
            self.assertEqual(self.tick(), gl.ST_DISABLED)
            self.assertEqual((self.closed, m.read32(gl.G['CURH']), m.read32(self.pl)),
                             ([], 2, 0x10002))

    def test_preparation_window_and_audio_first(self):
        m = self.player()
        m.write32(self.ti, 10000)
        m.write32(self.ti+4, 5999)
        self.assertEqual(self.tick(), gl.ST_IDLE)
        m.write32(self.ti+4, 6000)
        self.assertEqual(self.tick(), gl.ST_ARMED)
        self.assertEqual(self.closed, [])
        self.assertEqual(self.opens, 0)
        self.assertEqual(m.read32(gl.G['CURH']), 2)
        m.cpu.mem_write(self.bbs+12, struct.pack('<3I', 16, 44100, 2))
        self.assertEqual(self.finish(), gl.ST_IDLE)
        self.assertLess(self.io.index('PENDSV_SET'), self.io.index('META'))
        self.assertNotIn('LOAD_BB', self.io)

    def finish(self):
        if self.m.read32(gl.G['CODEC']) == 6:
            self.m.write32(flac.CURSOR, 176400)
        self.m.write32(self.bbs+0x24, 1)
        self.m.write32(self.bbs+0x2c, 1)
        return self.tick()

    def test_lossless_changes_keep_the_previous_pcm_and_stereo_order(self):
        for source,target in ((3,6),(6,3)):
            with self.subTest(source=source):
                m = self.player(source, target=target)
                flac.fixture(m)
                self.assertEqual(self.tick(), gl.ST_ARMED)
                self.assertEqual(m.read32(gl.G['CODEC']), source)
                self.assertEqual(m.read32(gl.GLB+0x28), 0)
                self.assertNotIn('SNIFF', self.io)
                pcm = 0x03041000
                def queue(data):
                    m.cpu.mem_write(pcm, data)
                    m.cpu.mem_write(self.bbs+28, struct.pack('<5I', pcm,len(data)//4,1,0,0))
                    m.call(gl.EXPORT['Prefetch'],limit=160000)
                a,b = b'\x01\x02\x03\x04'*317, b'\x05\x06\x07\x08'*4096
                queue(a)
                self.assertEqual(self.finish(), gl.ST_IDLE)
                self.assertEqual(self.closed, [2])
                self.assertEqual(self.clocks, [('acquire',19 if target==6 else 9),
                                               ('release',9 if target==6 else 19)])
                self.assertEqual(m.read32(gl.G['CODEC']), target)
                self.assertEqual(m.read32(gl.G['CURH']), 5)
                self.assertEqual(m.read32(gl.GLB+8), len(a)+8)
                self.assertEqual(self.io[self.io.index('CLOSE_CODEC'):][:4],
                                 ['CLOSE_CODEC','OVL_LOAD','LOAD_BB','SEND65'])
                self.assertLess(self.io.index('PENDSV_SET'), self.io.index('META'))
                queue(b)
                shim = gl.EXPORT['ShimFlac' if target==6 else 'ShimWav']
                for data in (a,b):
                    m.cpu.reg_write(UC_ARM_REG_R1, pcm-8)
                    m.cpu.reg_write(UC_ARM_REG_R2, pcm-4)
                    self.assertEqual(m.call(shim, 10, limit=160000), 1)
                    self.assertEqual(m.read32(pcm-4), len(data)//4)
                    self.assertEqual(m.cpu.mem_read(m.read32(pcm-8),len(data)), data)

    def test_reject_incompatible_next_file_before_decoding(self):
        self.player(3,target=6)
        self.seek_status = 15
        self.assertEqual(self.tick(), gl.ST_DISABLED)
        self.assertEqual(self.closed, [5])
        for target,header,rewind in ((0,b'',True),(6,b'ID3'+bytes(9),True),(6,b'fLaC',True),
                                     (3,b'RIFF1234AVI ',True),(6,b'fLaC'+bytes(8),False)):
            with self.subTest(target=target,header=header,rewind=rewind):
                source = 6 if target==3 else 3
                m = self.player(source,target=target)
                self.header, self.rewind = header,rewind
                self.assertEqual(self.tick(), gl.ST_DISABLED)
                self.assertEqual(self.closed, [] if target==0 else [5])
                self.assertEqual(m.read32(gl.G['CODEC']), source)
                self.assertEqual(m.read32(gl.G['CURH']), 2)
                self.assertNotIn('CLOSE_CODEC', self.io)

    def test_trim_cannot_enable_a_mixed_decoder_switch(self):
        for gapless, disable_late in ((False,False),(True,False),(True,True)):
            with self.subTest(gapless=gapless,disable_late=disable_late):
                self.image = firmware.compose(dict(firmware.DEFAULT, gaplessPlayback=gapless,
                                                   trimSilence=True))[1]
                m = self.player(3,target=6)
                flac.fixture(m)
                m.write32(gl.PREFERENCE, int(not disable_late))
                if disable_late:
                    self.assertEqual(self.tick(), gl.ST_ARMED)
                    m.write32(gl.PREFERENCE, 1)
                    self.assertEqual(self.finish(), gl.ST_DRAIN)
                    self.assertEqual(self.closed,[5])
                else:
                    self.assertEqual(self.tick(), gl.ST_TAIL)
                    self.assertEqual(self.closed,[])
                self.assertEqual(self.opens,0)
                self.assertEqual(self.clocks,[])
                self.assertEqual(m.read32(gl.G['CURH']),2)

    def test_bad_format_or_decoder_timeout_drains_then_closes_once(self):
        for ready,fmt,count in ((False,(16,44100,2),132300),(True,(16,48000,2),132300),
                                (True,(24,44100,2),132300),(True,(16,44100,1),132300),
                                (True,(16,44100,2),0)):
            with self.subTest(ready=ready,fmt=fmt,count=count):
                m = self.player(3,target=6)
                flac.fixture(m)
                self.bb_ready,self.next_format,self.next_total = ready,fmt,count
                self.assertEqual(self.tick(), gl.ST_ARMED)
                m.write32(gl.GLB+8, 1200)
                self.assertEqual(self.finish(), gl.ST_DRAIN)
                self.assertEqual(self.opens,int(ready))
                self.assertEqual(self.clocks,[('acquire',19),('release',9)])
                self.assertEqual(m.read32(gl.GLB+8),1200)
                self.assertEqual(m.read32(gl.G['CURH']),2)
                self.assertEqual(m.read32(self.pl),0x10002)
                self.assertEqual(self.closed, [])
                m.call(gl.EXPORT['CloseAll'])
                self.assertEqual(self.closed, [5])
                self.assertEqual(m.read32(gl.GLB+8), 0)

    def test_changes_during_prefetch_cancel_only_the_new_file(self):
        for addr, value in ((gl.PREFERENCE,1),(self.ti+0x1c,3),(gl.G['AB'],1),
                            (self.pl+0xc,1),(self.ti+0x20,1),(self.pl,0x20002),
                            (gl.G['CURH'],4),(gl.G['CODEC'],6)):
            for state in (gl.ST_ARMED, gl.ST_SWITCH):
                with self.subTest(addr=hex(addr), state=state):
                    m = self.player()
                    self.assertEqual(self.tick(), gl.ST_ARMED)
                    m.write32(gl.GLD+4, state)
                    m.write32(gl.GLB+8, 48)
                    m.write32(gl.GLB+16, 1)
                    m.write32(addr, value)
                    self.assertEqual(self.tick(), gl.ST_DRAIN)
                    self.assertEqual((self.opens, self.closed), (0, [5]))
                    self.assertEqual((m.read32(gl.GLB+8),m.read32(gl.GLB+12),m.read32(gl.GLB+16)),
                                     (48,0,0))
                    if state == gl.ST_SWITCH:
                        self.assertEqual((m.read32(self.bbs+0x24),m.read32(self.bbs+0x2c)), (1,1))

    def test_short_track_does_not_reuse_live_ring(self):
        m = self.player()
        m.write32(gl.GLB+8, 800)
        self.assertEqual(self.tick(), gl.ST_IDLE)
        m.write32(gl.GLB+8, 0)
        self.assertEqual(self.tick(), gl.ST_ARMED)

    def test_watchdog_paused_buffered_and_clock_wrap(self):
        m = self.player()
        self.assertEqual(self.tick(), gl.ST_ARMED)
        m.write32(self.ti+4, 4000)
        for addr in (gl.G['PLAYST'],gl.GLB+8,self.bbs+0x24):
            m.write32(addr, 1)
            self.tick()
            m.write32(native.TICKS, m.read32(native.TICKS)+500)
            self.assertEqual(self.tick(), gl.ST_ARMED)
            m.write32(addr, 0)
        m.write32(native.TICKS, -40)
        self.tick()
        m.write32(native.TICKS, gl.STALL_TICKS-41)
        self.assertEqual(self.tick(), gl.ST_ARMED)
        m.write32(native.TICKS, gl.STALL_TICKS-40)
        m.write32(self.ti+4, 4000)
        self.assertEqual(self.tick(), gl.ST_DRAIN)
        self.assertEqual(self.closed, [5])
        self.assertEqual(m.read32(self.ti+4), 4000)

    def test_flac_chains_only_on_exact_end_and_valid_next_stream(self):
        for delta, total, expected in ((0,132300,gl.ST_IDLE),(-1,132300,gl.ST_DRAIN),
                                      (1,132300,gl.ST_DRAIN),(0,0,gl.ST_DRAIN)):
            with self.subTest(delta=delta, next_total=total):
                m = self.player(6)
                self.next_total = total
                self.assertEqual(self.tick(), gl.ST_ARMED)
                m.write32(flac.CURSOR, 176400 + delta)
                m.write32(self.bbs+0x24, 1)
                m.write32(self.bbs+0x2c, 1)
                self.assertEqual(self.tick(), expected)
                self.assertEqual(self.opens, int(delta == 0))
                self.assertEqual(m.read32(gl.G['CURH']), 5 if expected == gl.ST_IDLE else 2)
                self.assertEqual(m.read32(self.pl), 0x20002 if expected == gl.ST_IDLE else 0x10002)
