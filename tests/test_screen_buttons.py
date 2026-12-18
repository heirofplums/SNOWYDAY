"""Run screen assignments through the firmware's real V3 key scanner."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
import saver_runtime
from shutdown_scanner import POWER_HOLD
import verify_configuration
from power_press import SCREEN
from unicorn import UC_HOOK_CODE


def project():
    p = deepcopy(firmware.DEFAULT)
    p['screensaver'] = True
    p['powerPress'].update(menu='SELECT', playback='PLAY / PAUSE', scroll='SELECT', confirm='CONFIRM')
    p['configuration'] = dict(order=list(range(6)), bindings=deepcopy(firmware.DEFAULT_BINDINGS),
                              menus=[dict(enabled=True, features=[True]*n) for n in (2,10,10,7,9,0)])
    return firmware.validate_project(p)


def player(image, saver=True):
    m = native.Machine(27, 0, image)
    m.write32(0x0300c800, 1)
    m.cpu.mem_write(saver_runtime.PREFERENCE, bytes((int(not saver), 0)))
    # A still image may leave a stale frame number when disabled on-device.
    m.write32(saver_runtime.STATE+4, 240)
    brightness = []
    def display(*_):
        brightness.append(len(m.events))
        m.ret()
    m.cpu.hook_add(UC_HOOK_CODE, display, begin=0x0306a3b0, end=0x0306a3b0)
    return m, brightness


def gesture(m, key, kind='press'):
    pulses = [key]*4
    if kind=='double':
        pulses += [0]*3 + pulses
    elif kind=='hold':
        pulses = [key]*105
    for value in [0]+pulses+[0]*24:
        m.tick(value)


class ScreenButtons(unittest.TestCase):
    def test_all_button_bindings_round_trip_and_wheel_is_excluded(self):
        p = project()
        bindings = p['configuration']['bindings']
        for control in ('select','rocker'):
            for row in bindings[control].values():
                row.update(dict.fromkeys(row, SCREEN))
        self.assertEqual(firmware.validate_project(p), p)
        image = firmware.compose(p)[1]
        for case in verify_configuration.tests(native, image, p):
            if case._testMethodName in ('test_assigned_screen_buttons_sleep_and_wake_once',
                                        'test_every_configured_environment_control_and_gesture'):
                case.debug()
        for env in bindings['knob'].values():
            for name in env:
                old = env[name]
                env[name] = SCREEN
                with self.assertRaisesRegex(ValueError, 'gesture'):
                    firmware.validate_project(p)
                env[name] = old

    def test_saver_dismissal_cannot_trigger_a_second_screen_toggle(self):
        p = project()
        bindings = p['configuration']['bindings']
        for key, control, prefix in ((64,'select',''), (4,'rocker','up_'), (8,'rocker','down_')):
            row = bindings[control]['playback']
            for kind in ('press','double','hold'):
                row[prefix+kind] = SCREEN
        image = firmware.compose(p)[1]
        for key in (64,4,8):
            for kind in ('press','double','hold'):
                with self.subTest(key=key, gesture=kind):
                    m, brightness = player(image)
                    gesture(m,key,kind)
                    self.assertEqual(brightness,[0])
                    self.assertEqual(m.read32(saver_runtime.STATE+4),0)
                    self.assertEqual(m.events.count(0x19),1)
                    self.assertNotIn(0x17,m.events)
                    self.assertFalse(m.favorite_saves or m.windows or m.read32(0x0300c178))
                    self.assertFalse(m.read32(0x03004ce4) & (1<<10))
                    gesture(m,key,kind)
                    self.assertEqual(m.events.count(0x17),1)

    def test_volume_adjustment_runs_once_after_brightness_restore(self):
        p = project()
        p['configuration']['bindings']['select']['playback']['press'] = SCREEN
        image = firmware.compose(p)[1]
        for key, event in ((4,0x1d6),(8,0x1d7)):
            for rotated in (True,False):
                m, brightness = player(image)
                m.write32(native.ORIENTATION, int(not rotated))
                gesture(m,key^12 if rotated else key)
                self.assertEqual(brightness,[0])
                self.assertEqual(m.events[-1],event)
                self.assertEqual(m.events.count(event),1)
                self.assertEqual(m.read32(saver_runtime.STATE+4),0)
                self.assertEqual(m.read32(0x0300c800)&255,0)

    def test_display_off_ignores_knob_with_alternate_wake_and_keeps_power(self):
        p = project()
        p['configuration']['bindings']['select']['playback']['press'] = SCREEN
        for compiled in (False,True):
            p['screensaver'] = compiled
            image = firmware.compose(p)[1]
            m, brightness = player(image, False)
            gesture(m,1)
            self.assertFalse(m.events or brightness)
            gesture(m,64)
            self.assertEqual(m.events,[0x19])
            m, _ = player(image, False)
            m.cpu.mem_write(0x0300c010,b'\x01\x00')
            for key in [0]+[1]*POWER_HOLD+[0]*24:
                m.tick(key)
            self.assertEqual(m.read32(0x0300c178),2)
            self.assertNotIn(0x1b7,m.events)
        # Without a screen assignment the knob remains the way to wake.
        m, _ = player(firmware.compose(project())[1],False)
        gesture(m,1)
        self.assertEqual(m.events,[0x19])

    def test_original_controls_retain_settings_but_ignore_screen_assignments(self):
        p = project()
        p['features'] = dict.fromkeys(p['features'],False)
        original = firmware.compose(p)[1]
        p['configuration']['bindings']['select']['playback']['press'] = SCREEN
        self.assertEqual(firmware.validate_project(p),p)
        self.assertEqual(firmware.compose(p)[1].d,original.d)
