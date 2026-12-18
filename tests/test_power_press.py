"""Short power taps in the standard build must never replace the power hold."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
import power_press
import shutdown_scanner as scanner
import verify_configuration


class PowerPress(unittest.TestCase):
    def setUp(self):
        self.project = deepcopy(firmware.DEFAULT)
        self.project['powerPress'].update(menu='SELECT', playback='PLAY / PAUSE',
                                         scroll='BACK', confirm='CONFIRM')

    def test_project_round_trip_and_legacy_defaults(self):
        legacy = deepcopy(self.project)
        del legacy['powerPress']
        restored = firmware.validate_project(legacy)
        self.assertEqual(restored, firmware.DEFAULT)
        self.assertEqual(firmware.validate_project(self.project), self.project)
        self.assertNotEqual(firmware.project_hash(restored), firmware.project_hash(self.project))
        self.assertEqual(firmware.compose(legacy)[1].d, firmware.compose(restored)[1].d)
        self.assertNotIn('power_press', {c['kind'] for c in firmware.compose(restored)[2]})
        self.project['features'] = dict.fromkeys(self.project['features'], False)
        self.assertEqual(firmware.validate_project(self.project)['powerPress'], self.project['powerPress'])
        original = dict(legacy, features=self.project['features'])
        self.assertEqual(firmware.compose(self.project)[1].d, firmware.compose(original)[1].d)

    def test_only_press_actions_are_assignable(self):
        settings = self.project['powerPress']
        for invalid in (None, {}, dict(settings, hold='PLAY / PAUSE'),
                        dict(settings, menu='ADD TO FAVORITE'), dict(settings, playback='POWER OFF'),
                        dict(settings, scroll=['SELECT'])):
            with self.subTest(value=invalid), self.assertRaisesRegex(ValueError, 'power press'):
                firmware.validate_project(dict(self.project, powerPress=invalid))

    def test_short_release_only_and_shared_shutdown_threshold(self):
        stock, image, changes, *_ = firmware.compose(self.project)
        self.assertIn('power_press', {c['kind'] for c in changes})
        self.assertFalse(any(c['kind'].startswith('dual_power') for c in changes))
        offset = stock.region(0, scanner.POLL)[0]
        expected = bytearray(stock.d[offset:offset+scanner.END-scanner.POLL])
        expected[scanner.KNOB_WINDOW-scanner.POLL] = scanner.POWER_HOLD-1
        self.assertEqual(image.d[offset:offset+len(expected)], expected)
        for duration in (1, 2, 5, 19, 20, 28, 51, 52, 60, 155, 156, 180):
            with self.subTest(duration=duration):
                m = native.Machine(27, 0, image)
                m.cpu.mem_write(0x0300c010, b'\x01\x00')  # already paused
                for mask in [0] + [1]*duration:
                    m.tick(mask)
                self.assertFalse(m.events)
                for _ in range(28):
                    m.tick(0)
                self.assertEqual(m.events, [0x1b7] if 2 <= duration < 20 else [])
                self.assertEqual(m.read32(scanner.PENDING), 2 if duration >= scanner.POWER_HOLD else 0)

    def test_original_layout_preserves_factory_scanner(self):
        self.project['features'] = dict.fromkeys(self.project['features'], False)
        stock, image, *_ = firmware.compose(self.project)
        offset = stock.region(0, scanner.POLL)[0]
        end = offset + scanner.END - scanner.POLL
        self.assertEqual(image.d[offset:end], stock.d[offset:end])

    def test_mixed_environments_and_all_dispatch_actions(self):
        for action in ('PLAY / PAUSE', 'NONE', 'REPEAT MODE', 'ADD TO FAVORITE',
                       'SCREEN ON / OFF', 'PREVIOUS TRACK', 'NEXT TRACK', 'VOLUME +',
                       'VOLUME −', 'BACK'):
            with self.subTest(action=action):
                self.project['powerPress']['playback'] = action
                image = firmware.compose(self.project)[1]
                tests = verify_configuration.tests(native, image, self.project)
                next(t for t in tests if t._testMethodName == 'test_power_tap_wake_and_native_shutdown').debug()

    def test_reject_unrecognized_code_space(self):
        import control_configuration
        image = firmware.stock_image()
        image.patch(0, power_press.BASE, bytes(2))
        with self.assertRaisesRegex(ValueError, 'code space'):
            power_press.install(image, self.fail, control_configuration.SOURCE.copy(),
                                self.project['powerPress'])
