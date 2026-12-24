"""Compare full native images with the V3 Python reference at the same update date."""
from copy import deepcopy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import firmware
import native_engine


DATE = '20261230'
SCREEN = 'SCREEN ON / OFF'


def configured():
    p = deepcopy(firmware.DEFAULT)
    p['configuration'] = {
        'bindings': deepcopy(firmware.DEFAULT_BINDINGS),
        'menus': [dict(enabled=bool(n), features=[True]*n) for n in (2, 10, 10, 6, 9, 0)],
    }
    return p


class NativeControls(unittest.TestCase):
    def compare(self, settings):
        project = firmware.validate_project(settings)
        image = firmware.compose(project)[1]
        image.set_date(DATE)
        image.finalize()
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            result = native_engine.compile_project(project, directory, DATE)
            actual = (directory / 'candidate.bin').read_bytes()
            self.assertFalse((directory / 'SNOWBOOT.BIN').exists())
        self.assertEqual(len(actual), len(image.d))
        if actual != image.d:
            pos = next(i for i, (a, b) in enumerate(zip(actual, image.d)) if a != b)
            self.fail(f'First difference at {pos:#x}: native {actual[pos:pos+12].hex()}, '
                      f'reference {image.d[pos:pos+12].hex()}')
        self.assertEqual(result['sha256'], hashlib.sha256(image.d).hexdigest())
        self.assertEqual(result['crc'], f'{image.crc_stored():08x}')
        self.assertEqual((result['frames'], result['bootSha256']), (0, ''))

    def test_default(self):
        self.compare(firmware.DEFAULT)

    def test_original_layout_ignores_custom_assignments(self):
        p = configured()
        p['features'].update(controls=False, memory=False, hideFavorites=False, volumeDirection=False)
        p['powerPress']['playback'] = 'PLAY / PAUSE'
        p['shutdownControl']['key'] = 'select'
        p['screenSoftlock']['mode'] = 'wake'
        self.compare(p)

    def test_navigation_fallback_repeat_volume_limit_and_dac(self):
        p = configured()
        p['uacInSettings'] = True
        p['features']['memory'] = False
        p['configuration']['home'] = 1
        b = p['configuration']['bindings']
        b['select']['playback'].update(press='DEFAULT', double='ADD TO FAVORITE')
        b['rocker']['scroll'].update(up_press='NEXT ITEM', down_press='PREVIOUS ITEM',
                                    up_hold='NONE', down_hold='DEFAULT')
        b['rocker']['confirm'].update(up_press='NEXT OPTION', up_hold='NONE',
                                     down_hold='PREVIOUS OPTION')
        b['rocker']['playback']['down_double'] = 'DEFAULT'
        b['knob']['scroll'].update(counterclockwise='DECREASE', clockwise='NEXT OPTION')
        self.compare(p)

    def test_screen_action_without_knob_remap(self):
        p = configured()
        p['screensaver'] = True
        p['configuration']['bindings']['select']['menu']['hold'] = SCREEN
        self.compare(p)

    def test_knob_tap_fallback_wake(self):
        p = configured()
        p['powerPress'].update(menu='SELECT', playback='PLAY / PAUSE', scroll='NEXT ITEM')
        self.compare(p)

    def test_knob_tap_with_another_wake_gesture(self):
        p = configured()
        p['powerPress'].update(playback='PLAY / PAUSE', confirm='CONFIRM')
        p['configuration']['bindings']['rocker']['playback']['up_double'] = SCREEN
        self.compare(p)

    def test_knob_hold_and_reserved_select_hold(self):
        p = configured()
        p['shutdownControl']['key'] = 'select'
        p['shutdownControl']['hold'].update(playback=SCREEN, scroll='PREVIOUS ITEM')
        p['powerPress']['playback'] = 'PLAY / PAUSE'
        p['configuration']['bindings']['select']['menu']['hold'] = SCREEN
        self.compare(p)

    def test_playback_back_without_explicit_double_tap(self):
        p = configured()
        p['shutdownControl'].update(key='left', safeguard=False)
        p['shutdownControl']['hold']['playback'] = 'BACK'
        p['configuration']['bindings']['rocker']['scroll']['down_press'] = 'SELECT'
        self.compare(p)

    def test_knob_double_with_shuffle_and_no_memory(self):
        p = configured()
        p['powerDouble'].update(menu='NEXT ITEM', playback='REPEAT MODE', scroll='PREVIOUS ITEM')
        p['configuration']['menus'][5]['enabled'] = True
        p['configuration']['order'] = [1, 5, 0, 2, 3, 4]
        p['configuration']['home'] = 5
        p['features'].update(memory=False, volumeDirection=False)
        self.compare(p)

    def test_selected_actions_with_volume_popup(self):
        p = configured()
        p['shutdownControl']['key'] = 'right'
        p['powerPress']['playback'] = 'PLAY / PAUSE'
        p['powerDouble']['playback'] = SCREEN
        p['screensaver'] = True
        p['screenSoftlock'].update(mode='selected', volume=True, playPause=True, tracks=True)
        self.compare(p)

    def test_wake_on_input_with_screensaver(self):
        p = configured()
        p['screenSoftlock']['mode'] = 'wake'
        p['screensaver'] = True
        p['screensaverFrames'] = ['01' * 2048]
        self.compare(p)

    def test_missing_shutdown_control_cannot_emit_image(self):
        p = configured()
        p['shutdownControl']['key'] = 'none'
        project = firmware.validate_project(p)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with self.assertRaisesRegex(ValueError, '(?i)shutdown'):
                native_engine.compile_project(project, directory, DATE)
            self.assertFalse((directory / 'candidate.bin').exists())


if __name__ == '__main__':
    unittest.main()
