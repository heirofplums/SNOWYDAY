"""Exercise knob taps through the V3 scanner and the normal editor's input callers."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
import saver_runtime
import shutdown_scanner as scanner
from power_press import SCREEN


CONTEXTS = {'menu': (21, None), 'playback': (27, None), 'scroll': (32, None),
            'confirm': (31, 0x03058a92)}
TAP = [scanner.KNOB] * 4 + [0] * 3
IDLE = [0] * 25
SELECT, BACK, PLAY_PAUSE = 0x40000040, 0x20000040, 0x1b7
DISPLAY = 0x0300c800


def project(key='select'):
    p = deepcopy(firmware.DEFAULT)
    p['powerPress'].update(menu='SELECT', playback='PLAY / PAUSE', scroll='SELECT', confirm='CONFIRM')
    p['powerDouble'] = dict.fromkeys(CONTEXTS, 'BACK')
    p['shutdownControl'].update(key=key, hold=dict.fromkeys(CONTEXTS, 'PREVIOUS TRACK'))
    p['configuration'] = dict(bindings=deepcopy(firmware.DEFAULT_BINDINGS),
        menus=[dict(enabled=True, features=[True]*n) for n in (2,10,10,6,9,0)])
    for row in p['configuration']['bindings']['select'].values():
        row['press'] = SCREEN
    return p


def poll(m, pulses, caller=None):
    results = []
    for mask in pulses:
        m.physical = mask
        m.write32(native.TICKS, m.read32(native.TICKS) + 2)
        m.call(scanner.POLL)
        result = m.get_key(None, caller)
        if result:
            results.append(result)
    return results


class KnobDouble(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.images = {key: firmware.compose(project(key))[1] for key in ('knob', 'select')}

    def test_single_and_double_back_do_not_overlap(self):
        for key, image in self.images.items():
            for env, (mod, caller) in CONTEXTS.items():
                with self.subTest(key=key, env=env):
                    m = native.Machine(mod, 0, image)
                    self.assertEqual(poll(m, [0] + TAP, caller), [])
                    self.assertFalse(m.events or m.windows)
                    result = poll(m, TAP + IDLE, caller)
                    self.assertEqual((result, m.events, m.windows), ([BACK], [], []))
                    self.assertFalse(m.read32(scanner.PENDING) or m.favorite_saves)

                    m = native.Machine(mod, 0, image)
                    result = poll(m, [0] + (TAP + IDLE) * 2, caller)
                    expected = ([], [PLAY_PAUSE] * 2) if env == 'playback' else ([SELECT] * 2, [])
                    self.assertEqual((result, m.events), expected)
                    self.assertFalse(m.windows)

    def test_distinct_double_bindings_and_no_delay_when_unassigned(self):
        p = project()
        p['powerDouble'].update(menu='NEXT ITEM', playback='NONE', scroll='PREVIOUS ITEM',
                                confirm='PREVIOUS OPTION')
        image = firmware.compose(p)[1]
        for env, expected in (('menu', 0x40000004), ('scroll', BACK), ('confirm', 0x40000008)):
            mod, caller = CONTEXTS[env]
            m = native.Machine(mod, 0, image)
            self.assertEqual(poll(m, [0] + TAP * 2 + IDLE, caller), [expected])
            self.assertFalse(m.events or m.windows)
        m = native.Machine(27, 0, image)
        poll(m, [0] + TAP)
        self.assertEqual(m.events, [PLAY_PAUSE])
        poll(m, TAP + IDLE)
        self.assertEqual(m.events, [PLAY_PAUSE, PLAY_PAUSE])

    def test_default_screen_press_waits_for_double_only_in_bound_environment(self):
        p = deepcopy(firmware.DEFAULT)
        p['powerDouble']['scroll'] = 'BACK'
        image = firmware.compose(p)[1]
        m = native.Machine(32, 0, image)
        self.assertEqual(poll(m, [0] + TAP * 2 + IDLE), [BACK])
        self.assertFalse(m.events or m.windows)
        poll(m, TAP + IDLE)
        self.assertEqual(m.events, [0x17])

    def test_a_pending_tap_does_not_cross_into_a_confirmation_dialog(self):
        for image in self.images.values():
            m = native.Machine(32, 0, image)
            self.assertEqual(poll(m, [0] + TAP), [])
            confirm = CONTEXTS['confirm'][1]
            self.assertEqual(poll(m, TAP + IDLE, confirm), [SELECT])
            self.assertFalse(m.events or m.windows)

    def test_normal_hold_and_shutdown_never_emit_tap_or_double(self):
        for key, image in self.images.items():
            m = native.Machine(27, 0, image)
            self.assertEqual(poll(m, [0] + [scanner.KNOB] * scanner.HOLD + IDLE), [])
            self.assertEqual(m.events, [0x1b5] if key == 'select' else [])
            self.assertFalse(m.windows or m.read32(scanner.PENDING))
            controls = [(scanner.KNOB, scanner.POWER_HOLD)]
            if key == 'select':
                controls = [(scanner.SELECT, scanner.POWER_HOLD), (scanner.KNOB, scanner.KNOB_HOLD)]
            for mask, threshold in controls:
                with self.subTest(key=key, mask=mask):
                    m = native.Machine(27, 0, image)
                    m.cpu.mem_write(0x0300c010, b'\x01\x00')  # Already paused.
                    poll(m, [0] + [mask] * (threshold-1))
                    self.assertFalse(m.read32(scanner.PENDING))
                    poll(m, [mask] + IDLE)
                    self.assertEqual(m.read32(scanner.PENDING), 2)
                    self.assertFalse(m.events or m.windows or m.favorite_saves)

    def test_playback_back_on_hold_is_once_even_when_the_second_press_is_held(self):
        for key, safeguard, double in (('select', True, 'REPEAT MODE'), ('left', False, 'NONE'),
                                       ('right', True, 'NONE')):
            p = project(key)
            p['powerDouble'] = dict.fromkeys(CONTEXTS, 'NONE')
            p['powerDouble']['playback'] = double
            p['shutdownControl']['safeguard'] = safeguard
            p['shutdownControl']['hold']['playback'] = 'BACK'
            image = firmware.compose(p)[1]
            with self.subTest(key=key, safeguard=safeguard, double=double):
                m = native.Machine(27, 0, image)
                poll(m, [0] + TAP)
                self.assertEqual(m.events, [] if double != 'NONE' else [PLAY_PAUSE])
                m.events.clear()
                self.assertEqual(poll(m, [1]*(scanner.HOLD-1)), [])
                self.assertEqual(poll(m, [1]), [BACK])
                self.assertEqual(poll(m, [1]*(scanner.KNOB_HOLD-scanner.HOLD-1)), [])
                self.assertFalse(m.read32(scanner.PENDING) or m.events or m.windows)
                self.assertEqual(poll(m, [1] + IDLE), [])
                self.assertEqual(m.read32(scanner.PENDING), 2 if safeguard else 0)
                self.assertEqual(m.events, [PLAY_PAUSE] if safeguard else [])

                # The same knob still defers a different binding outside playback.
                m = native.Machine(32, 0, image)
                self.assertEqual(poll(m, [0] + [1]*(scanner.HOLD+5)), [])
                self.assertFalse(m.events)
                self.assertEqual(poll(m, IDLE), [])
                self.assertEqual(m.events, [0x1b5])

    def test_second_press_held_cancels_the_pending_single(self):
        for key, image in self.images.items():
            threshold = scanner.POWER_HOLD if key == 'knob' else scanner.KNOB_HOLD
            for duration in (scanner.HOLD + 10, threshold):
                with self.subTest(key=key, duration=duration):
                    m = native.Machine(27, 0, image)
                    m.cpu.mem_write(0x0300c010, b'\x01\x00')
                    poll(m, [0] + TAP + [scanner.KNOB] * duration + IDLE)
                    self.assertEqual(m.events, [0x1b5] if key == 'select' and duration < threshold else [])
                    self.assertEqual(m.read32(scanner.PENDING), 2 if duration == threshold else 0)
                    self.assertFalse(m.windows or m.favorite_saves)

    def test_dark_screen_ignores_navigation_and_saver_wakes_without_play_pause(self):
        p = project()
        p['screensaver'] = True
        image = firmware.compose(p)[1]
        for active in (False, True):
            m = native.Machine(27, 0, image)
            m.write32(DISPLAY, 1)
            m.cpu.mem_write(saver_runtime.PREFERENCE, bytes([int(not active)]))
            m.write32(saver_runtime.STATE+4, 240)
            self.assertEqual(poll(m, [0] + TAP * (1 if active else 2) + IDLE), [])
            self.assertEqual(m.events, [0x19] if active else [])
            self.assertFalse(m.windows or m.read32(scanner.PENDING))
            if active:
                self.assertEqual(m.read32(saver_runtime.STATE+4), 0)

    def test_double_screen_toggle_works_in_both_directions(self):
        p = project()
        p['powerDouble']['playback'] = SCREEN
        for alternate in (SCREEN, 'NONE'):
            p['configuration']['bindings']['select']['playback']['press'] = alternate
            image = firmware.compose(p)[1]
            for asleep in (0, 1):
                with self.subTest(alternate=alternate, asleep=asleep):
                    m = native.Machine(27, 0, image)
                    m.write32(DISPLAY, asleep)
                    self.assertEqual(poll(m, [0] + TAP), [])
                    self.assertFalse(m.events)
                    self.assertEqual(poll(m, TAP + IDLE), [])
                    self.assertEqual(m.events, [0x19 if asleep else 0x17])
                    self.assertFalse(m.windows)

    def test_legacy_and_original_layouts_keep_their_controls(self):
        p = project()
        legacy = deepcopy(p)
        legacy.pop('powerDouble')
        self.assertEqual(firmware.validate_project(legacy)['powerDouble'], dict.fromkeys(CONTEXTS, 'NONE'))
        m = native.Machine(27, 0, firmware.compose(legacy)[1])
        poll(m, [0] + TAP)
        self.assertEqual(m.events, [PLAY_PAUSE])
        p['features'] = legacy['features'] = dict.fromkeys(p['features'], False)
        self.assertEqual(firmware.validate_project(p)['powerDouble'], p['powerDouble'])
        self.assertEqual(firmware.compose(p)[1].d, firmware.compose(legacy)[1].d)

    def test_only_valid_double_actions_are_accepted(self):
        p = project()
        actions = p['powerDouble']
        for bad in (None, {}, dict(actions, menu='ADD TO FAVORITE'),
                    dict(actions, playback='SHUTDOWN'), dict(actions, scroll=['BACK'])):
            with self.subTest(actions=bad), self.assertRaises(ValueError):
                firmware.validate_project(dict(p, powerDouble=bad))
        p['powerDouble']['playback'] = 'ADD TO FAVORITE'
        self.assertEqual(firmware.validate_project(p)['powerDouble'], p['powerDouble'])
