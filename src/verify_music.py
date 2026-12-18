"""Execute v1.2 playback shortcuts and media-library routines in the generated image."""
import struct
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
from scan.symbols import SYMBOLS
from library_text import LABELS
from player_text import LANGUAGES


def tests(native, image, project):
    config = project.get('configuration')
    order = [i for i in config['order'] if config['menus'][i]['enabled']] if config else range(5)

    class Music(unittest.TestCase):
        def test_repeat_icon_preserves_scrolling_title(self):
            if not project['features']['controls']:
                return
            from control_configuration import SLOTS
            from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_R6

            title = 0x03004dfc
            for mode in range(8):
                m = native.Machine(27, 0, image)
                m.write32(0x0300c1fd, mode | (int(mode & 3 == 3) << 16))
                m.cpu.mem_write(0x0300c331, bytes([mode >> 2]))
                # Run the shared Repeat action with the input caller's frame.
                m.cpu.reg_write(UC_ARM_REG_SP, native.RETURN-16)
                m.write32(native.RETURN-4, native.RETURN | 1)
                m.cpu.reg_write(UC_ARM_REG_R6, 1)
                m.cpu.emu_start(SLOTS['cycle'][0] | 1, native.RETURN, count=128)
                m.check_return(native.RETURN)
                next_mode = (mode+1) & 3
                self.assertEqual(m.read32(0x0300c1fd) & 0xff00ff,
                                 (mode & 4) | next_mode | (int(next_mode == 3) << 16))
                shuffle_changed = (mode & 3 == 3) != (next_mode == 3)
                self.assertEqual(m.events, ([0x114] if shuffle_changed else []) + [0x113,0x43])

                # Exercise V3's actual playback renderer with a long title
                # already scrolling. Observe the draw calls and display flush.
                m.write32(title, (300 << 16) | 3)
                m.write32(title+0x14, 8)
                m.write32(title+0x2c, 35)
                m.write32(native.TICKS, 10)
                draws = []
                def observe(cpu, address, size, data):
                    draws.append((address, cpu.reg_read(UC_ARM_REG_R0),
                                  cpu.reg_read(UC_ARM_REG_R1), cpu.reg_read(UC_ARM_REG_R2)))
                    m.ret()
                for address in (0x03069194, 0x03069170, 0x03052a76, 0x0305228c, 0x030653f8):
                    m.cpu.hook_add(UC_HOOK_CODE, observe, begin=address, end=address)
                m.call(0x0307ccc2)
                self.assertIn((0x0305228c, 0x7b+next_mode, 104, 25), draws)
                self.assertIn((0x030653f8, 0, 0, 128), draws)
                self.assertEqual(m.read32(title+0x2c), 36)
                self.assertNotIn(0x49, m.events)

        def test_restored_play_mode_controls_first_track_step(self):
            if not config and not project['features']['controls']:
                return  # legacy artwork-only projects preserve stock instructions
            from unicorn.arm_const import (UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_R4,
                                           UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
                                           UC_ARM_REG_R8)

            # V3 can reset the visible mode on update while leaving a saved
            # shuffle flag behind. Exercise both ordinary and update restores.
            settings, playlist = 0x0300c190, 0x0300c834
            saved = native.RETURN + 0x2c8
            boot = native.Machine(1, 0, image).cpu
            player = native.Machine(33, 0, image)
            cpu = player.cpu
            track = 0x03022fb8
            # Only the storage count is simulated. Use the real V3 playlist
            # initialization for each browser before testing both directions.
            cpu.hook_add(UC_HOOK_CODE, lambda uc,*_: player.ret(12),
                         begin=0x0305d1cc, end=0x0305d1cc)
            cpu.hook_add(UC_HOOK_CODE, lambda uc,*_: uc.emu_stop(),
                         begin=0x030605b6, end=0x030605b6)  # random branch

            def first_step(step, shuffle):
                player.write32(playlist, 12 | (6 << 16))
                cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
                cpu.reg_write(UC_ARM_REG_R0, playlist)
                cpu.reg_write(UC_ARM_REG_R1, step & 0xffffffff)
                cpu.emu_start(0x03060555, 0x030608e8, count=64)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x030605b6 if shuffle else 0x030608e8)
                if not shuffle:
                    self.assertEqual(player.read32(playlist) >> 16, 6+step)

            cases = [(3, 1, True)] + [(mode, old, False) for mode in range(8)
                                       for old in (0, 1)]
            for mode, old, update in cases:
                boot.mem_write(saved+0x6d, bytes((mode, 0, old)))
                boot.reg_write(UC_ARM_REG_SP, native.RETURN)
                if update:
                    boot.reg_write(UC_ARM_REG_R1, 2)
                    boot.emu_start(0x0307aa6b, 0x0307aa6e, count=4)
                boot.reg_write(UC_ARM_REG_R4, saved)
                boot.reg_write(UC_ARM_REG_R7, settings)
                boot.emu_start(0x0307ae27, 0x0307ae62, count=32)
                self.assertEqual(boot.reg_read(UC_ARM_REG_PC), 0x0307ae62)
                restored = bytes(boot.mem_read(settings+0x6d, 3))
                visible = 2 if update else mode
                shuffle = (visible & 3) == 3
                self.assertEqual(restored, bytes((visible, visible, shuffle)), (mode, old, update))
                cpu.mem_write(settings+0x6d, restored)
                for source, kind, end in (('Media Library', 0, 0x0308356e),
                                          ('File Browser', 10, 0x030604c0)):
                    player.write32(playlist+12, int(not shuffle))
                    player.write32(track+0x20, int(not shuffle))
                    cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
                    cpu.reg_write(UC_ARM_REG_R4, track)
                    cpu.reg_write(UC_ARM_REG_R6, settings)
                    cpu.reg_write(UC_ARM_REG_R8, playlist)
                    cpu.emu_start(0x030834dd, 0x030834e8, count=8)
                    self.assertEqual(player.read32(track+0x1c), visible)
                    self.assertEqual(player.read32(track+0x20), shuffle)
                    player.write32(playlist+0xf2, kind)
                    cpu.emu_start(0x0308355b, end, count=64)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end, source)
                    self.assertEqual(player.read32(playlist+12) & 65535, shuffle, source)
                    for step in (-1, 1):
                        first_step(step, shuffle)

        def test_menu_translations_in_all_player_languages(self):
            ids = [0x88, 0x89, 0x8a] if config or project['features']['controls'] else []
            if 5 in order:
                ids.append(0x85)
            for sid in ids:
                for lang, locale in enumerate(LANGUAGES):
                    off = image.lang_text(lang, sid)
                    text = LABELS[sid][lang]
                    self.assertTrue(text.strip())
                    self.assertEqual(image.d[off:off+200], text.encode('utf-16-le').ljust(200,b'\0'),
                                     f'{locale} music label {sid:#x}')

        def test_shuffle_dispatch_first_song_and_manual_override(self):
            if 5 not in order:
                return
            pos = order.index(5)
            for count, opens in ((0, ()), (1, (0x0307d6a8, 0x0307db4c)),
                                 (77, (0x0307db4c, 0x0307d844)),
                                 (77, (0x0307cf50, 0x0307cf50))):
                m = native.Machine(21,0,image)
                m.write32(0x0300e6f0,pos)
                m.write32(0x0300c1c0,count)
                m.call(0x0307ae6e)
                win,ptr = m.windows[-1]
                self.assertEqual(win,2 if count else 1)
                if not count:
                    self.assertEqual(m.read32(0x0300c1fd)&0xff0003,0)
                    continue
                self.assertEqual(m.read32(ptr),0x850000)
                m.load(23)
                m.cpu.mem_map(0xe000e000,4096)
                m.write32(0x0300e7f4,0x85)
                m.write32(0x0300ea58,count)
                m.write32(0x0300c1fd,4)
                m.write32(0xe000e018,0x891)
                m.write32(native.TICKS,0x741)
                self.assertEqual(m.get_key(None,0x0307cc82),0x40000040)
                self.assertEqual(m.read32(0x0300ea64)&65535,(0x891 ^ 0x741)%count)
                self.assertEqual(m.read32(0x0300c1fd)&0xff00ff,0x10007)
                self.assertEqual(m.events[-2:],[0x113,0x114])
                self.assertEqual(m.read32(0x0300e7f4)&65535,0x5a)
                m.cpu.reg_write(UC_ARM_REG_R0,0)
                self.assertEqual(m.get_key(None,0x0307cc82),0)
                m.load(24)
                for turn,addr in enumerate(opens):
                    if addr==0x0307d844:
                        m.load(31)
                    m.cpu.reg_write(UC_ARM_REG_R0,3)
                    m.get_key(None,addr)
                    self.assertEqual(m.windows[-1][0],3)
                    self.assertEqual(m.cpu.mem_read(0x03004102, 1)[0], 1-turn)
                    self.assertEqual(m.read32(0x0300c1fd)&0xff00ff,4 if turn else 0x10007)
            offset = image.region(21,0x0307a86c)[0]
            data = image.d[offset:offset+40]
            self.assertEqual(project['shuffleIcon'],''.join(
                '0' if data[y//8*20+x] & (1<<(y%8)) else '1'
                for y in range(16) for x in range(20)))

        def test_power_options_and_unchanged_codec_rows(self):
            opts = project['powerSaving']
            def read(img,mod,addr,n):
                off=img.region(mod,addr)[0]
                return img.d[off:off+n]
            def check(option,mod,addr,expected):
                original=read(native.BASE,mod,addr,len(expected))
                self.assertEqual(read(image,mod,addr,len(expected)),expected if opts[option] else original)
            for row in range(36):
                addr=0x03077674+row*28
                mhz=96 if 5<=row<=11 else 192 if 14<=row<=16 else 240 if row in (19,20) else None
                expected=(struct.pack('<7I',row,0,0,0,0,mhz*1000000,mhz*1000000)
                          if mhz else read(native.BASE,0,addr,28))
                check('decoderClocks',0,addr,expected)
            check('idleSleep',0,0x03064fcc,b'\x1f\x20')
            check('idleSleep',0,0x03064fd4,b'\x08\xd0')
            for mod,addr in ((0,0x0306bc2c),(1,0x0307b378),(9,0x0307d806),(33,0x03083748)):
                check('wheelPolling',mod,addr,bytes.fromhex('4ff47a72'))

        def test_file_error_dismissal(self):
            from notice_v3 import NOTICE, UPDATE
            m=native.Machine(27,0,image)
            if not (config or project['features']['controls'] or project.get('autoRefresh')):
                self.assertEqual(m.read32(NOTICE+8),0x03061003)
                return
            self.assertEqual(m.read32(NOTICE+8),UPDATE|1)
            # Trigger the player's unsupported-format event. The screen I/O
            # and decoder teardown are external to this playback transition.
            for addr in (0x0306a75e,0x0306a770,0x0306a7fa,0x0306a78a,0x0306a736):
                m.cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(),begin=addr,end=addr)
            player=0x0300e6a4
            m.write32(0x0300cbf4,0x03023084)
            m.write32(0x03023094,0x0306103b)
            m.write32(0x0300c834,(3<<16)|8)
            m.write32(0x0300c834+0xf2,10)
            m.write32(0x030394f4,0x0303d000)
            m.write32(0x0303d01c,2)
            m.call(0x0306b9a0,0x55)
            m.call(m.read32(player+8))
            self.assertEqual(m.read32(player),NOTICE)
            m.queue(0x40000040)
            m.call(m.read32(NOTICE+8))
            self.assertEqual(m.read32(player),0)
            m.call(m.read32(player+8))
            self.assertEqual({window for window,_ in m.windows},{9})
            self.assertEqual(m.read32(m.windows[-1][1]+1)&0xffff,3)
            self.assertEqual(m.read32(0x0300cbf4),0)  # decoder service stopped on dismissal

        def test_auto_refresh_after_upgrade(self):
            from library_v3 import RESTORE_COUNTS, REFRESH_POLICY, PENDING_DRIVE
            from unicorn.arm_const import (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
                                           UC_ARM_REG_R7, UC_ARM_REG_PC)
            # Exercise both the settings restore and the post-mount policy. The
            # original updater marker must be consumed even in manual scan mode.
            raw,live=0x03038000,0x0300c190
            counts=(3,0xffff,0,42,0xffff,0xfffe,1)
            def run(start,end):
                cpu.emu_start(start|1,end,count=256)
                self.assertEqual(cpu.reg_read(UC_ARM_REG_PC),end)
            for marker,mode,requested in ((300,0,0),(300,2,1),(0,0,0),(0,2,1),(0xffff,1,0)):
                m=native.Machine(1,0,image)
                cpu=m.cpu
                cpu.mem_write(raw,bytes(0x2d8))
                cpu.mem_write(live,bytes(0x2d8))
                cpu.mem_write(raw+0x2e,struct.pack('<7H',*counts))
                cpu.mem_write(raw+0x2d2,struct.pack('<H',marker))
                cpu.mem_write(raw+0x240,bytes([mode]))
                cpu.mem_write(raw+0x42,bytes([requested]))
                m.write32(raw+0x249,0x55aa)
                cpu.mem_write(live+0x2a,b'\x02')
                cpu.mem_write(0x03004908,bytes(1))
                for reg,val in ((UC_ARM_REG_R0,1),(UC_ARM_REG_R1,2),(UC_ARM_REG_R4,raw),
                                (UC_ARM_REG_R6,0),(UC_ARM_REG_R7,live)):
                    cpu.reg_write(reg,val)
                run(RESTORE_COUNTS,0x0307b152)
                self.assertEqual(struct.unpack('<7H',cpu.mem_read(live+0x2e,14)),
                                 (3,0,0,42,0,0xfffe,1))
                self.assertEqual(cpu.mem_read(live+0x2d2,2),bytes(2))
                cpu.reg_write(UC_ARM_REG_R4,0)
                cpu.reg_write(UC_ARM_REG_R5,live)
                run(REFRESH_POLICY,REFRESH_POLICY+12)
                full=project.get('autoRefresh',False) and marker==300
                drive=4 if project.get('refreshSource')=='tf' else 2
                if project.get('autoRefresh'):
                    self.assertEqual(m.read32(PENDING_DRIVE),drive if full else 0)
                self.assertEqual(cpu.mem_read(live+0x2a,1)[0],drive if full else 2)
                self.assertEqual(cpu.mem_read(0x03004908,1)[0],0)
                self.assertEqual(cpu.mem_read(live+0x240,1)[0],mode)
                self.assertEqual(m.read32(live+0x42)&0xffff,int(full or (mode==2 and requested)))

        def test_refresh_overlay_and_full_title_sort(self):
            if not config and not project['features']['controls']:
                return
            m = native.Machine(40,0,image)
            a,b = SYMBOLS['__blob_start'],SYMBOLS['__blob_end']
            end = SYMBOLS['__bss_end']
            m.cpu.mem_write(a,b'\x5a'*(end-a))
            m.call(SYMBOLS['cfw_stub'])
            self.assertEqual(m.cpu.mem_read(a,b-a),m.cpu.mem_read(SYMBOLS['__blob_load'],b-a))
            self.assertFalse(any(m.cpu.mem_read(b,end-b)))
            m.write32(0x0300c174,0)
            m.write32(0x0300e708,0x600)
            m.write32(0x0300e70c,0)
            records = ['Echo 2','Echo 10','ECHO 2']
            def read(cpu,address,size,user):
                off=cpu.reg_read(UC_ARM_REG_R1)
                dest=cpu.reg_read(UC_ARM_REG_R3)
                self.assertEqual(off%2048,0x600)
                cpu.mem_write(dest,records[off//2048].encode('utf-16-le').ljust(256,b'\0'))
                m.ret()
            m.cpu.hook_add(UC_HOOK_CODE,read,begin=0x0306bccc,end=0x0306bccc)
            for i,j,result in ((0,1,0),(1,0,2),(0,2,1)):
                for addr,index in ((0x03034000,i),(0x03034100,j)):
                    m.cpu.mem_write(addr,'ECHO'.encode('utf-16-le')+struct.pack('<H',index))
                m.cpu.reg_write(UC_ARM_REG_R1,0x03034100)
                self.assertEqual(m.call(0x0307c270,0x03034000),result)

        def test_track_artist_and_recent_album_tables(self):
            if not config and not project['features']['controls']:
                return
            from unicorn.arm_const import UC_ARM_REG_R4
            for title in (0x88,0x8a,0x89):
                m=native.Machine(23,0,image)
                m.cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(),begin=0x0307c624,end=0x0307c624)
                m.write32(0x03030000,title<<16)
                m.cpu.reg_write(UC_ARM_REG_R4,0x03030000)
                m.write32(0x0300e824,77)
                m.write32(0x0300e834,11)
                m.get_key(None,0x0307b2da)
                self.assertEqual(m.read32(0x0300e834),{0x88:77+0x52820,0x8a:77+0x52380,0x89:11}[title])
                for call in (0x0307d346,0x0307d4c0):
                    m.write32(0x0300e7f4,title)
                    m.write32(0x03030000,3)
                    m.cpu.reg_write(UC_ARM_REG_R1,0x03030000)
                    m.get_key(None,call)
                    self.assertEqual(m.read32(0x03030000),{0x88:9,0x8a:7,0x89:3}[title])
                if title==0x88:
                    self.assertEqual(m.read32(0x0300e828)&65535,0x100)
                    self.assertEqual(m.read32(0x0300e830),77+0x52800)
                    self.assertEqual(m.read32(0x0300e838),77+0x528a0)
    return unittest.defaultTestLoader.loadTestsFromTestCase(Music)
