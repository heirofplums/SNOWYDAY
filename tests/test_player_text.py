"""V3 player localization, shared labels, and optional menu resources."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import player_text
import verify_uac


def read(image, lang, sid):
    start = image.lang_text(lang, sid)
    return image.d[start:start+200].decode('utf-16-le').split('\0')[0]


class Localization(unittest.TestCase):
    def test_switches_and_chooser_in_both_uac_locations(self):
        for settings in (False, True):
            for gapless in (False, True):
                project = dict(firmware.DEFAULT, uacInSettings=settings, gaplessPlayback=gapless)
                stock, image, changes, *_ = firmware.compose(project)
                verify_uac.check_resources(image, project)
                for lang, locale in enumerate(player_text.LANGUAGES):
                    on, off = read(image,lang,0xf9), read(image,lang,0xf8)
                    self.assertNotEqual(on, off)
                    if locale != 'en':
                        for sid in (0xf9,0xf8,0x75,0x76,0x77,0x78,0x79,0x7a,0x7b,0x74):
                            self.assertNotIn(read(image,lang,sid).casefold(),
                                ('enable','enabled','on','off','disable','disabled',
                                 'mobile mode','computer mode','normal mode','uac charging mode',
                                 'charging mode when setting uac status','charging has been turned off'))
                    self.assertEqual(read(image,lang,0x127),on)
                    for sid in (0xfb,0x126,0x138,0x13f):
                        self.assertEqual(read(image,lang,sid),off)
                    if gapless:
                        self.assertEqual((read(image,lang,0x10f),read(image,lang,0x110)),(on,off))
                    else:
                        for sid in (0x10e,0x10f,0x110):
                            self.assertEqual(read(image,lang,sid),read(stock,lang,sid))
                    self.assertNotEqual(read(image,lang,0x109),read(image,lang,0x10b))
                image.finalize()
                firmware.audit(stock,image,changes)

    def test_specific_language_slots_and_feedback(self):
        _, image, *_ = firmware.compose(dict(firmware.DEFAULT,gaplessPlayback=True,uacInSettings=True))
        self.assertEqual([read(image,4,i) for i in (0x10e,0x10f,0x110)],['갭리스 재생','켜기','끄기'])
        self.assertEqual([read(image,16,i) for i in (0x75,0x79,0x7a,0x7b)],
                         ['Λειτουργία φόρτισης UAC','Κινητό','Υπολογιστής','Κανονική λειτουργία'])
        self.assertEqual([read(image,20,i) for i in (0x79,0x76)],['وضع الهاتف','طاقة البطارية'])
        self.assertEqual(read(image,16,0x5d),'Είδη μουσικής')
        self.assertEqual(read(image,4,0x109),'좌우 밸런스')
        self.assertEqual(read(image,4,0x10b),'게인 조절')
        image.patch_lang(4,0xf8,'Off'.encode('utf-16-le'))
        with self.assertRaisesRegex(ValueError,'ko label'):
            verify_uac.check_resources(image,dict(firmware.DEFAULT,uacInSettings=True))

    def test_only_expected_text_fields_changed(self):
        stock = firmware.stock_image()
        image = firmware.Image(stock.d)
        changes = []
        player_text.apply(image,changes)
        self.assertEqual(len(set(player_text.LANGUAGES)),21)
        for group in (player_text.SWITCHES,player_text.CHARGING,player_text.BROWSER,player_text.AUDIO):
            self.assertEqual(set(group),set(player_text.LANGUAGES))
        for lang in range(21):
            for sid,value in player_text.shared_labels(lang).items():
                self.assertEqual(read(image,lang,sid),value)
                offset = stock.lang_text(lang,sid)
                image.d[offset:offset+200] = stock.d[offset:offset+200]
        self.assertEqual(image.d,stock.d)
