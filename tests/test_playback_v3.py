"""Combinations of v1.2.0 options and legacy configuration migration."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
import verify_music


def project():
    p=copy.deepcopy(firmware.DEFAULT)
    p.update(configuration=dict(order=[0,1,2,3,4,5],
             bindings=copy.deepcopy(firmware.DEFAULT_BINDINGS),
             menus=[dict(enabled=True,features=[True]*n) for n in (2,10,10,7,9,0)]))
    return p


class Playback(unittest.TestCase):
    def test_candidate_checks_reject_hidden_shuffle_in_either_browser(self):
        p = project()
        stock = firmware.stock_image()
        offset, _ = stock.region(1, 0x0307ae4e)
        for source, module, address, replacement in (
            ('old restore', 1, 0x0307ae4e, stock.d[offset:offset+20]),
            ('Media Library', 33, 0x0308356a, b'\x00\xbf' * 2),
            ('File Browser', 0, 0x030604be, b'\x00\xbf'),
        ):
            with self.subTest(source=source):
                _, image, *_ = firmware.compose(p)
                image.patch(module, address, replacement)
                case = next(t for t in verify_music.tests(native, image, p)
                            if t._testMethodName == 'test_restored_play_mode_controls_first_track_step')
                with self.assertRaises(AssertionError) as failure:
                    case.debug()
                if source != 'old restore':
                    self.assertIn(source, str(failure.exception))

    def test_mode_restore_without_a_shuffle_shortcut(self):
        p = project()
        p['configuration']['menus'][5]['enabled'] = False
        for custom in (False, True):
            p['features'] = dict.fromkeys(p['features'], False)
            p['features']['controls'] = custom
            _, image, changes, *_ = firmware.compose(p)
            self.assertIn('playback_mode_restore', {c['kind'] for c in changes})
            self.assertNotIn('shuffle_route', {c['kind'] for c in changes})
            verify_music.tests(native, image, p).debug()

    def test_unrecognized_playback_restore_is_not_patched(self):
        from playback_v3 import install_playback_mode
        image = firmware.stock_image()
        image.patch(1, 0x0307ae4e, b'\0\0')
        before, changes = bytes(image.d), []
        with self.assertRaisesRegex(ValueError, 'playback mode restore'):
            install_playback_mode(image, changes)
        self.assertEqual(changes, [])
        self.assertEqual(image.d, before)

    def test_shuffle_placement_and_bidirectional_wrap(self):
        for count in range(1,7):
            for position in range(count):
                p=project()
                c=p['configuration']
                c['order'].remove(5)
                c['order'].insert(position,5)
                for i in range(count-1,5):
                    c['menus'][i]['enabled']=False
                _,image,*_=firmware.compose(p)
                m=native.Machine(21,0,image)
                m.write32(0x0300e6f0,0)
                m.queue(0x40000008)  # Left / Previous wraps to the end.
                m.call(0x0307afe8)
                self.assertEqual(m.read32(0x0300e6f0)&65535,count-1)
                m.queue(0x40000004)  # Right / Next returns to the start.
                m.call(0x0307afe8)
                self.assertEqual(m.read32(0x0300e6f0)&65535,0)
                m.write32(0x0300c1c0,14)
                m.write32(0x0300e6f0,position)
                m.call(0x0307ae6e)
                self.assertEqual(m.windows[-1][0],2)
                self.assertEqual(m.read32(m.windows[-1][1]),0x850000)

    def test_double_select_releases_shortcut_and_preserves_user_shuffle(self):
        _,im,*_=firmware.compose(project())
        for jump in (0,1):
            m=native.Machine(27,0,im)
            m.write32(0x0300c1fd,0x10003+4*jump)
            m.cpu.mem_write(0x0300c331,bytes([jump]))
            m.write32(native.LAST_MENU,0x10005)
            for expected in (0,1,2,3):
                for raw in (0x10000040,0x40000040,0x10000040,0x40000040):
                    m.write32(native.TICKS,m.read32(native.TICKS)+2)
                    m.get_key(raw)
                self.assertEqual(m.read32(0x0300c1fd)&0xff00ff,expected+4*jump+(65536 if expected==3 else 0))
                self.assertEqual(m.read32(native.LAST_MENU),5)
                for _ in range(20):
                    m.write32(native.TICKS,m.read32(native.TICKS)+2)
                    m.get_key(0)
            m.load(31)
            m.get_key(None,0x0307d844)
            self.assertEqual(m.read32(0x0300c1fd)&0xff00ff,0x10003+4*jump)

    def test_original_controls_independent_views_and_shuffle(self):
        p=project()
        p['features']=dict.fromkeys(p['features'],False)
        p['configuration']['menus'][2]['features'][9]=False
        _,im,*_=firmware.compose(p)
        for pos,count in ((1,11),(2,10)):
            m=native.Machine(21,0,im)
            m.write32(0x0300e6f0,pos)
            m.call(0x0307ae6e)
            self.assertEqual(m.read32(native.LAST_MENU)&65535,pos)
            m.load(22)
            m.call(0x0307a768,0x03020000)
            self.assertEqual(m.cpu.mem_read(0x0300e898,1)[0],count)

    def test_all_power_combinations(self):
        for mask in range(8):
            p=project()
            p['powerSaving']={k:bool(mask & (1<<i)) for i,k in enumerate(firmware.POWER_OPTIONS)}
            _,im,*_=firmware.compose(p)
            cases=verify_music.tests(native,im,p)
            result=unittest.TestResult()
            cases.run(result)
            self.assertTrue(result.wasSuccessful(),(mask,result.errors,result.failures))

    def test_invalid_inputs(self):
        for key,value in (('shuffleIcon','101'),('shuffleIcon','A'*320),
                          ('powerSaving',{'idleSleep':1}),('powerSaving',{'overclock':True})):
            with self.assertRaises(ValueError):
                firmware.validate_project({**project(),key:value})
        p=project()
        p['configuration']['order'][-1]=4
        with self.assertRaises(ValueError):
            firmware.validate_project(p)
