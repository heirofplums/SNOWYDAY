"""Regression checks for the temporary dark-screen volume panel."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native
import softlock_volume as volume


class ScreenOffVolume(unittest.TestCase):
    def test_volume_overlay_is_absent_unless_selected_and_enabled(self):
        for mode, enabled in (('standard', True), ('wake', True), ('selected', False)):
            with self.subTest(mode=mode, enabled=enabled):
                p = deepcopy(firmware.DEFAULT)
                p['screenSoftlock'].update(mode=mode, volume=enabled)
                stock, image, changes, *_ = firmware.compose(p)
                self.assertFalse(any(c['kind']=='softlock_volume' for c in changes))
                for addr, length in ((volume.MARK, volume.STATE+8-volume.MARK),
                                     (volume.FLUSH_CALL, 4), (volume.POLL_CALL, 4)):
                    off = stock.region(0, addr)[0]
                    self.assertEqual(image.d[off:off+length], stock.d[off:off+length])

    def test_display_lifecycle_with_still_and_animated_savers(self):
        for frames in ([], ['0'*4096], ['0'*4096, '1'*4096]):
            with self.subTest(frames=len(frames)):
                p = deepcopy(firmware.DEFAULT)
                p['screenSoftlock'].update(mode='selected', volume=True)
                if frames:
                    p.update(screensaver=True, screensaverFrames=frames)
                image = firmware.compose(p)[1]
                self.assertIn('PASS', volume.verify(image, native, saver=bool(frames)))

    def test_unexpected_code_or_storage_is_rejected_before_mutation(self):
        for addr in (volume.MARK, volume.FLUSH_CALL, volume.POLL_CALL):
            with self.subTest(addr=addr):
                image = firmware.stock_image()
                image.patch(0, addr, bytes(2))
                before = bytes(image.d)
                with self.assertRaisesRegex(ValueError, 'Unexpected V3 volume popup'):
                    volume.install(image, [dict(kind='power_double')])
                self.assertEqual(image.d, before)
