"""Drive the compiled V3 music service through late changes and decoder failures."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
from unicorn import UC_HOOK_CODE, UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_R0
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

    def player(self, codec=3, handle=5):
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
        def step():
            m.write32(self.pl, 0x20002)
            m.ret()
        def close():
            self.closed.append(m.cpu.reg_read(UC_ARM_REG_R0))
            m.ret()
        def reopen():
            self.opens += 1
            m.write32(self.bbs+4, 3000)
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
        for name in ('CheckMsg', 'SNIFF', 'CLOSE_CODEC', 'SEND65', 'PENDSV_SET',
                     'MBX_CMD', 'MBX_DAT', 'LYRICS', 'META'):
            hook(gl.F[name], m.ret)
        return m

    def tick(self):
        cpu = self.m.cpu
        cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
        cpu.emu_start(0x03083771, gl.F['LOOP_CONT'], count=10000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), gl.F['LOOP_CONT'])
        return self.m.read32(gl.GLD+4)

    def test_reject_alias_and_invalid_file_handles(self):
        for handle in (2, 9, 0xffffffff):
            m = self.player(handle=handle)
            self.assertEqual(self.tick(), gl.ST_DISABLED)
            self.assertEqual((self.closed, m.read32(gl.G['CURH']), m.read32(self.pl)),
                             ([], 2, 0x10002))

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
