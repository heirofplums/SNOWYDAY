"""Exercise the native main-menu cursor with the project's visible menu order."""
import copy
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
import native_v3 as native


def project_for(order, custom=True):
    p = copy.deepcopy(firmware.DEFAULT)
    if not custom:
        p['features'].update(controls=False, memory=False, hideFavorites=False, volumeDirection=False)
    p['configuration'] = dict(
        order=order + [i for i in range(6) if i not in order],
        menus=[dict(enabled=i in order, features=[True]*count)
               for i, count in enumerate((2,10,10,7,9,0))],
        bindings=copy.deepcopy(firmware.DEFAULT_BINDINGS))
    return p


class HomeTests(unittest.TestCase):
    def check_cursor(self, project, order, first, remember=False):
        project = firmware.validate_project(project)
        self.assertEqual(project['features']['memory'], remember)
        image = firmware.compose(project)[1]
        machine = native.Machine(21, 0, image)
        for previous in [None, *range(len(order))]:
            if previous is not None:
                machine.write32(native.LAST_MENU, previous)
                machine.cpu.mem_write(0x0300e6f0, struct.pack('<H',previous))
            machine.call(0x0307a768)
            machine.call(0x0307afe8)
            index = struct.unpack('<H',machine.cpu.mem_read(0x0300e6f0,2))[0]
            self.assertEqual(order[index], order[previous] if remember and previous is not None else first)
            self.assertEqual(machine.windows, [])
        if 2 in order:
            self.assertEqual(machine.cpu.mem_read(0x0307b032,2), bytes((order.index(2),0x21)))

    def test_every_home_under_both_layouts(self):
        for order in ([0,1,2,3,4], [5,4,0,3,1,2], [4,1,0], [5]):
            for custom in (True, False):
                for home in order:
                    with self.subTest(order=order, custom=custom, home=home):
                        p = project_for(order, custom)
                        p['configuration']['home'] = home
                        p['features']['memory'] = False
                        self.check_cursor(p,order,home)

    def test_memory_keeps_saved_home_for_the_next_boot(self):
        order = [4,5,3,2,1,0]
        for home in (0,5):
            p = project_for(order)
            p['configuration']['home'] = home
            self.check_cursor(p,order,home,remember=True)

    def test_legacy_defaults_and_memory(self):
        for order in ([4,2,0,1,3], [3,0,4]):
            for remember in (True,False):
                p = project_for(order)
                p['features']['memory'] = remember
                self.check_cursor(p,order,2 if 2 in order else order[0],remember)

    def test_reject_invalid_home(self):
        p = project_for([0,1,3])
        for invalid in (2,5,6,-1,'0',True,False,1.0,None,[0,1]):
            with self.subTest(home=invalid), self.assertRaisesRegex(ValueError,'Home'):
                p['configuration']['home'] = invalid
                firmware.validate_project(p)

    def test_home_affects_build_identity(self):
        p = project_for([0,1,2])
        p['features']['memory'] = False
        p['configuration']['home'] = 0
        before = firmware.project_hash(firmware.validate_project(p))
        p['configuration']['home'] = 1
        self.assertNotEqual(before, firmware.project_hash(firmware.validate_project(p)))


if __name__ == '__main__':
    unittest.main()
