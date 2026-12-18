"""Execute the V3 sample counter and PCM dispatch in the generated FLAC decoder."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4,
                               UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
                               UC_ARM_REG_R9, UC_ARM_REG_SP)
import gapless_flac as flac
import native_v3 as native


class FlacBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.image, *_ = firmware.compose(dict(firmware.DEFAULT, gaplessPlayback=True))

    def test_real_streaminfo_parser_and_gate(self):
        flac.verify(self.image, native)

    def test_decoded_sample_bounds(self):
        self.check_blocks(self.image)

    def test_trim_without_gapless(self):
        _, image, *_ = firmware.compose(dict(firmware.DEFAULT, trimSilence=True,
                                              gaplessPlayback=False))
        self.check_blocks(image)

    def check_blocks(self, image):
        m = native.Machine(33, 0, image)
        cpu = m.cpu
        cpu.mem_map(0x01000000, 0x60000)
        m.load(78)
        context = m.read32(0x01004694)
        frames = m.read32(0x01002ca0)
        copies = []

        def pcm_copy(uc, addr, size, user):
            sp = uc.reg_read(UC_ARM_REG_SP)
            copies.append((m.read32(sp), m.read32(sp + 4)))
            m.ret()

        cpu.hook_add(UC_HOOK_CODE, pcm_copy, begin=0x01002df6, end=0x01002df6)
        for total, cursor, block, expected in (
            (8192, 4096, 4096, [(0, 4096)]),
            (8193, 8192, 1, [(0, 1)]),
            (8193, 8192, 4096, [(0, 1)]),
            (8192, 8192, 4096, []),
            (8192, 8193, 4096, []),
            (0, 4096, 4096, [(0, 4096)]),
            ((1 << 32) + 3, (1 << 32) - 4, 512, [(0, 7)]),
            ((1 << 36) - 1, (1 << 36) - 8193, 8192, [(0, 8192)]),
            (10000, 128, 16384, [(0, 8192), (8192, 1680)]),
        ):
            with self.subTest(total=total, cursor=cursor, block=block):
                copies.clear()
                cpu.mem_write(flac.TOTAL, struct.pack('<Q', total))
                cpu.mem_write(flac.CURSOR, struct.pack('<Q', cursor))
                m.write32(context + 4, 2)
                m.write32(context + 0x30, block)
                m.write32(frames, 0)
                # Enter after decoding, with the stack frame created by 0x4564.
                sp = native.RETURN - 48
                cpu.mem_write(sp, bytes(48))
                m.write32(native.RETURN - 4, native.RETURN | 1)
                for reg, value in ((UC_ARM_REG_SP, sp), (UC_ARM_REG_R1, 2),
                                   (UC_ARM_REG_R4, context), (UC_ARM_REG_R6, frames),
                                   (UC_ARM_REG_R7, 111), (UC_ARM_REG_R8, 0xc000),
                                   (UC_ARM_REG_R9, 0)):
                    cpu.reg_write(reg, value)
                cpu.emu_start(0x010045f5, native.RETURN, count=1000)
                m.check_return(native.RETURN)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 111 if expected else 0)
                self.assertEqual(m.read32(frames), expected[0][1] if expected else 0)
                if m.read32(context + 0x54):
                    cpu.reg_write(UC_ARM_REG_R1, frames)
                    self.assertEqual(m.call(0x01003040), 1)
                self.assertEqual(copies, expected)
                self.assertEqual(m.read32(context + 0x54), 0)
                position = struct.unpack('<Q', cpu.mem_read(flac.CURSOR, 8))[0]
                self.assertEqual(position, cursor + sum(n for _, n in expected))


if __name__ == '__main__':
    unittest.main()
