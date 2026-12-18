"""Execute configured native menus, including wrap, selection and language trees."""
import copy
import itertools
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
from configuration import SETTINGS
import native_v3 as native
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R9


def configured(order=None, disabled=(), settings=None):
    project = copy.deepcopy(firmware.DEFAULT)
    project['configuration'] = dict(
        order=order or list(range(5)), bindings=copy.deepcopy(firmware.DEFAULT_BINDINGS),
        menus=[dict(enabled=i not in disabled, features=[True]*n)
               for i,n in enumerate((2,8,8,6,9))])
    for menu, flags in (settings or {}).items():
        project['configuration']['menus'][menu]['features'] = flags
    project['gaplessPlayback'] = 3 in (settings or {}) and len(settings[3])==7 and settings[3][6]
    project['uacInSettings'] = 4 in (settings or {}) and settings[4][2]
    project=firmware.validate_project(project)
    _, image, _, _, _ = firmware.compose(project)
    return image, project


def directions():
    # Knob at left: physical bit 4 is the right (+) end, bit 8 the left (−).
    # Offsets 3 and 2 are the two hardware dial counters before rotation.
    for normal, (key, counter, step) in itertools.product((1, 0), ((4, 3, 1), (8, 2, -1))):
        yield normal, key, counter, step if normal else -step


def poll_button(m, consumer, physical):
    """Poll the physical input and then run the screen's own event handler."""
    m.write32(native.TICKS, m.read32(native.TICKS)+2)
    m.physical = physical
    m.call(0x0306772a)
    m.call(consumer)


def press(m, consumer, key, polls=5, cursor=None):
    path = []
    for physical in [0] + [key]*polls + [0]*24:
        poll_button(m,consumer,physical)
        if cursor is not None:
            value = m.read32(cursor) & 0xffff
            if not path or path[-1] != value:
                path.append(value)
    return path


def turn(m, consumer, counter):
    m.cpu.mem_write(native.STATE+counter, b'\x01')
    m.write32(native.STATE+8, 1)
    m.call(consumer)


class ConfigurationTests(unittest.TestCase):
    def test_all_action_values_in_all_control_gestures(self):
        from verify_configuration import tests
        for action in firmware.BEHAVIOR_OPTIONS | {'ADD TO FAVORITE'}:
            image,project=configured()
            for environments in project['configuration']['bindings'].values():
                for name,assignments in environments.items():
                    if name!='playback' and action=='ADD TO FAVORITE':continue
                    for gesture in assignments:assignments[gesture]=action
            _,image,_,_,_=firmware.compose(project)
            cases=tests(native,image,project)
            for case in cases:
                if case._testMethodName=='test_every_configured_environment_control_and_gesture':
                    result=unittest.TestResult();case.run(result)
                    self.assertTrue(result.wasSuccessful(),(action,result.errors,result.failures))

    def test_physical_double_taps_and_holds_on_all_three_buttons(self):
        for physical,control,prefix in ((0x40,'select',''),(4,'rocker','up_'),(8,'rocker','down_')):
            image,project=configured()
            for env in project['configuration']['bindings'][control].values():
                env[prefix+'press']='NEXT TRACK'
                env[prefix+'double']='PLAY / PAUSE'
                env[prefix+'hold']='NONE'
            _,image,_,_,_=firmware.compose(project)
            m=native.Machine(27,0,image=image)
            for key in [0]+[physical]*5+[0]*3+[physical]*5+[0]*30:m.tick(key)
            self.assertEqual(m.events.count(0x1b7),1,(physical,m.events))
            self.assertNotIn(0x1b6,m.events)
            m=native.Machine(27,0,image=image)
            for key in [0]+[physical]*50+[0]*30:m.tick(key)
            self.assertFalse(set(m.events)&{0x1b5,0x1b6,0x1b7})

    def test_rotation_mirrors_physical_bindings_in_every_environment(self):
        image,project=configured()
        def play(image,mod,caller,orientation,keys):
            machine=native.Machine(mod,0,image=image)
            machine.write32(native.ORIENTATION,orientation)
            machine.cpu.mem_write(0x0300c868,struct.pack('<II',12345,4567))
            results=[]
            for key in keys:
                machine.physical=key
                machine.write32(native.TICKS,machine.read32(native.TICKS)+2)
                machine.call(0x0306772a)
                results.append(machine.get_key(None,caller))
            return results,machine.events,machine.windows,machine.favorite_saves
        for key,event in ((4,0x1d6),(8,0x1d7)):
            for normal in (0,1):
                pressed=key if normal else key^12
                self.assertIn(event,play(image,27,None,normal,[0]+[pressed]*5+[0]*30)[1])
        for env in project['configuration']['bindings']['rocker'].values():
            env.update(up_press='VOLUME +',down_press='VOLUME −',
                       up_double='PREVIOUS TRACK',down_double='NEXT TRACK',
                       up_hold='PREVIOUS ITEM',down_hold='NEXT ITEM')
        image=firmware.compose(project)[1]
        for mod,caller in ((21,None),(27,None),(32,None),(31,0x03058a92)):
            for key in (4,8,64):
                for pulses in ([1]*5,[1]*5+[0]*3+[1]*5,[1]*50):
                    with self.subTest(mod=mod,key=key,pulses=len(pulses)):
                        other=key^12 if key in (4,8) else key
                        trace=lambda k:[0]+[k*p for p in pulses]+[0]*30
                        self.assertEqual(play(image,mod,caller,0,trace(key)),
                                         play(image,mod,caller,1,trace(other)))

    def test_physical_rocker_moves_main_menu_browser_and_settings(self):
        image,_ = configured()
        for normal,key,_,step in directions():
            with self.subTest(normal=normal, key=key):
                m = native.Machine(21,0,image)
                m.write32(native.ORIENTATION,normal)
                m.call(0x0307a768)
                self.assertEqual(press(m,0x0307afe8,key,cursor=0x0300e6f0), [2,2+step])

                m = native.Machine(31,0,image)
                m.write32(native.ORIENTATION,normal)
                m.write32(0x030103cc,1)  # Browser root, five entries with the third selected.
                m.write32(0x03004e94,5)
                m.write32(0x0300507a,2)
                self.assertEqual(press(m,0x0307da58,key,cursor=0x0300507a), [2,2+step])

                m = native.Machine(32,0,image)
                m.write32(native.ORIENTATION,normal)
                m.settings(0x123,2)
                self.assertEqual(press(m,0x0307b60c,key,cursor=0x0300515a), [2,2+step])

    def test_scroll_item_actions_enter_and_leave_exactly_one_settings_level(self):
        _,project = configured()
        rocker = project['configuration']['bindings']['rocker']
        rocker['menu'].update(up_press='NEXT ITEM', down_press='PREVIOUS ITEM')
        for hold,swapped,legacy in itertools.product(('DEFAULT','NONE'), (False,True), (False,True)):
            forward,back = ('NEXT ITEM','PREVIOUS ITEM') if legacy else ('SELECT','BACK')
            if swapped:
                forward,back=back,forward
            rocker['scroll'].update(up_press=forward, down_press=back, up_hold=hold, down_hold=hold)
            image = firmware.compose(project)[1]
            for normal,polls in itertools.product((1,0), (5,45)):
                with self.subTest(normal=normal, polls=polls, hold=hold, swapped=swapped, legacy=legacy):
                    right,left = (4,8) if normal else (8,4)
                    enter,leave = (left,right) if swapped else (right,left)
                    m = native.Machine(32,0,image)
                    m.write32(native.ORIENTATION,normal)
                    m.settings(0x123,0)  # System Settings → Screen Settings.
                    depth,child_cursor = 0x0300e90c,0x03005172
                    self.assertEqual(press(m,0x0307b60c,enter,polls,depth), [0,1])
                    self.assertEqual(m.read32(child_cursor)&0xffff, 0)
                    turn(m,0x0307b60c,3 if normal else 2)
                    self.assertEqual(m.read32(child_cursor)&0xffff, 1)
                    self.assertEqual(press(m,0x0307b60c,leave,polls,depth), [1,0])
                    self.assertEqual(m.read32(0x0300515a)&0xffff, 0)
                    self.assertEqual(m.windows, [])  # No extra back event to the main menu.

                    # The same action names still scroll the main carousel.
                    m = native.Machine(21,0,image)
                    m.write32(native.ORIENTATION,normal)
                    m.call(0x0307a768)
                    self.assertEqual(press(m,0x0307afe8,right,cursor=0x0300e6f0), [2,3])
                    self.assertEqual(press(m,0x0307afe8,left,cursor=0x0300e6f0), [3,2])

    def test_held_back_does_not_scroll_after_return_to_main(self):
        _,project = configured()
        project['configuration']['bindings']['rocker']['scroll']['down_press'] = 'BACK'
        image = firmware.compose(project)[1]
        for normal,back in ((1,8),(0,4)):
            with self.subTest(normal=normal):
                m = native.Machine(32,0,image)
                m.write32(native.ORIENTATION,normal)
                m.settings(0x123,0)
                for key in [0]+[back]*45:
                    poll_button(m,0x0307b60c,key)
                    if m.windows:
                        break
                self.assertEqual([target for target,_ in m.windows], [0])
                # Switch overlays on the same machine while the key is still down.
                m.load(21)
                m.call(0x0307a768)
                for key in [back]*45+[0]*24:
                    poll_button(m,0x0307afe8,key)
                    self.assertEqual(m.read32(0x0300e6f0)&0xffff, 2)
                # Also handle a queued release arriving after the screen switch.
                m.queue(0x40000000|back)
                m.call(0x0307afe8)
                self.assertEqual(m.read32(0x0300e6f0)&0xffff, 2)
                self.assertEqual(press(m,0x0307afe8,back,cursor=0x0300e6f0), [2,1])

    def test_navigation_hold_none_steps_once_and_default_repeats(self):
        _,project = configured()
        scroll = project['configuration']['bindings']['rocker']['scroll']
        for hold,steps in (('NONE',1),('DEFAULT',4)):
            scroll.update(up_press='NEXT OPTION', down_press='PREVIOUS OPTION',
                          up_hold=hold, down_hold=hold)
            image = firmware.compose(project)[1]
            for normal,key,_,step in directions():
                with self.subTest(normal=normal, key=key, hold=hold):
                    m = native.Machine(32,0,image)
                    m.write32(native.ORIENTATION,normal)
                    m.settings(0x123,3)
                    self.assertEqual(press(m,0x0307b60c,key,cursor=0x0300515a), [3,3+step])
                    m.settings(0x123,3)
                    # A 45-poll hold produces a hold and three repeat pulses.
                    path = press(m,0x0307b60c,key,polls=45,cursor=0x0300515a)
                    self.assertEqual(path, [(3+i*step)%8 for i in range(steps+1)])

    def test_yes_no_hold_changes_choice_once_and_waits_for_select(self):
        image,_ = configured()
        for normal,key,_,_ in directions():
            with self.subTest(normal=normal, key=key):
                m = native.Machine(31,0,image)
                m.write32(native.ORIENTATION,normal)
                path = press(m,0x03058a8c,key,polls=45,cursor=0x0300be40)
                self.assertEqual(path, [0,1])
                self.assertEqual(m.events, [0xde])
                press(m,0x03058a8c,0x40)
                self.assertEqual(m.events, [0xde,0xdf])

    def test_equalizer_rocker_selects_band_and_dial_changes_gain(self):
        image,_ = configured()
        for normal,key,counter,step in directions():
            with self.subTest(normal=normal, key=key):
                m = native.Machine(32,0,image)
                m.write32(native.ORIENTATION,normal)
                m.write32(0x0300eba8,1)
                gains = 0x0300c190+0x77
                m.cpu.mem_write(gains,struct.pack('<5h', *([10]*5)))
                self.assertEqual(press(m,0x0307d4ae,key,cursor=0x0300eba8), [1,1+step])
                turn(m,0x0307d4ae,counter)
                self.assertEqual(m.read32(0x0300eba8)&0xffff, 1+step)
                expected = [10]*5
                expected[1+step] -= step  # The stock EQ's dial direction.
                self.assertEqual(m.cpu.mem_read(gains,10),struct.pack('<5h',*expected))

    def test_volume_limit_direction_only_reverses_the_default_dial(self):
        _,project = configured()
        for reverse,explicit in itertools.product((False,True), repeat=2):
            project['features']['volumeDirection'] = reverse
            knob = project['configuration']['bindings']['knob']['scroll']
            knob.update(clockwise='INCREASE' if explicit else 'DEFAULT',
                        counterclockwise='DECREASE' if explicit else 'DEFAULT')
            image = firmware.compose(project)[1]
            for normal,key,counter,step in directions():
                with self.subTest(normal=normal, key=key, reverse=reverse, explicit=explicit):
                    m = native.Machine(32,0,image)
                    m.write32(native.ORIENTATION,normal)
                    m.write32(0x0300c1ae,50)
                    press(m,0x0307ddd0,key)
                    self.assertEqual(m.read32(0x0300c1ae)&255, 50+step)
                    turn(m,0x0307ddd0,counter)
                    dial = -step if reverse and not explicit else step
                    self.assertEqual(m.read32(0x0300c1ae)&255, 50+step+dial)
                    m.settings(0x123,2)
                    turn(m,0x0307b60c,counter)
                    self.assertEqual(m.read32(0x0300515a)&0xffff, 2+step)

    def test_playback_rocker_changes_actual_volume(self):
        image,_ = configured()
        for normal,key,_,step in directions():
            with self.subTest(normal=normal, key=key):
                m = native.Machine(27,0,image)
                m.write32(native.ORIENTATION,normal)
                m.cpu.mem_write(0x0300c1ae,b'\x32')  # Volume limit.
                m.cpu.mem_write(0x0300c1a2,b'\x05')
                press(m,0x0307cfa6,key)
                # Run the music service's volume event handler, stubbing device I/O.
                m.load(33)
                m.cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(),begin=0x0308178c,end=0x0308178c)
                m.cpu.reg_write(UC_ARM_REG_R9,native.TICKS)
                m.cpu.emu_start(0x03083a1d,0x03083ab8,count=5000)
                m.check_return(0x03083ab8)
                self.assertEqual(m.read32(0x0300c1a2)&255, 5+step)

    def test_stock_and_custom_favorite_use_the_same_physical_button(self):
        image,project=configured()
        for source in (native.BASE,image):
            m=native.Machine(27,3,image=source)
            m.cpu.mem_write(0x03004178,b'\1\1')
            track=struct.pack('<II',0x12345,0x6789)
            m.cpu.mem_write(0x0300c868,track)
            for expected in (track,bytes(8)):
                for key in [0]+[8]*5+[0]*3+[8]*5+[0]*30:m.tick(key)
                self.assertEqual(m.favorite_saves[-1][:8],expected)
            self.assertEqual(len(m.favorite_saves),2)
            self.assertFalse(set(m.events)&{0x1b5,0x1b6,0x1d6,0x1d7})

    def test_favorite_hold_only_toggles_once(self):
        _,project=configured()
        project['configuration']['bindings']['rocker']['playback']['up_hold']='ADD TO FAVORITE'
        _,image,_,_,_=firmware.compose(project)
        m=native.Machine(27,3,image=image)
        m.write32(0x0300c868,12345)
        for key in [0]+[4]*140+[0]*30:m.tick(key)
        self.assertEqual(len(m.favorite_saves),1)
        self.assertEqual(m.read32(0x03075674),12345)

    def test_independent_library_lists_dispatch_and_restore_every_checkbox(self):
        original=[0,1,9,4,5,10,14,6,3,7]
        for context in (1,2):
            for hidden in range(10):
                flags=[i!=hidden for i in range(10)]
                image,_=configured(settings={1:[True]*10,2:[True]*10,context:flags})
                for entry in (1,2):
                    types=[original[i] for i in (0,1,2,8,3,4,5,6,9,7) if entry!=context or i!=hidden]
                    m=native.Machine(22,1,image=image)
                    m.write32(native.LAST_MENU,entry)
                    m.cpu.mem_write(0x03020000,b'\0\0')
                    m.call(0x0307a768,r0=0x03020000)
                    self.assertEqual(bytes(m.cpu.mem_read(0x0300e898,1)),bytes([len(types)]))
                    actual=[struct.unpack('<3H',m.cpu.mem_read(0x0300e720+6*i,6))[2] for i in range(len(types))]
                    self.assertEqual(actual,types)
                    routes=[]
                    def route(cpu,a,s,u):routes.append(cpu.reg_read(UC_ARM_REG_R0));m.ret()
                    m.cpu.hook_add(UC_HOOK_CODE,route,begin=0x0307a8dc,end=0x0307a8dc)
                    for index,kind in enumerate(types):
                        self.assertEqual(m.call(0x0307a826,r0=kind),index)
                        m.queue(0x40000040);m.call(0x0307b3ac)
                        self.assertEqual(routes[-1],kind)
                        m.queue(0x40004000);m.call(0x0307b3ac)
                    self.assertEqual(bytes(m.cpu.mem_read(0x0300e89d,1)),b'\0')
                    # Repeat initialization cannot compact an already compacted table incorrectly.
                    m.call(0x0307a768,r0=0x03020000)
                    self.assertEqual([struct.unpack('<3H',m.cpu.mem_read(0x0300e720+6*i,6))[2] for i in range(len(types))],types)

    def test_carousel_wrap_for_every_nonempty_menu_subset(self):
        for mask in range(1, 32):
            order = [4,2,0,3,1]
            visible = [i for i in order if mask & (1<<i)]
            image,_ = configured(order, [i for i in range(5) if not mask & (1<<i)])
            m = native.Machine(21,0,image=image)
            m.cpu.mem_write(0x0300e6f0, b'\0\0')
            for index in range(len(visible)):
                self.assertEqual(bytes(m.cpu.mem_read(0x0300e6f0,2)),struct.pack('<H',index))
                m.queue(0x40000004);m.call(0x0307afe8)
            self.assertEqual(bytes(m.cpu.mem_read(0x0300e6f0,2)),b'\0\0')
            m.queue(0x40000008);m.call(0x0307afe8)
            self.assertEqual(bytes(m.cpu.mem_read(0x0300e6f0,2)),struct.pack('<H',len(visible)-1))

    def test_reordered_select_dispatch_matches_original_menu(self):
        baseline,_ = configured()
        def route(image,index):
            m=native.Machine(21,0,image=image)
            m.cpu.mem_write(0x0300e6f0,struct.pack('<H',index))
            m.call(0x0307ae6e)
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
                    m.queue(0x40004000);m.call(0x0307b60c)
                    self.assertEqual(bytes(m.cpu.mem_read(0x0300515a,2)),struct.pack('<H',index))


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
