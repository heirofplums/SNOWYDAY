"""Screensaver project, artwork and animation storage integration."""
import copy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import boot
import external_boot
import native_v3
import saver_runtime
import screensaver
import server
import verify_configuration


class ScreensaverProjects(unittest.TestCase):
    def test_existing_project_and_disabled_custom_art(self):
        legacy = copy.deepcopy(firmware.DEFAULT)
        del legacy['screensaver'], legacy['screensaverBrightness']
        p = firmware.validate_project(legacy)
        self.assertFalse(p['screensaver'])
        self.assertEqual(p['screensaverBrightness'], 3)
        self.assertNotIn('screensaverFrames', p)
        p.update(screensaverFrames=['01' * 2048], screensaverBrightness=1,
                 animationFps={'screensaver':23.98},
                 animationPresets={'screensaver':{'effect':'Wipe down', 'frames':17}})
        with tempfile.TemporaryDirectory() as folder, patch.object(server, 'DATA', Path(folder)):
            server.save_project(p)
            self.assertEqual(server.saved_project(), p)
        self.assertEqual(firmware.compose(legacy)[1].d, firmware.compose(p)[1].d)

    def test_default_animation_with_original_boot(self):
        p = firmware.validate_project(dict(firmware.DEFAULT, screensaver=True))
        frames = screensaver.frames_for(p)
        self.assertEqual(screensaver.DEFAULT_FPS, 20)
        self.assertEqual(len(frames), 84)
        self.assertTrue(all(len(f) == 4096 for f in frames))
        # Hash of all saved pixels in playback order, including blank frames and holds.
        self.assertEqual(hashlib.sha256(''.join(frames).encode('ascii')).hexdigest(),
                         '7dcc80607c3d61a45f433ab9c436615ee8a95c9a1db4a3e2f93e6724a9a977f7')
        stock, image, changes, *_ = firmware.compose(p)
        self.assertFalse(firmware.streams_boot(changes))
        image.finalize()
        firmware.audit(stock, image, changes)
        self.assertIn('84 frames', saver_runtime.verify(image, p, native_v3))
        # Stock must stop at 239. ID 240 is now a screensaver frame.
        suite = verify_configuration.tests(native_v3, image, p)
        for case in suite:
            if case._testMethodName in ('test_boot_frames_skip_key_and_knob',
                                        'test_animation_pixels_reach_the_native_framebuffer'):
                case.debug()

    def test_invalid_preferences_and_empty_timeline(self):
        for key, value in [('screensaver', 1), ('screensaverBrightness', True),
                           ('screensaverBrightness', 0), ('screensaverBrightness', 6),
                           ('animationFps', {'screensaver':61}), ('screensaverFrames', ['0']),
                           ('screensaverFrames', ['2'*4096]), ('screensaverFrames', '1'*4096)]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                firmware.validate_project({**firmware.DEFAULT, key:value})
        p = firmware.validate_project(dict(firmware.DEFAULT, screensaver=True, screensaverFrames=[]))
        self.assertEqual(p['screensaverFrames'], [])
        with self.assertRaisesRegex(ValueError, 'Add a screensaver frame'):
            firmware.compose(p)

    def test_storage_fallback_keeps_saver_and_shutdown(self):
        frames = [format(n, '04096b') for n in range(512)]
        p = firmware.validate_project(dict(firmware.DEFAULT, screensaver=True,
            intro={'replace':True, 'frames':frames}, shutdownFrames=['1'*4096,'0'*4096],
            screensaverFrames=['01'*2048,'10'*2048]))
        stock, image, changes, *_ = firmware.compose(p)
        self.assertTrue(firmware.streams_boot(changes))
        self.assertEqual(external_boot.frames_for(p), frames)
        image.finalize()
        firmware.audit(stock, image, changes)
        embedded = external_boot.effective_project(p)
        self.assertIn('2 frames', saver_runtime.verify(image, embedded, native_v3))
        with self.assertRaisesRegex(boot.AnimationCapacityError, 'Screensaver and shutdown'):
            firmware.compose(dict(p, screensaverFrames=frames))
