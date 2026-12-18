"""Normal editor shutdown assignments, from project validation to physical input."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
import power_press
import server
import shutdown_scanner as scanner
import verify_configuration


def project(key='select', safeguard=True):
    p = deepcopy(firmware.DEFAULT)
    p['configuration'] = dict(bindings=deepcopy(firmware.DEFAULT_BINDINGS),
        menus=[dict(enabled=True, features=[True]*size) for size in (2,10,10,6,9,0)])
    p['powerPress']['playback'] = 'PLAY / PAUSE'
    p['shutdownControl'].update(key=key, safeguard=safeguard)
    p['shutdownControl']['hold'].update(menu='NEXT ITEM', playback='PREVIOUS TRACK',
                                        scroll='SELECT', confirm='BACK')
    return firmware.validate_project(p)


class ShutdownControl(unittest.TestCase):
    def test_legacy_original_and_reassigned_projects(self):
        p = project()
        old = deepcopy(p)
        old.pop('shutdownControl')
        self.assertEqual(firmware.validate_project(old)['shutdownControl'], firmware.DEFAULT['shutdownControl'])
        p['shutdownControl']['key'] = 'knob'
        self.assertEqual(firmware.compose(p)[1].d, firmware.compose(old)[1].d)
        p['features'] = old['features'] = dict.fromkeys(p['features'], False)
        for key in ('select', 'none'):
            p['shutdownControl']['key'] = key
            self.assertEqual(firmware.compose(p)[1].d, firmware.compose(old)[1].d)

    def test_unassigned_draft_can_save_but_never_build_or_upload(self):
        p = project('none')
        self.assertEqual(firmware.validate_project(p), p)
        with self.assertRaisesRegex(ValueError, 'Assign a shutdown button'):
            firmware.compose(p)
        data = json.dumps(p).encode()
        request = Mock(path='/api/build', rfile=BytesIO(data),
                       headers={'Content-Length': str(len(data)), 'X-Snowyday-Token': server.TOKEN})
        with patch.dict(server.JOBS, {}, clear=True), patch.object(server.threading, 'Thread') as builder:
            server.Handler.do_POST(request)
            self.assertEqual(request.reply.call_args.args[1], 400)
            self.assertIn('shutdown button', request.reply.call_args.args[0]['error'])
            self.assertFalse(server.JOBS)
            builder.assert_not_called()
            server.JOBS['stale'] = dict(status='ready', manifest=dict(projectHash=firmware.project_hash(p)))
            with patch.object(server, 'usb_volumes') as usb, self.assertRaisesRegex(ValueError, 'shutdown button'):
                server.upload('stale', 'unused', True, p)
            usb.assert_not_called()

    def test_malformed_or_conflicting_assignments_fail_closed(self):
        p = project()
        control = p['shutdownControl']
        for bad in (None, {}, dict(control, key=None), dict(control, key='wheel'),
                    dict(control, key=['knob','select']), dict(control, safeguard=0),
                    dict(control, key='knob', safeguard=False), dict(control, key='none', safeguard=False),
                    dict(control, hold={}), dict(control, hold=dict(control['hold'], menu='SHUTDOWN'))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                firmware.compose(dict(p, shutdownControl=bad))
        p['configuration']['bindings']['select']['menu']['press'] = 'SHUTDOWN'
        with self.assertRaisesRegex(ValueError, 'gesture'):
            firmware.validate_project(p)

    def test_reserved_hold_cannot_remove_the_only_display_wake_gesture(self):
        for key, control, gesture in (('select','select','hold'), ('left','rocker','down_hold'),
                                      ('right','rocker','up_hold')):
            p = project(key, False)
            row = p['configuration']['bindings'][control]['playback']
            row[gesture] = power_press.SCREEN
            image = firmware.compose(p)[1]
            self.assertEqual(row[gesture], power_press.SCREEN)
            m = native.Machine(27, 0, image)
            m.write32(0x0300c800, 1)
            for button in [0]+[1]*4+[0]*24:
                m.tick(button)
            self.assertEqual(m.events, [0x19])
            p['shutdownControl']['key'] = 'knob'
            p['shutdownControl']['safeguard'] = True
            m = native.Machine(27, 0, firmware.compose(p)[1])
            for button in [0]+[firmware.SHUTDOWN_KEYS[key]]*48+[0]*24:
                m.tick(button)
            self.assertEqual(m.events, [0x17])

    def test_physical_shutdown_in_all_environments_and_display_states(self):
        for key, mask in firmware.SHUTDOWN_KEYS.items():
            p = project(key, False)
            p['screensaver'] = True
            image = firmware.compose(p)[1]
            for env, mod, caller in (('menu',21,None), ('playback',27,None),
                                     ('scroll',32,None), ('confirm',31,0x03058a92)):
                for dark in (0, 1):
                    with self.subTest(key=key, env=env, dark=dark):
                        m = native.Machine(mod, 0, image)
                        m.write32(0x0300c800, dark)
                        for button in [0]+[mask]*scanner.POWER_HOLD+[0]*4:
                            m.physical = button
                            m.write32(native.TICKS, m.read32(native.TICKS)+2)
                            m.call(scanner.POLL)
                            self.assertEqual(m.get_key(None, caller), 0)
                        self.assertEqual(m.read32(scanner.PENDING), 2)
                        self.assertFalse(m.windows or m.favorite_saves)

    def test_knob_hold_dispatch_and_screen_wake(self):
        p = project()
        p['screensaver'] = True
        for action in ('NONE','SCREEN ON / OFF','REPEAT MODE','ADD TO FAVORITE','VOLUME +','BACK'):
            with self.subTest(action=action):
                p['shutdownControl']['hold']['playback'] = action
                image = firmware.compose(p)[1]
                suite = verify_configuration.tests(native, image, p)
                next(t for t in suite if t._testMethodName == 'test_power_tap_wake_and_native_shutdown').debug()
