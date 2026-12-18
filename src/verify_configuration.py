"""Generated-image execution checks for configurable menus and gestures."""
import struct
import unittest
from configuration import SETTINGS, ICON_ADDRESSES
from control_configuration import binding_table, SLOTS


def tests(native, image, project):
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP
    from firmware import DEFAULT_BINDINGS
    from screensaver import frames_for
    saver = frames_for(project)
    config=project.get('configuration')
    custom=project['features']['controls']
    if config is None:
        config=dict(bindings=DEFAULT_BINDINGS,menus=[dict(enabled=True,features=[True]*n) for n in (2,10,10,6,9)])
        config['menus'][4]['features'][2]=project.get('uacInSettings',False)
        config['menus'][3]['features'].append(project.get('gaplessPlayback',False))
    shutdown = project.get('shutdownControl', {})
    moved = custom and shutdown.get('key', 'knob') != 'knob'
    softlock = project.get('screenSoftlock', {})
    lock_mode = softlock.get('mode', 'standard') if custom else 'standard'
    if moved:
        from power_press import effective_bindings
        config = dict(config, bindings=effective_bindings(config['bindings'], shutdown['key']))
    order=[i for i in config.get('order',range(5)) if config['menus'][i]['enabled']] if config else list(range(5))

    class ConfiguredImage(unittest.TestCase):
        def test_boot_frames_skip_key_and_knob(self):
            intro=project.get('intro',{})
            frames=intro.get('frames',[])
            replace=intro.get('replace',False)
            shutdown=project.get('shutdownFrames',[])
            shutdown=shutdown if len(shutdown)>1 else []
            rates=project.get('animationFps',{})
            if not (frames or shutdown or saver or intro.get('skip') or replace or 'boot' in rates):return
            period=round(1000/rates.get('boot',40))
            next_period=max(1,round(period/5)) if intro.get('skip') and intro.get('knob') else period
            section=next(s for s in image.sections if s['name']=='images')
            base=section['offset']
            self.assertEqual(struct.unpack_from('<I',image.d,base+16)[0],240+len(frames)+len(shutdown)+len(saver))
            tables=[bytes(48 if n & (1<<bit) else 49 for n in range(256)) for bit in range(8)]
            for i,bits in enumerate([*frames,*shutdown,*saver],240):
                w,h,_,n,offset=struct.unpack_from('<HHIII',image.d,base+32+16*i)
                self.assertEqual((w,h,n),(128,32,512))
                self.assertLessEqual(offset+n,section['length'])
                data=image.d[base+offset:base+offset+n]
                restored=b''.join(data[p::4].translate(table) for p in range(4) for table in tables)
                self.assertEqual(restored,bits.encode('ascii'))
            keys=[0,4,8,64] if intro.get('skip') else [0]
            for key in keys:
                m=native.Machine(0,0,image=image)
                m.physical=key
                m.cpu.mem_map(0x50030000,4096)
                drawn,delays=[],[]
                def hardware(cpu,address,size,user):
                    if address==0x030697a8:
                        drawn.append(cpu.reg_read(UC_ARM_REG_R0))
                        m.write32(0x50030050,(len(drawn)%4)<<14)
                    elif address==0x0306a9ec:
                        delays.append(cpu.reg_read(UC_ARM_REG_R0))
                    m.ret()
                for addr in (0x030691ac,0x030697a8,0x0306a736,0x0306a9ec,0x03055638,0x03059490,0x0306aa12,0x03067090):
                    m.cpu.hook_add(UC_HOOK_CODE,hardware,begin=addr,end=addr)
                m.call(0x030505f0,limit=1000*(36+len(frames)))
                skip=key in ([64] if intro.get('key')=='SELECT' else [4,8])
                if replace or 'boot' in rates:
                    expected=list(range(240 if replace else 204,240+len(frames)))
                    if skip:expected=expected[:1]
                else:expected=[204,205] if skip else list(range(204,240+len(frames)))
                self.assertEqual(drawn,expected)
                if replace or 'boot' in rates:
                    waits=[] if skip else [period]+[next_period]*(len(expected)-1)
                    self.assertEqual(delays,[10]+(waits if expected else []))
                else:self.assertEqual(delays,[10] if skip else [10,period]+[next_period]*(len(expected)-2))

        def test_animation_pixels_reach_the_native_framebuffer(self):
            from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2
            from firmware import asset_table, pixels
            shutdown=project.get('shutdownFrames',[])
            frames=project.get('intro',{}).get('frames',[]) + (shutdown if len(shutdown)>1 else [])
            if not frames and not shutdown and not saver and '1' not in project['assets']:return
            rows = asset_table(image)
            base = next(s['offset'] for s in image.sections if s['name']=='images')
            samples=[]
            if frames:
                indices={0,len(frames)-1}
                if len(shutdown)>1:
                    start=len(frames)-len(shutdown)
                    indices.update((start,start+len(shutdown)//2))
                for index in sorted(indices):samples.append((240+index,128,32,frames[index]))
            if saver:
                for index in sorted({0,len(saver)//2,len(saver)-1}):
                    samples.append((240+len(frames)+index,128,32,saver[index]))
            for row in (rows[1], next(r for r in rows if r['size']<1024 and r['id']<240),
                        next(r for r in rows[:240] if r['size']>1024 and r['width']<=128 and
                             r['height']<=32 and r['height']%(512//r['width']))):
                samples.append((row['id'],row['width'],row['height'],pixels(image,row)))
            for frame,width,height,bits in samples:
                left,top=struct.unpack_from('<hh',image.d,base+32+16*frame+4)
                for invert in (0,1):
                    m=native.Machine(0,0,image=image)
                    m.cpu.mem_write(0x0300c6f0,bytes([invert<<1]))
                    # Exercise two bank indices without aliasing the flash descriptor
                    # at 0x0300c490 in the emulator's flat memory map.
                    index=2 if invert else 0
                    bank=m.read32(0x0306a0cc)+(index<<14)
                    m.cpu.mem_write(m.read32(0x0306a0d0),struct.pack('<H',index))
                    # Only the display pages belong to the LCD in this strided layout.
                    for x in range(128):m.cpu.mem_write(bank+x*128,b'\x5a'*5)
                    m.write32(0x0300c490,base)
                    def flash(cpu,address,size,user):
                        source=cpu.reg_read(UC_ARM_REG_R0)
                        dest=cpu.reg_read(UC_ARM_REG_R1)
                        count=cpu.reg_read(UC_ARM_REG_R2)
                        self.assertTrue(base<=source<=base+next(s['length'] for s in image.sections if s['name']=='images')-count)
                        cpu.mem_write(dest,bytes(image.d[source:source+count]))
                        m.ret()
                    m.cpu.hook_add(UC_HOOK_CODE,flash,begin=0x0305652c,end=0x0305652c)
                    m.cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(),begin=0x03069cc2,end=0x03069cc2)
                    m.call(0x030697a8,r0=frame,limit=500000)
                    expected=bytearray(b'\x5a'*(128*5))
                    for i,bit in enumerate(bits):
                        x,y=left+i%width,top+i//width
                        if 0<=x<128 and 0<=y<40:
                            at=x*5+y//8
                            mask=1<<(y%8)
                            if (bit=='0')^invert: expected[at]|=mask
                            else: expected[at]&=~mask
                    actual=b''.join(m.cpu.mem_read(bank+x*128,5) for x in range(128))
                    self.assertEqual(actual,bytes(expected),
                                     f'LCD pixels for frame {frame}, invert {invert}')

        def test_shutdown_frames_on_each_poweroff_path(self):
            frames=project.get('shutdownFrames',[])
            if not frames:return
            from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R5
            first=240+len(project.get('intro',{}).get('frames',[]))
            # Start before either draw, then repeat from the late-only entry.
            for start,end in ((0x0306503a,0x0306509a),(0x03065080,0x0306509a),
                              (0x03064cb8,0x03064cf8),(0x03064cdc,0x03064cf8)):
                m=native.Machine(0,0,image=image)
                drawn, waits=[],[]
                def display(cpu,address,size,user):
                    if address==0x030697a8:drawn.append(cpu.reg_read(UC_ARM_REG_R0))
                    if address==0x0306a9ec:waits.append(cpu.reg_read(UC_ARM_REG_R0))
                    if address==0x0306ba00:cpu.reg_write(UC_ARM_REG_R0,0)
                    m.ret()
                for addr in (0x03067090,0x030697a8,0x0306a736,0x0306a9ec,0x0306aa12,
                             0x03055638,0x03059490,0x030594ca,0x03066df0,0x0306ba00):
                    m.cpu.hook_add(UC_HOOK_CODE,display,begin=addr,end=addr)
                # The second routine clears a byte through r5 between draws.
                m.cpu.reg_write(UC_ARM_REG_R5,0x0303fffc)
                m.cpu.reg_write(UC_ARM_REG_SP,0x03040000)
                m.cpu.emu_start(start|1,end,count=300+30*len(frames))
                self.assertEqual(m.cpu.reg_read(UC_ARM_REG_PC),end)
                self.assertEqual(m.cpu.reg_read(UC_ARM_REG_SP),0x03040000)
                if len(frames)==1:
                    repeats=11 if start in (0x0306503a,0x03064cb8) else 10
                    self.assertEqual(drawn,[1]*repeats)
                    self.assertEqual(waits,[250]*repeats)
                else:
                    self.assertEqual(drawn,list(range(first,first+len(frames))))
                    self.assertEqual(waits,[round(1000/project.get('animationFps',{}).get('shutdown',40))]*len(frames))

        def test_menu_labels_icons_and_native_wrap(self):
            for index,identity in enumerate(order):
                off=image.region(21,0x0300e6c0+index*8)[0]
                original=native.BASE.region(21,0x0300e6c0+identity*8)[0]
                label = b'\x85\x00' if identity==5 else native.BASE.d[original+6:original+8]
                self.assertEqual(image.d[off+6:off+8],label)
                module,table = (21,0x0307a854) if 5 in order else (0,0x03004164)
                off=image.region(module,table+index*4)[0]
                self.assertEqual(struct.unpack_from('<I',image.d,off)[0],ICON_ADDRESSES[identity])
            # Execute the native cursor branches directly: independent of which
            # physical gesture the user assigned to Next/Previous.
            m=native.Machine(21,0,image=image)
            from unicorn.arm_const import UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R4,UC_ARM_REG_R5
            for index in range(len(order)):
                m.cpu.mem_write(0x0300e6f0,struct.pack('<H',index))
                m.cpu.reg_write(UC_ARM_REG_R4,0)
                m.cpu.reg_write(UC_ARM_REG_R5,0x03020000)
                m.cpu.mem_write(0x03020000,bytes(8))
                m.cpu.emu_start(0x0307b2b9,0x0307b2b4,count=100)
                self.assertEqual(bytes(m.cpu.mem_read(0x0300e6f0,2)),struct.pack('<H',(index+1)%len(order)))

        def test_menu_memory_and_initial_selection(self):
            home=config.get('home',2 if 2 in order else order[0])
            initial=order.index(home)
            # Cold boot, then re-enter the main menu from every other position.
            for index in [None,*range(len(order))]:
                m=native.Machine(21,0,image=image)
                if index is not None:
                    m.write32(native.LAST_MENU,index)
                    m.cpu.mem_write(0x0300e6f0,struct.pack('<H',index))
                m.call(0x0307a768)  # Initialize the main menu.
                m.call(0x0307afe8)  # First idle update, with no keys pressed.
                self.assertEqual(m.windows,[])
                expected=index if index is not None and project['features']['memory'] else initial
                self.assertEqual(bytes(m.cpu.mem_read(0x0300e6f0,2)),struct.pack('<H',expected))
            if 2 in order:
                self.assertEqual(bytes(m.cpu.mem_read(0x0307b032,2)),bytes((order.index(2),0x21)))

        def test_settings_checkbox_resources_and_native_descriptor(self):
            if not config:return
            for menu,(parent,ids) in SETTINGS.items():
                children=[sid for sid,on in zip(ids,config['menus'][menu]['features']) if on]
                if menu==4 and not project['features']['controls']:children.insert(sum(i in children for i in (0x124,0x136)),0x143)
                if menu == 4 and saver:
                    import saver_settings
                    children.insert(int(0x124 in children), saver_settings.TITLE)
                for lang in range(21):
                    off=image.lang_text(lang,parent)-58
                    header=struct.unpack_from('<29H',image.d,off)
                    self.assertEqual(header[7],len(children))
                    self.assertEqual(list(header[8:8+len(children)]),children)
                    if children:self.assertEqual(header[3],children[0])
                m=native.Machine(32,10,image=image)
                m.settings(parent)
                self.assertEqual(struct.unpack('<H',m.cpu.mem_read(0x0300e942+14,2))[0],len(children))

        def test_screen_saver_brightness_preview(self):
            if not saver:
                return
            import saver_settings as settings
            previous, following, select, back = 0x40000008, 0x40000004, 0x40000040, 0x20000040
            # Use the actual display driver for both panel types. Intercept
            # only the hardware write, persistent storage and resolved input.
            for panel, values in enumerate(((10,36,97,245,255), (5,21,37,53,80))):
                for exit_key in (back, select):
                    with self.subTest(panel=panel, exit_key=exit_key):
                        m = native.Machine(32, 10, image)
                        m.load(4)
                        m.write32(0x03075640, 0x0307a3e5)
                        m.settings(settings.SYSTEM, int(config['menus'][4]['features'][0]))
                        m.cpu.mem_write(settings.CONFIG+0x252, bytes([panel]))
                        m.cpu.mem_write(settings.CONFIG+0x17, b'\x01')
                        m.cpu.mem_write(settings.PREFERENCE, b'\x00\x02\x53\x00')
                        commands = []
                        def observe(cpu, addr, size, user):
                            if addr == 0x0307b68c:
                                cpu.mem_write(cpu.reg_read(UC_ARM_REG_SP)+0x20, struct.pack('<I', key))
                                return
                            if addr == 0x0307a022:
                                commands.append(cpu.reg_read(UC_ARM_REG_R0))
                            m.ret()
                        for addr in (0x0307b68c, 0x0307a022, 0x030713d4):
                            m.cpu.hook_add(UC_HOOK_CODE, observe, begin=addr, end=addr)
                        m.call(0x0307b308, settings.TITLE)
                        self.assertEqual(commands, [])
                        m.cpu.mem_write(0x0300515a+24, struct.pack('<H', 1))
                        m.call(0x0307b308, settings.BRIGHTNESS)
                        self.assertEqual(commands, [0x81, values[2]])
                        for key, level in ((following,3),(following,4),(following,0),
                                           (following,1),(previous,0),(previous,4)):
                            commands.clear()
                            m.call(0x0307b60c)
                            self.assertEqual(commands, [0x81, values[level]])
                            self.assertEqual(m.cpu.mem_read(settings.CONFIG+0x17,1), b'\x01')
                            self.assertEqual(m.cpu.mem_read(settings.PREFERENCE+1,1), b'\x02')
                        commands.clear()
                        key = exit_key
                        m.call(0x0307b60c, limit=130000)
                        self.assertEqual(commands, [0x81, values[1]])
                        self.assertEqual(m.cpu.mem_read(settings.CONFIG+0x17,1), b'\x01')
                        saved_level = 4 if exit_key==select else 2
                        self.assertEqual(m.cpu.mem_read(settings.PREFERENCE,4), bytes([0,saved_level,0x53,0]))

        def test_screen_saver_preferences(self):
            if not saver:
                return
            import saver_settings as settings
            from unicorn.arm_const import UC_ARM_REG_R12, UC_ARM_REG_LR, UC_ARM_REG_PC

            def restore(saved, update=0):
                cpu = native.Machine(1, 0, image).cpu
                cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
                cpu.reg_write(UC_ARM_REG_R12, settings.CONFIG)
                cpu.reg_write(UC_ARM_REG_R0, 1)
                raw = native.RETURN + 0x2c8
                cpu.mem_write(raw+0x252, bytes([1, 255, 2, 3, 4, 5, 6, 7]))
                cpu.mem_write(raw+0x25c, saved)
                cpu.mem_write(raw+0x2d2, struct.pack('<H', update))
                cpu.mem_write(settings.CONFIG+0x25a, b'\x0c\x01')
                cpu.emu_start(settings.RESTORE|1, 0x0307ab9c, count=64)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x0307ab9c)
                self.assertEqual(cpu.mem_read(settings.CONFIG+0x252, 10),
                                 bytes([1, 1, 2, 3, 4, 5, 6, 7, 12, 1]))
                return bytes(cpu.mem_read(settings.PREFERENCE, 4))

            default = restore(bytes(4))
            self.assertEqual(default[:2], bytes([0, project['screensaverBrightness']-1]))
            self.assertEqual(restore(b'\xff\xff'+default[2:]), default)
            # Run through both levels of the native settings menu, including
            # checksum and serialization. Stop before the storage driver.
            def select(index, choice, current):
                m = native.Machine(32, 10, image)
                m.settings(settings.SYSTEM, int(config['menus'][4]['features'][0]))
                cpu = m.cpu
                cpu.mem_write(settings.PREFERENCE, current)
                cpu.mem_write(settings.CONFIG+0x17, b'\x03')
                cpu.mem_write(settings.PREFERENCE-1, b'\x01')

                def enter(sid, stop=0x0307b51a):
                    cpu.reg_write(UC_ARM_REG_R0, sid)
                    cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
                    cpu.reg_write(UC_ARM_REG_LR, native.RETURN|1)
                    cpu.emu_start(0x0307b309, stop, count=125000)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), stop)

                enter(settings.TITLE)
                cpu.mem_write(0x0300515a+24, struct.pack('<H', index))
                enter((settings.MODE, settings.BRIGHTNESS)[index])
                cursor = 0x0300515a+48
                self.assertEqual(cpu.mem_read(cursor, 2), struct.pack('<H', current[index]))
                cpu.mem_write(cursor, struct.pack('<H', choice))
                enter((settings.SWITCH, settings.LEVELS)[index][choice], 0x03071424)
                block = cpu.reg_read(UC_ARM_REG_SP)
                self.assertEqual(cpu.mem_read(block+0x17, 1), b'\x03')
                self.assertEqual(cpu.mem_read(block+0x25b, 1), b'\x01')
                saved = bytes(cpu.mem_read(block+0x25c, 4))
                self.assertEqual(saved, current[:index]+bytes([choice])+current[index+1:])
                self.assertEqual(restore(saved), saved)
                return saved

            disabled = select(0, 1, default)
            self.assertEqual(restore(disabled, 300), default)
            dimmed = select(1, 0, disabled)
            bright = select(1, 4, dimmed)
            select(0, 0, bright)

        def test_independent_library_initialization_and_type_mapping(self):
            if not custom and 'configuration' not in project:
                m=native.Machine(22,1,image=image)
                m.call(0x0307a768,r0=0x03020000)
                self.assertEqual(m.cpu.mem_read(0x0300e898,1)[0],9)
                return
            for identity in (1,2):
                if identity not in order:continue
                f=config['menus'][identity]['features']
                visible=[*f[:2],not project['features']['hideFavorites'],f[2],f[8],*f[3:7],f[9],f[7]]
                types=[kind for kind,on in zip((0,1,2,9,3,4,5,10,14,7,6),visible) if on]
                m=native.Machine(22,1,image=image)
                m.write32(native.LAST_MENU,order.index(identity))
                m.cpu.mem_write(0x03020000,b'\0\0')
                m.call(0x0307a768,r0=0x03020000)
                self.assertEqual(bytes(m.cpu.mem_read(0x0300e898,1)),bytes([len(types)]))
                self.assertEqual([struct.unpack('<3H',m.cpu.mem_read(0x0300e720+6*i,6))[2] for i in range(len(types))],types)
                for index,kind in enumerate(types):
                    self.assertEqual(m.call(0x0307a826,r0=kind),index)
                    if kind in (1,3,4,5,7,9):
                        m.call(0x0307a8dc,kind)
                        window,pointer=m.windows[-1]
                        self.assertEqual(window,2)
                        self.assertEqual(m.read32(pointer)>>16,{1:90,3:137,4:92,5:93,7:138,9:136}[kind])

        def test_storage_roots_keep_matching_labels_and_drive_ids(self):
            if not config or all(config['menus'][0]['features']):return
            flash=config['menus'][0]['features'][0]
            m=native.Machine(31,9,image=image)
            m.write32(0x03004e8c,0x03020000)
            labels=[]
            def label(cpu,a,s,u):labels.append(cpu.reg_read(UC_ARM_REG_R0));m.ret()
            m.cpu.hook_add(UC_HOOK_CODE,label,begin=0x030690f0,end=0x030690f0)
            m.call(0x0307ba66)
            self.assertEqual(labels,[0x50 if flash else 0x52])
            self.assertEqual(bytes(m.cpu.mem_read(0x03004e94,2)),b'\x01\0')
            self.assertEqual(bytes(m.cpu.mem_read(0x0300e706,2)),struct.pack('<H',2 if flash else 4))
            self.assertEqual(bytes(m.cpu.mem_read(0x0300507a,2)),b'\0\0')

        def test_power_tap_wake_and_native_shutdown(self):
            from build_variant import DUAL_POWER_TEST
            from control_configuration import ACTION, SCROLL_ACTION
            from firmware import DEFAULT, SHUTDOWN_KEYS
            from shutdown_scanner import HOLD, KNOB_HOLD, POWER_HOLD
            from unicorn.arm_const import UC_ARM_REG_LR
            if DUAL_POWER_TEST or not custom:
                return
            presses = project.get('powerPress', DEFAULT['powerPress'])
            doubles = project.get('powerDouble', DEFAULT['powerDouble'])
            early_back = moved and shutdown['hold']['playback'] == 'BACK'

            def physical(mod, caller, duration, sleeping=False, paused=False, active_saver=False,
                         mask=1, threshold=None, double=False):
                m = native.Machine(mod, 0, image)
                m.write32(0x0300c800, int(sleeping))
                if active_saver:
                    from saver_runtime import PREFERENCE, STATE
                    m.cpu.mem_write(PREFERENCE,b'\0')
                    m.write32(STATE+4,240)
                m.cpu.mem_write(0x0300c010, struct.pack('<H', paused))
                m.cpu.mem_write(0x0300c868, struct.pack('<II', 1, 2))
                # The native wake path clears and redraws the OLED.
                for addr in (0x03057a50, 0x030653f8):
                    m.cpu.hook_add(UC_HOOK_CODE, lambda *_: m.ret(), begin=addr, end=addr)
                origins = []
                m.cpu.hook_add(UC_HOOK_CODE, lambda cpu,*_: origins.append(cpu.reg_read(UC_ARM_REG_LR)),
                               begin=0x0306b9a0, end=0x0306b9a0)
                keys = []
                pulses = [mask]*duration
                if double:
                    pulses += [0]*3 + [mask]*duration
                for i, key in enumerate([0] + pulses + [0]*24):
                    m.physical = key
                    m.write32(native.TICKS, m.read32(native.TICKS)+2)
                    m.call(0x0306772a)
                    value = m.get_key(None, caller)
                    if value & 0x0fffffff:
                        keys.append(value)
                    if early_back and mod == 27 and mask == 1 and duration >= HOLD and not sleeping:
                        self.assertEqual(keys, [0x20000040] if i >= HOLD else [],
                                         'Playback Back must fire once while the knob is down')
                    if double and i == duration + 3:
                        self.assertFalse(keys or m.events or m.windows or m.favorite_saves,
                                         'Single knob press leaked before the second click')
                    self.assertEqual(m.read32(0x0300c178), 2 if threshold and i >= threshold else 0)
                return m, keys, origins

            for env, mod, caller in (('menu',21,None), ('playback',27,None),
                                     ('scroll',32,None), ('confirm',31,0x03058a92)):
                assignments = [('press', presses[env])]
                if doubles[env] != 'NONE':
                    assignments.append(('double', doubles[env]))
                if moved:
                    assignments.append(('hold', shutdown['hold'][env]))
                for gesture, action in assignments:
                    with self.subTest(power=env, gesture=gesture):
                        duration = HOLD if gesture == 'hold' else 4
                        double = gesture == 'double'
                        code = (SCROLL_ACTION if env=='scroll' else ACTION)[action]
                        m, keys, _ = physical(mod, caller, duration, double=double)
                        if code == 15:
                            self.assertEqual(m.events, [0x17])
                            if moved or double:
                                m, keys, _ = physical(mod, caller, duration, sleeping=True,
                                                      double=double and lock_mode != 'wake')
                                self.assertEqual(m.events, [0x19])
                            continue
                        output = {1:0x40000040, 2:0x20000040, 3:0x40000008, 4:0x40000004}
                        events = {5:0x1b7, 6:0x113, 7:0x1b5, 8:0x1b6, 9:0x1d6, 10:0x1d7}
                        self.assertNotIn(0x17, m.events)
                        if code in output:
                            self.assertEqual(keys, [output[code]])
                            self.assertFalse(m.events or m.windows)
                        elif code in events:
                            self.assertEqual(m.events.count(events[code]), 1)
                        elif code==14:
                            self.assertEqual(len(m.favorite_saves), 1)
                        else:
                            self.assertEqual((keys,m.events,m.windows), ([],[],[]))
                        m, keys, _ = physical(mod, caller, duration, sleeping=True,
                                              double=double and lock_mode != 'wake')
                        alternate = any('SCREEN ON / OFF' in config['bindings'][key][env].values()
                                        for key in ('select', 'rocker'))
                        if (gesture != 'press' or doubles[env] == 'SCREEN ON / OFF'
                                or (moved and shutdown['hold'][env] == 'SCREEN ON / OFF')):
                            alternate = True
                        expected = []
                        if lock_mode == 'wake' or not alternate:
                            expected = [0x19]
                        elif lock_mode == 'selected':
                            group = {5:'playPause', 7:'tracks', 8:'tracks', 9:'volume', 10:'volume'}.get(code)
                            if group and softlock[group]:
                                expected = [events[code]]
                        self.assertEqual((keys,m.events,m.windows,m.favorite_saves), ([],expected,[],[]))
                        if saver:
                            m, keys, _ = physical(mod, caller, duration, sleeping=True, active_saver=True,
                                                 double=double)
                            self.assertEqual((keys,m.events,m.windows,m.favorite_saves), ([],[0x19],[],[]))

            # Stock pauses active audio before shutdown. Distinguish that
            # specific call from the configured Play/Pause action.
            targets = [(1, POWER_HOLD)]
            if moved:
                targets = [(SHUTDOWN_KEYS[shutdown['key']], POWER_HOLD)]
                if shutdown['safeguard']:
                    targets.append((1, KNOB_HOLD))
            for mask, threshold in targets:
                for paused in (False, True):
                    m, keys, origins = physical(27, None, threshold, paused=paused,
                                                mask=mask, threshold=threshold)
                    self.assertEqual(m.events, [] if paused else [0x1b7])
                    self.assertEqual(origins, [] if paused else [0x030677e9])
                    self.assertFalse(m.windows or m.favorite_saves)
                    if moved:
                        self.assertEqual(keys, [0x20000040] if early_back and mask == 1 else [])
                    else:
                        # Native power presses can expose the raw knob phases.
                        self.assertTrue(all((key & 0x0fffffff) == 1 for key in keys))

        def test_playback_back_returns_to_browser_while_knob_is_held(self):
            from build_variant import DUAL_POWER_TEST
            from shutdown_scanner import HOLD, KNOB, POLL
            if DUAL_POWER_TEST or not moved or shutdown['hold']['playback'] != 'BACK':
                return
            m = native.Machine(27, 0, image)
            m.cpu.mem_write(0x0300c3c8, b'\x01')  # Playback started from All Songs.
            for i in range(HOLD + 1):
                m.physical = KNOB if i else 0
                m.write32(native.TICKS, m.read32(native.TICKS) + 2)
                m.call(POLL)
                # Execute V3's playback handler, including navigation. A raw
                # window request alone does not make playback return.
                self.assertEqual(m.call(0x0307cfa6), int(i == HOLD))
            self.assertEqual(len(m.windows), 1)
            window, context = m.windows[0]
            self.assertEqual(window, 2)
            self.assertTrue(context)
            m.load(23)
            for key in [KNOB]*25 + [0]*24:
                m.physical = key
                m.write32(native.TICKS, m.read32(native.TICKS) + 2)
                m.call(POLL)
                self.assertEqual(m.get_key(None, 0x0307cc7e), 0)
            self.assertEqual(len(m.windows), 1)
            self.assertFalse(m.events or m.favorite_saves or m.read32(0x0300c178))

        def test_assigned_screen_buttons_sleep_and_wake_once(self):
            if not custom:
                return
            bindings = config['bindings']
            if 'powerControls' in project:
                from power_controls import effective
                bindings = effective(bindings, project['powerControls'])
            contexts = (('menu', 21, None), ('playback', 27, None),
                        ('scroll', 32, None), ('confirm', 31, 0x03058a92))
            buttons = (('select', '', 0x40), ('rocker', 'up_', 4), ('rocker', 'down_', 8))
            tap = [1]*4
            gestures = {'press': tap, 'double': tap + [0]*3 + tap, 'hold': [1]*45}
            for env, mod, caller in contexts:
                for control, prefix, mask in buttons:
                    row = bindings[control][env]
                    for gesture, pulses in gestures.items():
                        if row[prefix+gesture] != 'SCREEN ON / OFF':
                            continue
                        for asleep, event in ((0, 0x17), (1, 0x19)):
                            with self.subTest(env=env, button=mask, gesture=gesture, asleep=asleep):
                                m = native.Machine(mod, 0, image)
                                m.write32(0x0300c800, asleep)
                                sequence = tap if asleep and lock_mode == 'wake' else pulses
                                for pulse in [0]+sequence+[0]*24:
                                    m.physical = mask*pulse
                                    m.write32(native.TICKS, m.read32(native.TICKS)+2)
                                    m.call(0x0306772a)
                                    self.assertEqual(m.get_key(None, caller), 0)
                                self.assertEqual(m.events, [event])
                                self.assertFalse(m.favorite_saves or m.windows or m.read32(0x0300c178))

        def test_screen_softlock_dark_inputs(self):
            if lock_mode == 'standard':
                return
            from shutdown_scanner import POLL
            from softlock_volume import STATE as POPUP
            table = binding_table(config['bindings'])
            media = {5:('playPause',0x1b7), 7:('tracks',0x1b5), 8:('tracks',0x1b6),
                     9:('volume',0x1d6), 10:('volume',0x1d7)}
            for env, mod, caller in ((0,21,None),(1,27,None),(2,32,None),(3,31,0x03058a92)):
                for slot, mask in ((0,64), (3,4), (6,8), (9,0x8000), (10,0x4000)):
                    with self.subTest(mode=lock_mode, environment=env, key=mask):
                        m = native.Machine(mod, 0, image)
                        m.write32(0x0300c800, 1)
                        wheel = slot >= 9
                        for tick in range(30):
                            m.physical = mask if not wheel and 1 <= tick <= 4 else 0
                            if wheel and tick == 1:
                                m.cpu.mem_write(native.STATE + slot-7, b'\x01')
                                m.write32(native.STATE+8, 1)
                            m.write32(native.TICKS, m.read32(native.TICKS)+2)
                            m.call(POLL)
                            self.assertEqual(m.get_key(None, caller), 0)
                            if m.events == [0x19]:
                                # The release must remain inert after a real wake.
                                m.write32(0x0300c800, 0)
                        action = table[16*env + slot]
                        expected = []
                        if lock_mode == 'wake' or action == 15:
                            expected = [0x19]
                        elif action in media and softlock[media[action][0]]:
                            expected = [media[action][1]]
                        self.assertEqual(m.events, expected)
                        self.assertFalse(m.windows or m.favorite_saves)
                        if lock_mode == 'selected' and softlock['volume']:
                            self.assertEqual(m.read32(POPUP+4), int(expected in ([0x1d6],[0x1d7])))

        def test_every_configured_environment_control_and_gesture(self):
            if not custom:return
            bindings=config['bindings']
            keys=[(0,0x40),(3,0x10),(6,0x20),(9,0x8000),(10,0x4000)]
            if 'powerControls' in project:
                import power_controls
                power=project['powerControls']
                bindings=power_controls.effective(bindings,power)
                knob_press=power_controls.power_table(power,bindings)
                keys.append((13,1))
            table=binding_table(bindings)
            key_results={1:0x40000040,2:0x20000040,3:0x40000008,4:0x40000004,11:0x40000008,12:0x40000004}
            event_results={5:0x1b7,6:0x113,7:0x1b5,8:0x1b6,9:0x1d6,10:0x1d7,15:0x17}
            for env,mod,caller in ((0,21,None),(1,27,None),(2,32,None),(3,31,0x03058a92)):
                for key,raw in keys:
                    wheel=key in (9,10)
                    actions=knob_press[env*4:env*4+3] if key==13 else table[env*16+key:env*16+key+3]
                    for gesture in ((0,) if wheel else range(3)):
                        with self.subTest(environment=env,key=key,gesture=gesture):
                            m=native.Machine(mod,0,image=image)
                            track=struct.pack('<II',0x12345678,0xabcdef)
                            m.cpu.mem_write(0x0300c868,track)
                            out=[]
                            def poll(value):
                                m.write32(native.TICKS,m.read32(native.TICKS)+2)
                                out.append(m.get_key(value,caller))
                            action=actions[gesture]
                            separate_taps=gesture==1 and action==0
                            if wheel:poll(0x40000000|raw)
                            elif gesture==2:
                                poll(0x10000000|raw);poll(0x20000000|raw)
                                poll(0x40000000|raw)
                            else:
                                poll(0x10000000|raw);poll(0x40000000|raw)
                                if gesture==1:
                                    poll(0x10000000|raw);poll(0x40000000|raw)
                                    if action==0:action=actions[0]
                                for _ in range(20):poll(0)
                            if action==14:
                                self.assertEqual(env,1)
                                self.assertFalse(any(out))
                                # Without a double binding the two taps add the
                                # track and then remove it. Verify both writes.
                                self.assertEqual(len(m.favorite_saves),2 if separate_taps else 1)
                                self.assertEqual(m.favorite_saves[0][:8],track)
                                if separate_taps:self.assertEqual(m.favorite_saves[1][:8],bytes(8))
                                self.assertEqual(m.read32(0x0300c1c8)&65535,0 if separate_taps else 1)
                                self.assertEqual(m.read32(0x03004ce4)&0x1c0200,0x1c0000 if separate_taps else 0xc0000)
                            elif action in key_results:
                                self.assertIn(key_results[action],out)
                            elif action in event_results:self.assertIn(event_results[action],m.events)
                            else:
                                self.assertFalse(any(out));self.assertEqual(m.windows,[])
                                self.assertFalse(set(m.events)&set(event_results.values()))
                            if action!=14:self.assertFalse(m.favorite_saves)
                            # A held button must not perform its release action.
                            if gesture==2:self.assertEqual(out[-1],0)

        def test_volume_gestures_follow_screen_rotation(self):
            if not custom:return
            # Use the real Settings handler and cached direction. Isolate only
            # the display driver and the write to the player's settings store.
            from unicorn.arm_const import UC_ARM_REG_R1
            m=native.Machine(32,0,image=image)
            for address in (0x0306a3b0,0x030713d4):
                m.cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(),begin=address,end=address)
            for enabled in (0,1,0):
                m.cpu.reg_write(UC_ARM_REG_R1,enabled)
                m.call(0x0307d090,0x126+enabled)
                self.assertEqual(m.read32(native.ORIENTATION),1-enabled)
                for phase in (0x10000000,0x20000000,0x30000000,0x40000000):
                    for key in (4,8,12,64):
                        m.queue(phase|key)
                        result=m.call(0x03063322)
                        if key==12:
                            self.assertEqual(result,0)
                        else:
                            logical=(key^12) if enabled and key in (4,8) else key
                            self.assertEqual(result,phase|logical)

        def test_dac_double_press_is_independent_of_button_assignments(self):
            if not custom:return
            m=native.Machine(9,0,image=image)
            for raw in (0x10000040,0x40000040,0x10000040,0x40000040):
                m.write32(native.TICKS,m.read32(native.TICKS)+2)
                m.get_key(raw)
            self.assertEqual(bool(m.read32(0x03004ce4)&(1<<9)), not project.get('uacInSettings',False))
            self.assertFalse(set(m.events)&{0x1b7,0x113,0x1b5,0x1b6})

    return unittest.defaultTestLoader.loadTestsFromTestCase(ConfiguredImage)
