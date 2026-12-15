"""Run with the two official NANO sources. All firmware changes stay in memory."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import verify_uac


class Charging(unittest.TestCase):
    def project(self, enabled):
        return dict(copy.deepcopy(firmware.DEFAULT), firmwareBase='v3', uacInSettings=enabled)

    def test_legacy_and_switch_validation(self):
        self.assertEqual(firmware.validate_project(firmware.DEFAULT), firmware.DEFAULT)
        for bad in ('false', 1, None):
            with self.assertRaises(ValueError):
                firmware.validate_project(self.project(bad))
        with self.assertRaises(ValueError):
            firmware.validate_project(dict(self.project(True), firmwareBase='v4'))
        a, b = self.project(True), self.project(False)
        self.assertNotEqual(firmware.project_hash(a), firmware.project_hash(b))
        self.assertEqual(firmware.validate_project(a), firmware.validate_project(dict(a,firmwareBase='v2')))
        self.assertNotIn('firmwareBase',firmware.validate_project(a))

    def test_playback_scope_and_menu_sync(self):
        p=self.project(False)
        p['configuration']=dict(menus=[dict(enabled=True,features=[True]*n) for n in (2,8,8,6,9)],
                                bindings=copy.deepcopy(firmware.DEFAULT_BINDINGS))
        for env in ('confirm','scroll','menu'):
            bad=copy.deepcopy(p)
            bad['configuration']['bindings']['select'][env]['press']='ADD TO FAVORITE'
            with self.assertRaisesRegex(ValueError,'gesture'):
                firmware.validate_project(bad)
        self.assertFalse(firmware.validate_project(p)['configuration']['menus'][4]['features'][2])
        p['configuration']['menus'][4]['enabled']=False
        p['configuration']['bindings']['rocker']['playback']['down_double']='NEXT TRACK'
        p['uacInSettings']=True
        c=firmware.validate_project(p)['configuration']
        self.assertTrue(c['menus'][4]['enabled'] and c['menus'][4]['features'][2])
        self.assertEqual(c['bindings']['rocker']['playback']['down_double'],'NEXT TRACK')

    def test_rejects_unrelated_source(self):
        with patch.object(firmware, 'STOCK', Path(__file__)):
            with self.assertRaisesRegex(ValueError, 'V3.0.0'):
                firmware.compose(self.project(True))

    def test_usb_dac_keeps_artwork_and_intro(self):
        p = self.project(False)
        p['assets']['1'] = '0' * 4096
        p['intro'] = {'skip':True}
        source, image, changes, _, _ = firmware.compose(p)
        self.assertNotEqual(image.d, source.d)
        self.assertEqual(firmware.pixels(image,firmware.asset_table(image)[1]),'0'*4096)
        self.assertTrue(changes)
        verify_uac.verify(image, p)

    def test_settings_picker_and_unrelated_bytes(self):
        p = self.project(True)
        stock, image, changes, _, _ = firmware.compose(p)
        verify_uac.verify(image, p)
        image.finalize()
        firmware.audit(stock, image, changes)
        image.d[image.region(21, image.modules[21]['code_exec'])[0]] ^= 1
        image.finalize()
        with self.assertRaisesRegex(ValueError, 'Undeclared'):
            firmware.audit(stock, image, changes)


if __name__ == '__main__':
    unittest.main(verbosity=2)
