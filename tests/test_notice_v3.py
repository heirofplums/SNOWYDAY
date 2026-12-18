"""Exercise V3's real notice descriptor, key sampler and window dispatcher."""
import copy
import itertools
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
from notice_v3 import NOTICE, STATUS, UPDATE, install
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_R5


BROWSER, PLAYBACK, CONFIRM = 0x0300e718, 0x0300e6a4, 0x03004608
STATE, SCROLLER, GESTURE = 0x0300be64, 0x03004d54, 0x030040fc
ARGS, ACTIVE = 0x03024000, 0x03024020


def build(custom):
    project = copy.deepcopy(firmware.DEFAULT)
    for name in ('controls', 'memory', 'volumeDirection', 'hideFavorites'):
        project['features'][name] = custom
    project['configuration'] = dict(
        order=list(range(6)), bindings=copy.deepcopy(firmware.DEFAULT_BINDINGS),
        menus=[dict(enabled=bool(n), features=[True]*n) for n in (2, 10, 10, 6, 9, 0)])
    return firmware.compose(project)[1]


def machine(image, mod=31):
    m = native.Machine(mod, 0, image)
    # Skip physical panel I/O in the stock open/close routines.
    for addr in (0x0306a75e, 0x0306a770, 0x0306a7fa, 0x0306a78a, 0x0306a736):
        m.cpu.hook_add(UC_HOOK_CODE, lambda *_: m.ret(), begin=addr, end=addr)
    if mod == 31:
        # The parent has no mounted storage in this fixture. Exercise its
        # real key reader separately after the dispatcher has dismissed us.
        for offset in (8, 12):
            addr = m.read32(BROWSER+offset) & ~1
            m.cpu.hook_add(UC_HOOK_CODE, lambda *_: m.ret(), begin=addr, end=addr)
        m.write32(ACTIVE, BROWSER)
    return m


def open_error(m, body=0x54, seconds=3):
    m.cpu.mem_write(ARGS, struct.pack('<5H', 0x38, body, seconds, 0, 1))
    m.cpu.reg_write(UC_ARM_REG_R1, NOTICE)
    m.cpu.reg_write(UC_ARM_REG_R2, ARGS)
    m.call(0x03059e0c, BROWSER)


def dispatch(m):
    m.cpu.reg_write(UC_ARM_REG_R5, ACTIVE)
    m.cpu.emu_start(0x0306ba9d, 0x0306bb0c, count=5000)
    m.check_return(0x0306bb0c)


def redraw(m, status):
    # The stock renderer has just drawn the current text and read its state.
    m.cpu.mem_write(SCROLLER+0x2e, struct.pack('<H', status))
    m.cpu.reg_write(UC_ARM_REG_R4, STATE)
    m.cpu.reg_write(UC_ARM_REG_R0, SCROLLER)
    m.cpu.emu_start(STATUS | 1, 0x03061168, count=5000)
    m.check_return(0x03061168)


class NotificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.images = [build(False), build(True)]

    def test_physical_short_and_long_press_dismiss_once_without_replay(self):
        for custom, key, samples in itertools.product((False, True), (1, 4, 8, 64), (4, 39)):
            with self.subTest(custom=custom, key=key, samples=samples):
                m = machine(self.images[custom])
                open_error(m)
                self.assertEqual(m.read32(NOTICE+8), UPDATE | 1)
                m.write32(GESTURE, 0x60 if custom else 1)
                m.write32(GESTURE+4, 2 if custom else 1)
                for physical in [key]*samples + [0]:
                    m.physical = physical
                    m.write32(native.TICKS, m.read32(native.TICKS)+2)
                    m.call(0x0306772a)
                    dispatch(m)
                    self.assertEqual(m.read32(BROWSER), NOTICE if physical else 0)
                self.assertEqual(m.read32(GESTURE), 0)
                self.assertEqual(m.read32(GESTURE+4), 2 if custom else 0)
                self.assertEqual(m.get_key(None), 0)
                self.assertEqual(m.tick(0), 0)
                self.assertEqual(m.events, [0xe2, 0xe3])
                self.assertFalse(m.windows)

    def test_wheel_burst_in_either_direction_is_consumed(self):
        for image, counter, orientation in itertools.product(self.images, (2, 3), (0, 1)):
            m = machine(image)
            open_error(m)
            m.write32(native.ORIENTATION, orientation)
            m.cpu.mem_write(native.STATE+counter, b'\x04')
            m.write32(native.STATE+8, 4)
            dispatch(m)
            self.assertEqual(m.read32(BROWSER), 0)
            self.assertEqual(m.read32(native.STATE+8), 0)
            self.assertEqual(m.cpu.mem_read(native.STATE+2, 2), bytes(2))
            self.assertEqual(m.get_key(None), 0)

    def test_error_ids_only_and_no_system_event_dismissal(self):
        errors = {0x19, 0x33, 0x34, 0x37, 0x44, 0x45, 0x46, 0x47, 0x54, 0x55, 0x56, 0x57, 0x7f}
        # Includes confirmations, in-progress messages, battery and power warnings.
        for sid in errors | {0x3d, 0x3e, 0x41, 0x42, 0x43, 0x49, 0x4a, 0x72, 0x144}:
            with self.subTest(sid=sid):
                m = machine(self.images[1])
                open_error(m, sid)
                m.queue(0x41000000)
                dispatch(m)
                self.assertEqual(m.read32(BROWSER), NOTICE)
                m.queue(0x40008000)
                dispatch(m)
                self.assertEqual(m.read32(BROWSER), 0 if sid in errors else NOTICE)
                if sid not in errors:
                    self.assertEqual(m.read32(native.RAW), 0x40008000)

    def test_timeout_survives_text_scrolling_and_tick_wrap(self):
        for seconds, duration in ((1, 100), (3, 300), (0, 300), (65535, 300)):
            m = machine(self.images[1])
            start = 0xffffffc0
            m.write32(native.TICKS, start)
            open_error(m, 0x44, seconds)
            for elapsed in (1, duration, duration+1):
                m.write32(native.TICKS, start+elapsed)
                redraw(m, 0)
                self.assertEqual(m.read32(STATE+12), start)
                dispatch(m)
                self.assertEqual(m.read32(BROWSER), NOTICE if elapsed <= duration else 0)
            self.assertEqual(m.events.count(0xe3), 1)
        m = machine(self.images[1])
        open_error(m, 0x3d)
        m.write32(native.TICKS, 40)
        redraw(m, 0)
        self.assertEqual(m.read32(STATE+12), 40)
        redraw(m, 1)
        self.assertEqual(m.read32(BROWSER), 0)

    def test_nested_confirmation_owns_its_input_and_cannot_be_closed_by_timeout(self):
        m = machine(self.images[1])
        open_error(m)
        m.write32(NOTICE, CONFIRM)
        m.write32(CONFIRM+4, NOTICE)
        m.queue(0x40000040)
        m.write32(native.TICKS, 999)
        m.call(m.read32(NOTICE+8))
        self.assertEqual(m.read32(BROWSER), NOTICE)
        self.assertEqual(m.read32(NOTICE), CONFIRM)
        self.assertEqual(m.read32(native.RAW), 0x40000040)
        self.assertEqual(m.events, [0xe2])

    def test_playback_format_error_uses_back_instead_of_retry_on_button(self):
        for image, source in itertools.product(self.images, (10, 1)):
            m = machine(image, 27)
            # Register the playback service with a no-op teardown. Trigger the
            # player's actual unsupported-format handler, then its E3 handler.
            m.write32(0x0300cbf4, 0x03023084)
            m.write32(0x03023094, 0x0306103b)
            m.write32(0x0300c834, (3<<16)|8)
            m.write32(0x0300c834+0xf2, source)
            m.write32(0x030394f4, 0x0303d000)
            m.write32(0x0303d01c, 2)
            m.call(0x0306b9a0, 0x55)
            m.call(m.read32(PLAYBACK+8))
            self.assertEqual(m.read32(PLAYBACK), NOTICE)
            self.assertEqual(m.read32(STATE) >> 16, 0x44)
            self.assertEqual(m.cpu.mem_read(PLAYBACK+0x25, 1), b'\x02')
            self.assertEqual(m.read32(0x0300cbf4), 0x03023084)
            self.assertFalse(m.windows)
            m.queue(0x40000040)
            m.call(m.read32(NOTICE+8))
            self.assertEqual(m.read32(PLAYBACK), 0)
            self.assertEqual(m.cpu.mem_read(PLAYBACK+0x25, 1), b'\x03')
            self.assertEqual(m.call(m.read32(PLAYBACK+8)), 1)
            self.assertEqual({window for window, _ in m.windows}, {9 if source==10 else 2})
            if source==10:
                self.assertEqual(m.read32(m.windows[-1][1]+1)&0xffff,3)
            self.assertEqual(m.read32(0x030394ec), 0)  # no retry increment
            self.assertEqual(m.read32(0x0300cbf4), 0)  # no decoder retry in the background
            self.assertEqual(m.cpu.mem_read(PLAYBACK+0x25, 1), b'\x00')

    def test_conflicting_patch_is_rejected_before_writing(self):
        image = firmware.stock_image()
        image.patch(0, STATUS, bytes(4))
        changes = []
        with self.assertRaisesRegex(ValueError, 'notice layout'):
            install(image, changes)
        self.assertEqual(changes, [])


if __name__ == '__main__':
    unittest.main()
