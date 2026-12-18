"""Check the generated V3 Screen Saver menu without accessing an actual player."""
import copy
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3
import saver_runtime
import saver_settings
import verify_configuration
import verify_gapless
import verify_uac
from uac_v3 import HEADER, SYSTEM


class SaverSettings(unittest.TestCase):
    def test_wheel_previews_both_lists_without_crossing_preferences(self):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0
        _, image, *_ = firmware.compose(dict(firmware.DEFAULT, screensaver=True))
        for saver in (False, True):
            with self.subTest(saver=saver):
                m = native_v3.Machine(32, 10, image)
                m.settings(SYSTEM, int(saver))
                m.cpu.mem_write(saver_settings.PREFERENCE, b'\x00\x03\x53\x00')
                m.cpu.mem_write(saver_settings.CONFIG+0x17, b'\x01')
                levels = []
                def display(cpu, addr, size, user):
                    levels.append(cpu.reg_read(UC_ARM_REG_R0))
                    m.ret()
                driver = saver_settings.DISPLAY_LEVEL
                m.cpu.hook_add(UC_HOOK_CODE, display, begin=driver, end=driver)
                m.call(0x0307b308, saver_settings.TITLE if saver else 0x124)
                m.cpu.mem_write(0x0300515a+24, struct.pack('<H', 1 if saver else 2))
                m.call(0x0307b308, saver_settings.BRIGHTNESS if saver else 0x130)
                # Real clockwise, counterclockwise, counterclockwise and Back.
                for raw in (0x40004000, 0x40008000, 0x40008000, 0x20000040):
                    m.write32(native_v3.TICKS, m.read32(native_v3.TICKS)+2)
                    m.queue(raw)
                    m.call(0x0307b60c)
                self.assertEqual(levels, [3,4,3,2,1] if saver else [2,1,0,1])
                self.assertEqual(m.cpu.mem_read(saver_settings.CONFIG+0x17,1), b'\x01')
                self.assertEqual(m.cpu.mem_read(saver_settings.PREFERENCE,4), b'\x00\x03\x53\x00')

    def check_menu(self, project):
        project = firmware.validate_project(project)
        _, image, changes, *_ = firmware.compose(project)
        self.assertEqual(saver_settings.PREFERENCE, saver_runtime.PREFERENCE)
        verify_uac.verify(image, project)
        if project['gaplessPlayback']:
            verify_gapless.menu(image, native_v3)
        tests = {test._testMethodName: test for test in
                 verify_configuration.tests(native_v3, image, project)}
        tests['test_settings_checkbox_resources_and_native_descriptor'].debug()
        tests['test_screen_saver_preferences'].debug()
        tests['test_screen_saver_brightness_preview'].debug()
        h = HEADER.unpack_from(image.d, image.lang_text(2, SYSTEM)-HEADER.size)
        return h[8:8+h[7]], changes

    def test_opt_in_does_not_affect_legacy_projects(self):
        old = copy.deepcopy(firmware.DEFAULT)
        old.pop('screensaver')
        old.pop('screensaverBrightness')
        rows, changes = self.check_menu(old)
        self.assertNotIn(saver_settings.TITLE, rows)
        self.assertFalse(any(c['kind'].startswith('saver_settings_') for c in changes))
        for value in (True, 0, 6, 1.5, '1'):
            with self.assertRaisesRegex(ValueError, 'brightness'):
                firmware.validate_project(dict(old, screensaver=True, screensaverBrightness=value))

    def test_all_brightness_levels_and_native_settings_layouts(self):
        for level in range(1, 6):
            with self.subTest(level=level):
                p = dict(copy.deepcopy(firmware.DEFAULT), screensaver=True,
                         screensaverBrightness=level, autoRefresh=True,
                         gaplessPlayback=level != 1, uacInSettings=level >= 3)
                if level in (2, 4):
                    p['features'] = dict.fromkeys(p['features'], False)
                rows, changes = self.check_menu(p)
                self.assertEqual(rows[:3], (0x124, saver_settings.TITLE, 0x136))
                self.assertEqual(0x143 in rows, not p['features']['controls'])
                self.assertTrue(any(c['kind'] == 'saver_settings_restore' for c in changes))

    def test_only_visible_system_option_and_old_feature_indices(self):
        config = dict(bindings=copy.deepcopy(firmware.DEFAULT_BINDINGS),
                      menus=[dict(enabled=True, features=[True]*n) for n in (2, 8, 8, 6, 9)])
        config['menus'][4] = dict(enabled=False, features=[False]*9)
        p = firmware.validate_project(dict(firmware.DEFAULT, screensaver=True, configuration=config))
        self.assertEqual(p['configuration']['menus'][4], dict(enabled=True, features=[False]*9))
        rows, _ = self.check_menu(p)
        self.assertEqual(rows, (saver_settings.TITLE,))

    def test_refuse_incompatible_restore_or_menu_code(self):
        for module, addr in ((1, saver_settings.RESTORE), (32, 0x0307b3aa), (32, 0x0307d0f6),
                             (32, saver_settings.PREVIEW), (32, saver_settings.BRIGHTNESS_LIST),
                             (32, 0x0307b51c), (32, 0x0307b852), (32, 0x0307b8cc), (32, 0x0307b942)):
            with self.subTest(address=addr):
                image = firmware.stock_image()
                image.d[image.region(module, addr)[0]] ^= 1
                with self.assertRaisesRegex(ValueError, 'Unexpected V3 screen saver'):
                    saver_settings.install(image, [], dict(screensaverBrightness=2))


if __name__ == '__main__':
    unittest.main(verbosity=2)
