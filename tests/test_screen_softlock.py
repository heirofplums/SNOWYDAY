"""Physical V3 gestures and project compatibility with the display asleep."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
from shutdown_scanner import POWER_HOLD, PENDING


def controls(mode='selected', **settings):
    p = deepcopy(firmware.DEFAULT)
    p['screenSoftlock'].update(mode=mode, **settings)
    p['powerPress']['playback'] = 'PLAY / PAUSE'
    p['powerDouble']['playback'] = 'BACK'
    p['configuration'] = dict(bindings=deepcopy(firmware.DEFAULT_BINDINGS),
        menus=[dict(enabled=True, features=[True]*n) for n in (2,10,10,6,9,0)])
    p['configuration']['bindings']['select']['playback']['press'] = 'SCREEN ON / OFF'
    return p


def asleep(image, module=27):
    m = native.Machine(module, 0, image)
    m.write32(0x0300c800, 1)
    m.tick(0)
    return m


def press(m, button, count=4):
    keys = []
    for mask in [button]*count + [0]*25:
        key = m.tick(mask)
        if key:
            keys.append(key)
        if 0x19 in m.events:
            m.write32(0x0300c800, 0)
    return keys


class ScreenSoftlock(unittest.TestCase):
    def test_existing_projects_and_original_layout_are_unchanged(self):
        p = controls('standard')
        legacy = deepcopy(p)
        del legacy['screenSoftlock']
        self.assertEqual(firmware.validate_project(p), firmware.validate_project(legacy))
        self.assertEqual(firmware.compose(p)[1].d, firmware.compose(legacy)[1].d)
        p['features'] = legacy['features'] = dict.fromkeys(p['features'], False)
        p['screenSoftlock']['mode'] = 'selected'
        self.assertEqual(firmware.validate_project(p)['screenSoftlock'], p['screenSoftlock'])
        self.assertEqual(firmware.compose(p)[1].d, firmware.compose(legacy)[1].d)

    def test_invalid_choices_fail_validation(self):
        p = controls()
        for bad in (None, {}, dict(p['screenSoftlock'], mode='all'),
                    dict(p['screenSoftlock'], volume=1), dict(p['screenSoftlock'], unknown=True)):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'Screen Softlock'):
                firmware.validate_project(dict(p, screenSoftlock=bad))

    def test_selection_follows_remapped_actions_and_mirrored_rocker(self):
        p = controls(volume=False, tracks=True)
        p['powerPress']['playback'] = 'VOLUME +'
        row = p['configuration']['bindings']['rocker']['playback']
        row.update(up_press='PLAY / PAUSE', down_press='PREVIOUS TRACK', down_double='NONE')
        image = firmware.compose(p)[1]
        for direction in (0, 1):
            for button, expected in ((1, []), (4, [0x1b7]), (8, [0x1b5]), (64, [0x19])):
                with self.subTest(button=button, direction=direction):
                    m = asleep(image)
                    m.write32(native.ORIENTATION, direction)
                    mask = button ^ 12 if not direction and button in (4,8) else button
                    self.assertEqual(press(m, mask), [])
                    self.assertEqual(m.events, expected)
                    self.assertFalse(m.windows or m.favorite_saves)

    def test_wake_consumes_press_repeats_and_release_then_rearms(self):
        image = firmware.compose(controls('wake'))[1]
        for button in (1, 4, 8, 64):
            with self.subTest(button=button):
                m = asleep(image)
                self.assertEqual(press(m, button, 90), [])
                self.assertEqual(m.events, [0x19])
                self.assertFalse(m.read32(0x03004ce4) & 0x400)
                self.assertFalse(m.read32(PENDING) or m.windows or m.favorite_saves)
                self.assertEqual(press(m, 1), [])
                self.assertEqual(m.events, [0x19,0x1b7])

    def test_hidden_navigation_never_opens_home_or_executes_a_double_click(self):
        for mode in ('selected', 'wake'):
            p = controls(mode)
            p['configuration']['bindings']['select']['playback']['press'] = 'NONE'
            p['configuration']['bindings']['rocker']['playback']['down_double'] = 'SCREEN ON / OFF'
            image = firmware.compose(p)[1]
            m = asleep(image)
            self.assertEqual(press(m, 64, 90), [])
            self.assertFalse(m.read32(0x03004ce4) & 0x400)
            self.assertEqual(m.events, [0x19] if mode == 'wake' else [])
            if mode == 'selected':
                self.assertFalse(any(m.tick(key) for key in ([1]*4+[0]*3)*2+[0]*25))
                self.assertFalse(m.events or m.windows or m.favorite_saves)
                for key in ([8]*4+[0]*3)*2+[0]*25:
                    m.tick(key)
                self.assertEqual(m.events, [0x19])

    def test_shutdown_and_last_resort_wake_remain_available(self):
        for mode in ('selected','wake'):
            p = controls(mode)
            p['configuration']['bindings']['select']['playback']['press'] = 'NONE'
            p['shutdownControl']['key'] = 'select'
            image = firmware.compose(p)[1]
            m = asleep(image)
            self.assertEqual(press(m, 1), [])
            self.assertEqual(m.events, [0x19])
            m = asleep(image)
            self.assertEqual(press(m, 64, POWER_HOLD), [])
            self.assertEqual(m.read32(PENDING), 2)
            self.assertEqual(m.events, ([0x19] if mode == 'wake' else []) + [0x1b7])
