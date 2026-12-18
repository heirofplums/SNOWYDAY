"""Execute the V3 CUE path against the stock playlist selector and refill."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
from unicorn.arm_const import UC_ARM_REG_R1
import native_v3
import gapless_audio as gl
import gapless_cue as cue


class CuePlayback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.image, *_ = firmware.compose(dict(firmware.DEFAULT, gaplessPlayback=True))

    def fixture(self):
        return cue._CueFixture(self.image, native_v3)

    def test_same_selection_as_stock_without_reopening_the_file(self):
        for kind in (0, 1, 3, 4, 5, 100):
            with self.subTest(library=kind):
                manual, joined = self.fixture(), self.fixture()
                pl = manual.playlist
                for f in (manual, joined):
                    f.m.cpu.mem_write(pl+0xf2, bytes([kind,0]))
                # The V3 mode-2 handler sets +0xa before the normal selector.
                manual.m.cpu.mem_write(pl+0xa, b'\x02\0')
                manual.m.cpu.reg_write(UC_ARM_REG_R1, 1)
                self.assertEqual(manual.m.call(gl.F['SELSTEP'], pl), 0)
                joined.run(True)
                for where, size in ((pl, 0x140), (cue.TAGS, 1018)):
                    self.assertEqual(manual.m.cpu.mem_read(where,size),
                                     joined.m.cpu.mem_read(where,size))

    def test_only_transition_at_a_contiguous_boundary(self):
        for now, end, advance in ((29999,61000,False), (30000,61000,True),
                                  (30100,0,True), (61000,61000,False),
                                  (90000,0,False), (0xffffffff,61000,False)):
            with self.subTest(now=now,end=end):
                f = self.fixture()
                f.time = now
                f.record[4] = end
                f.run(advance)

    def test_one_clock_through_multiple_chapters_and_real_eof(self):
        f = self.fixture()
        f.run(True)
        f.next_index = 2
        f.record[3:] = [61000, 0]
        f.tags = 'Chapter three'.encode('utf-16-le').ljust(256,b'\0') + f.tags[256:]
        f.time = 60999
        f.run(False)
        self.assertEqual(f.reads, [])
        f.time = 61012
        f.run(True)
        f.time = 90000
        f.run(False)
        self.assertEqual(f.reads, [])

    def test_other_file_or_invalid_chapter_leaves_the_title_intact(self):
        for index, value in ((0,49), (1,10), (3,29999), (3,30001), (4,30000),
                             (4,30008), (4,95000)):
            with self.subTest(index=index,value=value):
                f = self.fixture()
                f.record[index] = value
                f.run(False)
                self.assertEqual(len(f.reads), 2)
        for step in (1, 2, 3):
            with self.subTest(failed_read=step):
                f = self.fixture()
                f.fail_read = step
                f.run(False)
                self.assertEqual(len(f.reads), step)

    def test_no_reads_or_ring_writes_when_busy_or_ineligible(self):
        pl, ti = gl.G['PL'], cue._CueFixture.track
        for addr, value in ((pl+0x44,0), (pl,3 | 3<<16), (pl+0xc,1),
                            (pl+0xf2,10), (pl+0xf4,8), (ti+0x1c,1), (ti+0x20,1),
                            (ti+4,30000), (gl.G['AB'],1), (gl.G['PLAYST'],1),
                            (gl.G['AO']+10,1), (gl.GLD,0), (gl.GLD+4,gl.ST_ARMED),
                            (gl.GLB+8,512), (gl.GLB+12,1), (gl.GLB+16,1),
                            (gl.GLB+0x2c,1), (gl.PREFERENCE,1), (None,1)):
            with self.subTest(addr=addr, value=value):
                f = self.fixture()
                if addr is None:
                    f.pending = True
                else:
                    f.m.write32(addr,value)
                before = b'\xab'*0x420
                f.m.cpu.mem_write(gl.RING1,before)
                f.run(False)
                self.assertEqual(f.reads, [])
                self.assertEqual(f.m.cpu.mem_read(gl.RING1,len(before)), before)

    def test_trim_alone_keeps_the_original_time_hook(self):
        stock, image, changes, *_ = firmware.compose(
            dict(firmware.DEFAULT, gaplessPlayback=False, trimSilence=True))
        off = stock.region(33,cue.HOOK)[0]
        self.assertEqual(stock.d[off:off+4],image.d[off:off+4])
        self.assertFalse(any(c['kind']=='gapless_cue_time' for c in changes))
        _, image, *_ = firmware.compose(
            dict(firmware.DEFAULT, gaplessPlayback=True, trimSilence=True))
        cue.verify(image,native_v3)


if __name__ == '__main__':
    unittest.main()
