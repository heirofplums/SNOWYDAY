"""Execute the V3 screensaver on the same CPU model as the build checks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import gapless_audio as gl
import native_v3 as native
import saver_runtime as saver
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0


class ScreensaverRuntime(unittest.TestCase):
    def test_audio_priority_holds_then_resumes_without_skips_or_bursts(self):
        for buffered in (True, False):
            with self.subTest(buffered=buffered):
                image = firmware.stock_image()
                saver.install(image, [], 240, 84, 20, 3, buffered=buffered)
                m = native.Machine(0, 0, image)
                draws = []

                def observe(cpu, addr, size, user):
                    if addr == 0x030697a8:
                        draws.append(cpu.reg_read(UC_ARM_REG_R0))
                    m.ret()

                for addr in (0x0306aa0c, 0x030697a8):
                    m.cpu.hook_add(UC_HOOK_CODE, observe, begin=addr, end=addr)

                def poll(ticks=5):
                    m.write32(native.TICKS, m.read32(native.TICKS)+ticks)
                    m.call(0x0306aa54)

                m.write32(gl.GLD, gl.MAGIC)
                m.write32(gl.GLB+16, 1)
                m.write32(gl.G['AO']+16, 1)
                m.call(0x0306b9a0, 0x17)
                poll(0)  # first frame must replace the previous UI immediately
                poll(100)
                if buffered:
                    m.write32(gl.G['AO']+16, 0)
                    m.write32(gl.GLB+16, 0)
                    for n in range(gl.HEAD_BLOCKS+2, 2, -1):
                        m.write32(gl.GLB+12, n)
                        poll()
                    m.write32(gl.GLB+12, 0)
                    for queued in (16384, 4616, 8):
                        m.write32(gl.GLB+8, queued)
                        poll()
                self.assertEqual(draws, [240])
                m.write32(gl.G['AO']+16, 0)
                m.write32(gl.GLB+8, 0)
                poll(0)
                self.assertEqual(draws, [240])
                poll()
                poll(0)
                self.assertEqual(draws, [240, 241])
                m.write32(gl.GLB+12, 1)  # normal arming should keep animating
                m.write32(gl.GLB+8, 4616)
                poll()
                m.write32(gl.GLB+12, 8)
                m.write32(gl.G['AO']+16, 1)
                m.write32(gl.G['AO']+8, 1)  # paused
                poll()
                m.write32(gl.GLD, 0)  # stale overlay data
                m.write32(gl.G['AO']+8, 0)
                m.write32(gl.G['AO']+16, 0)
                poll()
                self.assertEqual(draws, [240, 241, 242, 243, 244])

    def test_project_with_independent_animations(self):
        light, dark = '0'*4096, '1'*4096
        for enabled, frames in ((False, []), (True, [light]), (True, [light, dark, light])):
            with self.subTest(enabled=enabled, frames=len(frames)):
                project = firmware.validate_project(dict(
                    firmware.DEFAULT, screensaver=enabled, screensaverFrames=frames,
                    intro={'frames': [dark, light]}, shutdownFrames=[light, dark],
                    animationFps={'screensaver': 23.98}, screensaverBrightness=5))
                _, image, changes, _, _ = firmware.compose(project)
                self.assertEqual(any(c['kind'] == 'screensaver_runtime' for c in changes), enabled)
                self.assertIn('PASS: screensaver', saver.verify(image, project, native))

    def test_timeout_respects_activity_and_always_on(self):
        image = firmware.stock_image()
        saver.install(image, [], 240, 3, 20, 3)
        m = native.Machine(0, 0, image)
        levels, draws, off = [], [], []

        def observe(cpu, addr, size, user):
            if addr == 0x0306aa0c:
                levels.append(cpu.reg_read(UC_ARM_REG_R0))
            elif addr == 0x030697a8:
                draws.append(cpu.reg_read(UC_ARM_REG_R0))
            elif addr == 0x0306a37e:
                off.append(m.read32(native.TICKS))
            m.ret()

        for addr in (0x0306aa0c, 0x030697a8, 0x0306a37e, 0x0306a3b0):
            m.cpu.hook_add(UC_HOOK_CODE, observe, begin=addr, end=addr)

        def poll(tick):
            m.write32(native.TICKS, tick)
            m.call(0x0306aa54)

        m.cpu.mem_write(0x0300c1a8, b'\x01')  # 30 seconds
        m.cpu.mem_write(saver.PREFERENCE, b'\x00\x04')
        poll(2900)
        m.call(0x0305639c)  # activity resets the existing timer
        poll(5900)
        self.assertEqual((draws, levels, off), ([], [], []))
        poll(5901)
        poll(5906)
        self.assertEqual((draws, levels), ([240, 241], [4]))
        m.call(0x0305639c)
        m.cpu.mem_write(0x0300c1a8, b'\x06')  # Always On
        m.cpu.mem_write(saver.PREFERENCE, b'\x00\x00')
        poll(500000)
        self.assertEqual((draws, levels, off), ([240, 241], [4], []))
        m.call(0x0306b9a0, 0x17)  # Power still works with Always On
        poll(500000)
        self.assertEqual((draws, levels), ([240, 241, 240], [4, 0]))
        m.call(0x0305639c)
        m.cpu.mem_write(0x0300c1a8, b'\x01')
        m.cpu.mem_write(saver.PREFERENCE, b'\x01\x00')  # disable on device
        poll(503001)
        poll(503010)
        self.assertEqual((draws, levels, off), ([240, 241, 240], [4, 0], [503001]))

    def test_elapsed_time_wrap_order_and_no_second_draw_on_same_tick(self):
        first, count = 65532, 3
        for rate in (1, 20, 23.98, 60):
            with self.subTest(rate=rate):
                image = firmware.stock_image()
                saver.install(image, [], first, count, rate, 3)
                m = native.Machine(0, 0, image)
                draws, levels = [], []

                def observe(cpu, addr, size, user):
                    (levels if addr == 0x0306aa0c else draws).append(cpu.reg_read(UC_ARM_REG_R0))
                    m.ret()

                for addr in (0x0306aa0c, 0x030697a8):
                    m.cpu.hook_add(UC_HOOK_CODE, observe, begin=addr, end=addr)
                # Invalid stored brightness must fall back to the project level.
                m.cpu.mem_write(saver.PREFERENCE, b'\0\xff')
                start = 0xffffffde
                m.write32(native.TICKS, start)
                m.call(0x0306b9a0, 0x17)
                m.call(0x0306aa54)
                self.assertEqual(levels, [2])
                for elapsed in range(1, 202):
                    m.write32(native.TICKS, start+elapsed)
                    m.call(0x0306aa54)
                    m.call(0x0306aa54)
                    self.assertEqual(len(draws), 1+elapsed*round(rate*100)//10000)
                self.assertEqual(draws, [first+i % count for i in range(len(draws))])
                # Delayed UI service should never run a burst of missed frames.
                before = len(draws)
                m.write32(native.TICKS, start+1201)
                m.call(0x0306aa54)
                m.call(0x0306aa54)
                self.assertEqual(len(draws), before+1)
                self.assertEqual(draws[-1], first + before % count)

    def test_unsupported_revision_is_rejected_before_writing(self):
        image = firmware.stock_image()
        image.patch(0, 0x0306aa5c, b'\0\0')
        before = bytes(image.d)
        changes = []
        with self.assertRaisesRegex(ValueError, 'Unexpected V3 screensaver'):
            saver.install(image, changes, 240, 2, 20, 3)
        self.assertEqual(changes, [])
        self.assertEqual(image.d, before)


if __name__ == '__main__':
    unittest.main()
