"""Generated-image execution checks for configurable menus and gestures."""
import struct
import unittest
from configuration import SETTINGS, ICON_ADDRESSES
from control_configuration import binding_table, SLOTS


def tests(native, image, project):
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP
    from firmware import DEFAULT_BINDINGS
    config=project.get('configuration')
    custom=project['features']['controls']
    if config is None:
        config=dict(bindings=DEFAULT_BINDINGS,menus=[dict(enabled=True,features=[True]*n) for n in (2,8,8,6,9)])
        config['menus'][4]['features'][2]=project.get('uacInSettings',False)
    order=[i for i in config.get('order',range(5)) if config['menus'][i]['enabled']] if config else list(range(5))

    class ConfiguredImage(unittest.TestCase):
        def test_boot_frames_skip_key_and_knob(self):
            intro=project.get('intro',{})
            frames=intro.get('frames',[])
            replace=intro.get('replace',False)
            shutdown=project.get('shutdownFrames',[])
            shutdown=shutdown if len(shutdown)>1 else []
            rates=project.get('animationFps',{})
            if not frames and not shutdown and not intro.get('skip') and not replace and 'boot' not in rates:return
            period=round(1000/rates.get('boot',40))
            next_period=max(1,round(period/5)) if intro.get('skip') and intro.get('knob') else period
            section=next(s for s in image.sections if s['name']=='images')
            base=section['offset']
            self.assertEqual(struct.unpack_from('<I',image.d,base+16)[0],240+len(frames)+len(shutdown))
            tables=[bytes(48 if n & (1<<bit) else 49 for n in range(256)) for bit in range(8)]
            for i,bits in enumerate([*frames,*shutdown],240):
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
            if not frames and not shutdown and '1' not in project['assets']:return
            rows = asset_table(image)
            base = next(s['offset'] for s in image.sections if s['name']=='images')
            samples=[]
            if frames:
                indices={0,len(frames)-1}
                if len(shutdown)>1:
                    start=len(frames)-len(shutdown)
                    indices.update((start,start+len(shutdown)//2))
                for index in sorted(indices):samples.append((240+index,128,32,frames[index]))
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
                self.assertEqual(image.d[off+6:off+8],native.BASE.d[original+6:original+8])
                off=image.region(0,0x03004164+index*4)[0]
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
            initial=order.index(2) if 2 in order else 0
            for index in range(len(order)):
                m=native.Machine(21,0,image=image)
                m.write32(native.LAST_MENU,index)
                m.cpu.reg_write(UC_ARM_REG_SP,0x03040000)
                m.cpu.emu_start(0x0307a769,0x0307a770,count=100)
                expected=index if project['features']['memory'] else initial
                self.assertEqual(bytes(m.cpu.mem_read(0x0300e6f0,2)),struct.pack('<H',expected))

        def test_settings_checkbox_resources_and_native_descriptor(self):
            if not config:return
            for menu,(parent,ids) in SETTINGS.items():
                children=[sid for sid,on in zip(ids,config['menus'][menu]['features']) if on]
                if menu==4 and not project['features']['controls']:children.insert(sum(i in children for i in (0x124,0x136)),0x143)
                for lang in range(21):
                    off=image.lang_text(lang,parent)-58
                    header=struct.unpack_from('<29H',image.d,off)
                    self.assertEqual(header[7],len(children))
                    self.assertEqual(list(header[8:8+len(children)]),children)
                    if children:self.assertEqual(header[3],children[0])
                m=native.Machine(32,10,image=image)
                m.settings(parent)
                self.assertEqual(struct.unpack('<H',m.cpu.mem_read(0x0300e942+14,2))[0],len(children))

        def test_independent_library_initialization_and_type_mapping(self):
            configured=bool(config and any(not all(config['menus'][i]['features']) for i in (1,2)))
            for identity in (1,2):
                if identity not in order:continue
                flags=config['menus'][identity]['features'] if config else [True]*8
                all_flags=flags[:2]+[not project['features']['hideFavorites']]+flags[2:]
                types=[kind for kind,on in zip((0,1,2,3,4,5,10,14,6),all_flags) if on]
                m=native.Machine(22,1,image=image)
                m.write32(native.LAST_MENU,order.index(identity))
                m.cpu.mem_write(0x03020000,b'\0\0')
                m.call(0x0307a768,r0=0x03020000)
                self.assertEqual(bytes(m.cpu.mem_read(0x0300e898,1)),bytes([len(types)]))
                self.assertEqual([struct.unpack('<3H',m.cpu.mem_read(0x0300e6a4+6*i,6))[2] for i in range(len(types))],types)
                stock_lookup = None
                if not configured and not project['features']['hideFavorites']:
                    stock_lookup = native.Machine(22,1,image=native.BASE)
                    stock_lookup.cpu.mem_write(0x03020000,b'\0\0')
                    stock_lookup.call(0x0307a768,r0=0x03020000)
                for index,kind in enumerate(types):
                    expected=index
                    if stock_lookup:
                        expected=stock_lookup.call(0x0307a826,r0=kind)
                    self.assertEqual(m.call(0x0307a826,r0=kind),expected)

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

        def test_every_configured_environment_control_and_gesture(self):
            if not custom:return
            table=binding_table(config['bindings'])
            key_results={1:0x40000040,2:0x20000040,3:0x40000008,4:0x40000004,11:0x40000008,12:0x40000004}
            event_results={5:0x1b7,6:0x113,7:0x1b5,8:0x1b6,9:0x1d6,10:0x1d7}
            for env,mod,caller in ((0,21,None),(1,27,None),(2,32,None),(3,31,0x03058a92)):
                for key,raw in ((0,0x40),(3,0x10),(6,0x20),(9,0x8000),(10,0x4000)):
                    for gesture in (range(3) if key<9 else (0,)):
                        with self.subTest(environment=env,key=key,gesture=gesture):
                            m=native.Machine(mod,0,image=image)
                            track=struct.pack('<II',0x12345678,0xabcdef)
                            m.cpu.mem_write(0x0300c868,track)
                            out=[]
                            def poll(value):
                                m.write32(native.TICKS,m.read32(native.TICKS)+2)
                                out.append(m.get_key(value,caller))
                            action=table[env*16+key+gesture]
                            if key>=9:poll(0x40000000|raw)
                            elif gesture==2:
                                poll(0x10000000|raw);poll(0x20000000|raw)
                                poll(0x40000000|raw)
                            else:
                                poll(0x10000000|raw);poll(0x40000000|raw)
                                if gesture==1:
                                    poll(0x10000000|raw);poll(0x40000000|raw)
                                    if action==0:action=table[env*16+key]
                                for _ in range(20):poll(0)
                            if action==14:
                                self.assertEqual(env,1)
                                self.assertFalse(any(out))
                                self.assertEqual(len(m.favorite_saves),1)
                                self.assertEqual(m.favorite_saves[0][:8],track)
                                self.assertEqual(m.read32(0x0300c1c8)&65535,1)
                                self.assertEqual(m.read32(0x03004ce4)&0x1c0200,0xc0000)
                            elif action in key_results and not(action==2 and env==1):
                                self.assertIn(key_results[action],out)
                            elif action==2:self.assertTrue(m.windows);self.assertEqual(m.windows[0],(0,0))
                            elif action in event_results:self.assertIn(event_results[action],m.events)
                            else:
                                self.assertFalse(any(out));self.assertEqual(m.windows,[])
                                self.assertFalse(set(m.events)&set(event_results.values()))
                            if action!=14:self.assertFalse(m.favorite_saves)
                            # A held button must not perform its release action.
                            if gesture==2:self.assertEqual(out[-1],0)

        def test_dac_double_press_is_independent_of_button_assignments(self):
            if not custom:return
            m=native.Machine(9,0,image=image)
            for raw in (0x10000040,0x40000040,0x10000040,0x40000040):
                m.write32(native.TICKS,m.read32(native.TICKS)+2)
                m.get_key(raw)
            self.assertEqual(bool(m.read32(0x03004ce4)&(1<<9)), not project.get('uacInSettings',False))
            self.assertFalse(set(m.events)&{0x1b7,0x113,0x1b5,0x1b6})

    return unittest.defaultTestLoader.loadTestsFromTestCase(ConfiguredImage)
