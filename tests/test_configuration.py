"""Execute configured native menus, including wrap, selection and language trees."""
import copy
import itertools
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import firmware
from configuration import apply_menus, apply_library, apply_browser, SETTINGS, ICON_ADDRESSES
from build_controls_v8 import build
sys.path[:0] = [str(firmware.REPO), str(firmware.REPO/'tests')]
sys.argv = [sys.argv[0], str(firmware.STOCK)]
import controls_v8_test as native
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1


def configured(order=None, disabled=(), settings=None):
    project = copy.deepcopy(firmware.DEFAULT)
    project['configuration'] = dict(
        order=order or list(range(5)), bindings=copy.deepcopy(firmware.DEFAULT_BINDINGS),
        menus=[dict(enabled=i not in disabled, features=[True]*n)
               for i,n in enumerate((2,8,8,6,9))])
    for menu, flags in (settings or {}).items():
        project['configuration']['menus'][menu]['features'] = flags
    stock, image, changes, _, _ = build(firmware.STOCK)
    apply_menus(stock, image, project, changes)
    apply_library(stock, image, project, changes)
    apply_browser(stock, image, project, changes)
    return image, project


class ConfigurationTests(unittest.TestCase):
    def test_all_action_values_in_all_control_gestures(self):
        from control_configuration import apply_controls
        from verify_configuration import tests
        for action in firmware.BEHAVIOR_OPTIONS:
            image,project=configured()
            for environments in project['configuration']['bindings'].values():
                for assignments in environments.values():
                    for gesture in assignments:assignments[gesture]=action
            apply_controls(firmware.stock_image(),image,project,[],native.CALLERS)
            cases=tests(native,image,project)
            for case in cases:
                if case._testMethodName=='test_every_configured_environment_control_and_gesture':
                    result=unittest.TestResult();case.run(result)
                    self.assertTrue(result.wasSuccessful(),(action,result.errors,result.failures))

    def test_physical_double_taps_and_holds_on_all_three_buttons(self):
        from control_configuration import apply_controls
        for physical,control,prefix in ((0x40,'select',''),(4,'rocker','up_'),(8,'rocker','down_')):
            image,project=configured()
            for env in project['configuration']['bindings'][control].values():
                env[prefix+'press']='NEXT TRACK'
                env[prefix+'double']='PLAY / PAUSE'
                env[prefix+'hold']='NONE'
            apply_controls(firmware.stock_image(),image,project,[],native.CALLERS)
            m=native.Machine(27,0,image=image)
            for key in [0]+[physical]*5+[0]*3+[physical]*5+[0]*30:m.tick(key)
            self.assertEqual(m.events.count(0x1b7),1,(physical,m.events))
            self.assertNotIn(0x1b6,m.events)
            m=native.Machine(27,0,image=image)
            for key in [0]+[physical]*50+[0]*30:m.tick(key)
            self.assertFalse(set(m.events)&{0x1b5,0x1b6,0x1b7})

    def test_independent_library_lists_dispatch_and_restore_every_checkbox(self):
        original=[0,1,3,4,5,10,14,6]
        for context in (1,2):
            for hidden in range(8):
                flags=[i!=hidden for i in range(8)]
                image,_=configured(settings={context:flags})
                for entry in (1,2):
                    types=[v for i,v in enumerate(original) if entry!=context or i!=hidden]
                    m=native.Machine(22,1,image=image)
                    m.write32(native.LAST_MENU,entry)
                    m.cpu.mem_write(0x03020000,b'\0\0')
                    m.call(0x0307a5f4,r0=0x03020000)
                    self.assertEqual(bytes(m.cpu.mem_read(0x0300e7a8,1)),bytes([len(types)]))
                    actual=[struct.unpack('<3H',m.cpu.mem_read(0x0300e5b4+6*i,6))[2] for i in range(len(types))]
                    self.assertEqual(actual,types)
                    routes=[]
                    def route(cpu,a,s,u):routes.append(cpu.reg_read(UC_ARM_REG_R0));m.ret()
                    m.cpu.hook_add(UC_HOOK_CODE,route,begin=0x0307a768,end=0x0307a768)
                    for index,kind in enumerate(types):
                        self.assertEqual(m.call(0x0307a6b2,r0=kind),index)
                        m.queue(0x40000040);m.call(0x0307b16c)
                        self.assertEqual(routes[-1],kind)
                        m.queue(0x40004000);m.call(0x0307b16c)
                    self.assertEqual(bytes(m.cpu.mem_read(0x0300e7ad,1)),b'\0')
                    # Repeat initialization cannot compact an already compacted table incorrectly.
                    m.call(0x0307a5f4,r0=0x03020000)
                    self.assertEqual([struct.unpack('<3H',m.cpu.mem_read(0x0300e5b4+6*i,6))[2] for i in range(len(types))],types)

    def test_carousel_wrap_for_every_nonempty_menu_subset(self):
        for mask in range(1, 32):
            order = [4,2,0,3,1]
            visible = [i for i in order if mask & (1<<i)]
            image,_ = configured(order, [i for i in range(5) if not mask & (1<<i)])
            m = native.Machine(21,0,image=image)
            m.cpu.mem_write(0x0300e600, b'\0\0')
            for index in range(len(visible)):
                self.assertEqual(bytes(m.cpu.mem_read(0x0300e600,2)),struct.pack('<H',index))
                m.queue(0x40000004);m.call(0x0307ae74)
            self.assertEqual(bytes(m.cpu.mem_read(0x0300e600,2)),b'\0\0')
            m.queue(0x40000008);m.call(0x0307ae74)
            self.assertEqual(bytes(m.cpu.mem_read(0x0300e600,2)),struct.pack('<H',len(visible)-1))

    def test_reordered_select_dispatch_matches_original_menu(self):
        baseline,_ = configured()
        def route(image,index):
            m=native.Machine(21,0,image=image)
            m.cpu.mem_write(0x0300e600,struct.pack('<H',index))
            m.call(0x0307acfa)
            return m.windows
        expected=[route(baseline,i) for i in range(5)]
        for order in ((4,3,2,1,0),(2,0,4,1,3)):
            image,_=configured(list(order))
            for index,identity in enumerate(order):
                self.assertEqual(route(image,index),expected[identity])

    def test_settings_each_checkbox_changes_native_children_in_all_languages(self):
        for menu,(parent,ids) in SETTINGS.items():
            for hidden in range(len(ids)):
                flags=[i!=hidden for i in range(len(ids))]
                image,_=configured(settings={menu:flags})
                children=[sid for sid,on in zip(ids,flags) if on]
                for lang in range(21):
                    off=image.lang_text(lang,parent)-58
                    header=struct.unpack_from('<29H',image.d,off)
                    self.assertEqual(header[3],children[0])
                    self.assertEqual(header[7],len(children))
                    self.assertEqual(list(header[8:8+len(children)]),children)
                    for index,sid in enumerate(children):
                        h=struct.unpack_from('<29H',image.d,image.lang_text(lang,sid)-58)
                        self.assertEqual(h[2],index)
                        self.assertEqual(h[4:6],(children[index-1] if index else 0xffff,
                            children[index+1] if index+1<len(children) else 0xffff))
                # Native descriptor load and scrolling, not just resource bytes.
                m=native.Machine(32,10,image=image);m.settings(parent,0)
                for index in range(1,len(children)):
                    m.queue(0x40004000);m.call(0x0307b4a4)
                    self.assertEqual(bytes(m.cpu.mem_read(0x03005122,2)),struct.pack('<H',index))


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
