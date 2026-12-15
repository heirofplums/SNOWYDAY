"""Exercise the external reader on a synthetic fragmented internal FAT16 volume."""
import struct
import unittest

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
import external_boot as stream


def tests(image, project, output, native):
    class ExternalAnimation(unittest.TestCase):
        def test_early_startup_does_not_draw_before_the_sidecar(self):
            machine = native.Machine(0, 0, image=image)
            drawn, delays = [], []

            def hardware(cpu, address, size, user):
                if address == 0x030697a8:
                    drawn.append(cpu.reg_read(UC_ARM_REG_R0))
                elif address == 0x0306a9ec:
                    delays.append(cpu.reg_read(UC_ARM_REG_R0))
                machine.ret()

            for address in (0x030691ac, 0x030697a8, 0x0306a736, 0x0306a9ec,
                            0x03055638, 0x03059490, 0x0306aa12, 0x03067090):
                machine.cpu.hook_add(UC_HOOK_CODE, hardware, begin=address, end=address)
            machine.call(0x030505f0, limit=40000)
            self.assertEqual(drawn, [], 'Stock frames played before the external animation')
            self.assertEqual(delays, [10], 'Keep the LCD initialization delay')

        def test_sidecar_matches_every_project_pixel(self):
            frames = stream.frames_for(project)
            custom = project['intro']['frames']
            prefix = 0 if project['intro'].get('replace') else 36
            self.assertEqual(len(frames), prefix + len(custom))
            self.assertEqual(frames[prefix:], custom)
            with (output / stream.NAME).open('rb') as source:
                header = source.read(512)
                magic, count, period = struct.unpack_from('<4sII', header)
                self.assertEqual((magic, count, period), (stream.MAGIC, len(frames),
                    round(1000/project.get('animationFps', {}).get('boot',40))))
                intro=project['intro']
                mask=(12 if intro['key']=='VOLUME' else 64) if intro.get('skip') else 0
                self.assertEqual(tuple(header[12:14]),(mask, int(bool(intro.get('skip') and intro.get('knob')))))
                tables = [bytes(48 if b & (1 << bit) else 49 for b in range(256)) for bit in range(8)]
                for i, bits in enumerate(frames):
                    data = source.read(512)
                    restored = b''.join(data[page::4].translate(table) for page in range(4) for table in tables)
                    if restored != bits.encode('ascii'):
                        self.fail(f'External boot frame {i+1} differs from the project.')
                self.assertEqual(source.read(1), b'')

        def simulate(self, *, missing=False, invalid=False, truncate=False, unmounted=False,
                     pending=False, key=0, mask=64, read_error=False, inverted=False, full=False):
            machine = native.Machine(0, 0, image=image)
            machine.physical=key
            skip=bool(key & mask)
            machine.cpu.mem_map(0x50030000,4096)
            read = lambda register: machine.cpu.reg_read(register)
            root_sector, data_sector = 129, 161
            boot = bytearray(512)
            boot[:11] = bytes.fromhex('eb3c90534e4f5744415920')
            struct.pack_into('<HBHBHHBHHHII',boot,11,512,1,1,2,512,16384,248,64,32,64,0,0)
            boot[38] = 0x29
            boot[43:54] = b'SNOWYDAY   '
            boot[54:62] = b'FAT16   '
            boot[510:] = b'\x55\xaa'
            fat = bytearray(512)
            for cluster, link in [(0,0xfff8),(1,0xffff),(2,6),(6,4),(4,0xffff)]:
                struct.pack_into('<H',fat,cluster*2,link)
            root = bytearray(512)
            if not missing:
                root[:11] = b'SNOWBOOTBIN'
                root[11] = 0x20
                struct.pack_into('<HI',root,26,2,1024 if truncate else 1536)
            header = struct.pack('<4sIIBB',b'BAD!' if invalid else stream.MAGIC,2,33,mask,0).ljust(512,b'\0')
            frames = [bytes((i+n)%256 for i in range(512)) for n in (5, 93)]
            sectors = {0:boot,1:fat,65:fat,root_sector:root,data_sector:header,
                       data_sector+4:frames[0],data_sector+2:frames[1]}
            period = 33
            if full:
                # Mount the actual generated file on a simulated fragmented FAT16
                # volume. Eight sectors per cluster cover the full frame range.
                data = (output / stream.NAME).read_bytes()
                frames = [data[i:i+512] for i in range(512,len(data),512)]
                period = struct.unpack_from('<I',data,8)[0]
                struct.pack_into('<HBHBHHBHHHII',boot,11,512,8,1,2,512,0,248,64,32,64,0,131072)
                struct.pack_into('<I',root,28,len(data))
                sectors = {0:boot,root_sector:root}
                fat = bytearray(64*512)
                struct.pack_into('<HH',fat,0,0xfff8,0xffff)
                chain = [2+(i*3)%16000 for i in range((len(data)+4095)//4096)]
                for i, cluster in enumerate(chain):
                    link=chain[i+1] if i+1<len(chain) else 0xffff
                    struct.pack_into('<H',fat,cluster*2,link)
                    for j in range(8):
                        offset=i*4096+j*512
                        sectors[data_sector+(cluster-2)*8+j] = data[offset:offset+512].ljust(512,b'\0')
                for i in range(64):
                    sectors[1+i]=sectors[65+i]=fat[i*512:(i+1)*512]
            draws, delays, reads = [], [], []
            def physical(cpu,address,size,user):
                if address == 0x0306c076:
                    lba,n,dest=map(read,(UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3))
                    self.assertEqual(read(UC_ARM_REG_R0),0x30002)
                    self.assertLess(n,128)
                    reads.append(lba)
                    if read_error and lba==data_sector+2:
                        machine.ret(1)
                    else:
                        cpu.mem_write(dest,b''.join(sectors.get(lba+i,bytes(512)) for i in range(n)))
                        machine.ret(0)
                elif address == 0x0306c0be:
                    self.fail('Boot reader attempted to write a disk sector')
                elif address == 0x0306a736:
                    bank=machine.read32(0x0306a0cc)
                    lcd=cpu.mem_read(bank,128*128)
                    frame=bytearray(512)
                    for col in range(4):frame[col::4]=lcd[col::128]
                    if full:
                        self.assertLess(len(draws),len(frames))
                        self.assertEqual(frame,frames[len(draws)],f'LCD mismatch on boot frame {len(draws)+1}')
                    draws.append(bytes(frame))
                    machine.ret()
                elif address == 0x0306a9ec:
                    delays.append(read(UC_ARM_REG_R0))
                    machine.ret()
                else:
                    machine.ret()
            for addr in (0x0306c076,0x0306c0be,0x0306031c,0x03067090,0x03069cc2,0x0306a736,
                         0x0306a9ec,0x0306ad6e,0x0306adc6):
                machine.cpu.hook_add(UC_HOOK_CODE,physical,begin=addr,end=addr)
            # Load the real startup overlay containing the patched call site.
            module=image.modules[1]
            offset=image.l2f(module['code_load'])
            machine.cpu.mem_write(module['code_exec'], bytes(image.d[offset:offset+module['code_len']]))
            machine.cpu.mem_write(0x0300c6f0,bytes([2 if inverted else 0]))
            machine.cpu.mem_write(0x0300c7d8,b'\0\0')
            if not unmounted:
                machine.write32(0x03077e7c,0x30002)
                machine.cpu.mem_write(0x03077e75,b'\x02')
                self.assertEqual(machine.call(0x0305abfc,limit=120000),0,'Stock FAT16 boot-sector parser')
                machine.call(0x0305be84)
            if pending:
                machine.call(0x0306b9a0, r0=0x19b)
            reads.clear()
            # Run the actual overlay BL and stop on its normal return instruction.
            from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_PC
            machine.cpu.reg_write(UC_ARM_REG_SP,0x03040000)
            machine.cpu.emu_start(stream.SCAN|1,stream.SCAN+4,count=700000+len(frames)*12000)
            self.assertEqual(machine.cpu.reg_read(UC_ARM_REG_PC),stream.SCAN+4)
            self.assertEqual(machine.cpu.reg_read(UC_ARM_REG_SP),0x03040000)
            if pending or unmounted:
                self.assertEqual(reads,[])
            if missing or invalid or truncate or pending or unmounted:
                self.assertEqual(draws,[])
            else:
                expected=frames[:1] if skip or read_error else frames
                if inverted:
                    expected=[bytes(n^255 for n in frame) for frame in expected]
                self.assertEqual(draws,expected)
                self.assertEqual(delays,[] if skip else [period]*len(draws))
            self.assertEqual(machine.cpu.mem_read(0x030789b8,1),b'\0','File handle released')

        def test_full_animation_from_internal_storage_to_display(self):
            self.simulate(full=True)

        def test_read_only_fragmented_file_and_fallbacks(self):
            for options in ({},{'inverted':True},{'key':64},{'key':4,'mask':12},{'key':64,'mask':0},{'missing':True},{'invalid':True},
                            {'truncate':True},{'read_error':True},{'unmounted':True},{'pending':True}):
                with self.subTest(**options):
                    self.simulate(**options)

    return unittest.defaultTestLoader.loadTestsFromTestCase(ExternalAnimation)
