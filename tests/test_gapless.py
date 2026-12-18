"""Gapless opt-in, V3 image safety and interaction with existing settings."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "src"))
import firmware
from unicorn import UC_HOOK_CODE, UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_R1, UC_ARM_REG_R2
import native_v3
import verify_gapless
import verify_uac
import gapless_v3
import gapless_audio as gl


def legacy():
    p=copy.deepcopy(firmware.DEFAULT)
    p.pop('gaplessPlayback')
    p['configuration']=dict(bindings=copy.deepcopy(firmware.DEFAULT_BINDINGS),
        menus=[dict(enabled=True,features=[True]*n) for n in (2,8,8,6,9)])
    return p


class Gapless(unittest.TestCase):
    def test_trim_is_independent_and_opt_in(self):
        p=legacy()
        p.pop('trimSilence',None)
        default=firmware.validate_project(p)
        self.assertFalse(default['trimSilence'])
        with self.assertRaises(ValueError):
            firmware.validate_project(dict(p,trimSilence='false'))
        for gapless in (False,True):
            project=firmware.validate_project(dict(p,trimSilence=True,gaplessPlayback=gapless))
            self.assertEqual(project,firmware.validate_project(project))
            self.assertNotEqual(firmware.project_hash(project),
                                firmware.project_hash(dict(project,trimSilence=False)))
            self.assertEqual(project['configuration']['menus'][3]['features'][6],gapless)
            stock,image,changes,*_=firmware.compose(project)
            self.assertEqual(any(c['kind']=='gapless_menu' for c in changes),gapless)
            self.assertTrue(gapless_v3.verify_layout(stock,image,gapless,True))
            self.assertFalse(gapless_v3.verify_layout(stock,image,gapless,False))
            verify_gapless.verify(image,project,native_v3)

    def test_old_projects_and_invalid_inputs(self):
        p=legacy()
        result=firmware.validate_project(p)
        self.assertFalse(result['gaplessPlayback'])
        self.assertEqual(result['configuration']['menus'][3]['features'], [True]*6+[False])
        self.assertEqual(result,firmware.validate_project(result))
        self.assertEqual(len(p['configuration']['menus'][3]['features']),6)
        with self.assertRaises(ValueError):
            firmware.validate_project(dict(p,gaplessPlayback=1))
        p['configuration']['menus'][3]['features'] += [True,True]
        with self.assertRaises(ValueError):
            firmware.validate_project(p)

    def test_setting_sync_and_build_invalidation(self):
        p=legacy()
        p['configuration']['menus'][3]['features'].append(True)
        self.assertTrue(firmware.validate_project(p)['gaplessPlayback'])
        for k,i,j in [('gaplessPlayback',3,6),('uacInSettings',4,2)]:
            p['configuration']['menus'][i]['enabled']=False
            off=firmware.validate_project(dict(p,**{k:False}))
            on=firmware.validate_project(dict(p,**{k:True}))
            self.assertFalse(off['configuration']['menus'][i]['features'][j])
            self.assertTrue(on['configuration']['menus'][i]['enabled'])
            self.assertTrue(on['configuration']['menus'][i]['features'][j])
            self.assertNotEqual(firmware.project_hash(off),firmware.project_hash(on))

    def test_all_layouts_and_locations(self):
        for custom in (False,True):
            for uac in (False,True):
                p=legacy()
                if not custom:
                    p['features']={key:False for key in p['features']}
                p.update(gaplessPlayback=True,uacInSettings=uac)
                p['configuration']['menus'][3]['features']=[False]*6
                p=firmware.validate_project(p)
                _,image,*_=firmware.compose(p)
                verify_uac.verify(image,p)
                verify_gapless.verify(image,p,native_v3)

    def test_descriptor_and_stock_audio(self):
        p=copy.deepcopy(firmware.DEFAULT)
        stock,image,*_=firmware.compose(p)
        for i in (33,34,45,73,76,78):
            m=stock.modules[i]
            for part in ('code','data'):
                off=stock.l2f(m[part+'_load'])
                end=off+m[part+'_len']
                # Custom controls also change the previous-track button in 33.
                if i!=33 or part=='data':
                    self.assertEqual(stock.d[off:end],image.d[off:end])
        self.assertEqual(stock.modules,image.modules)
        _,image,*_=firmware.compose(dict(p,gaplessPlayback=True))
        self.assertTrue(gapless_v3.verify_layout(stock,image,True))
        for off in (gapless_v3.TABLE+4,gapless_v3.gl.GL_FILE_OFF+30,0x208+32*44):
            bad=bytearray(image.d)
            bad[off]^=2
            self.assertFalse(gapless_v3.verify_layout(stock,firmware.Image(bad),True))

    def test_mp3_ring_under_load(self):
        """Fill, wrap and drain all four segments while both output buffers are live."""
        _, image, *_ = firmware.compose(dict(firmware.DEFAULT,gaplessPlayback=True))
        m=native_v3.Machine(33,0,image)
        m.load(gl.GL_SLOT)
        cpu=m.cpu
        for name in ('DelayUs','MBX_CMD','MBX_DAT'):
            addr=gl.F[name]
            cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(),begin=addr,end=addr)
        src=0x03041000
        bbs=gl.G['BBS']
        cpu.mem_write(gl.G['TOGGLE'],b'\0')
        buffers=(gl.G['BUF_A'],gl.G['BUF_B'])
        active=bytes([0x72])*9216
        for dest in buffers:
            cpu.mem_write(dest,active)
        m.call(gl.EXPORT['BufReset'])
        m.write32(gl.GLB+0x28,gl.MP3_EXTRA)
        m.write32(gl.GLB+12,1)
        m.write32(bbs+12,16)
        m.write32(bbs+0x1c,src)
        m.write32(bbs+0x20,1152)
        m.write32(gl.G['AO']+16,0)
        blocks=[bytes([i])*4608 for i in range(100)]
        capacity=(gl.RSIZE+gl.MP3_EXTRA)//4616
        self.assertGreaterEqual(capacity,31)
        m.write32(bbs+0x20,1153)
        m.write32(bbs+0x24,1)
        m.call(gl.EXPORT['Prefetch'])
        self.assertEqual(m.read32(gl.GLB+8),0)
        m.write32(bbs+0x20,1152)
        written=0
        for read,expected in enumerate(blocks):
            while written<len(blocks):
                cpu.mem_write(src,blocks[written])
                m.write32(bbs+0x24,1)
                m.call(gl.EXPORT['Prefetch'],limit=80000)
                if written-read==capacity:
                    self.assertEqual(m.read32(bbs+0x24),1)
                    break
                written+=1
            self.assertEqual(m.read32(gl.GLB+8),4616*(written-read))
            for dest in buffers:
                self.assertEqual(cpu.mem_read(dest,9216),active)
            cpu.reg_write(UC_ARM_REG_R1,src-8)
            cpu.reg_write(UC_ARM_REG_R2,src-4)
            self.assertEqual(m.call(gl.EXPORT['ShimMp3'],10,limit=80000),1)
            dest=buffers[read%2]
            self.assertEqual((m.read32(src-8),m.read32(src-4)),(dest,1152))
            self.assertEqual(cpu.mem_read(dest,4608),expected)
            cpu.mem_write(dest,active)
        self.assertEqual(m.read32(gl.GLB+8),0)

    def test_mp3_transition_and_fallback(self):
        """Run the real service loop, substituting only external storage and decoder I/O."""
        _, image, *_ = firmware.compose(dict(firmware.DEFAULT,gaplessPlayback=True))
        pcm=0x0103e1a0
        for extension,rate,marker,ptr,count in (
                (b'MP3',44100,True,pcm,1152), (b'MP3',44100,False,pcm,1152),
                (b'MP3',44100,True,0,1152), (b'MP3',44100,True,pcm,0),
                (b'MP3',48000,True,pcm,1152), (b'WAV',44100,False,0,0)):
            with self.subTest(extension=extension,rate=rate,marker=marker,ptr=ptr,count=count):
                # GL_Park uses the Cortex-M interrupt mask during a decoder switch.
                with patch.object(native_v3,'UC_MODE_THUMB',native_v3.UC_MODE_THUMB|UC_MODE_MCLASS):
                    m = native_v3.Machine(33,0,image)
                m.load(gl.GL_SLOT)
                cpu = m.cpu
                cpu.mem_map(gl.MP3_ID3_BYTES & ~0xfff,0x1000)
                m.write32(gl.MP3_ID3_BYTES,86915)
                ti = 0x0303d000
                pl, bbs = gl.G['PL'], gl.G['BBS']
                m.write32(gl.G['MS']+12,ti)
                for offset,value in ((0,55069),(4,53500),(8,44100),(0x9c,16),(0x10,2),(0x1c,2)):
                    m.write32(ti+offset,value)
                m.write32(pl,0x10002)
                cpu.mem_write(pl+0x1c,b'MP3')
                m.write32(gl.GLD,gl.MAGIC)
                m.write32(gl.G['CODEC'],0)
                m.write32(gl.G['CURH'],2)

                def hook(name,fn):
                    addr = gl.F[name]
                    cpu.hook_add(UC_HOOK_CODE,lambda *_:fn(),begin=addr,end=addr)
                def step():
                    m.write32(pl,0x20002)
                    cpu.mem_write(pl+0x1c,extension)
                    m.ret()
                def opened():
                    self.assertEqual(m.read32(gl.MP3_ID3_BYTES),0)
                    m.write32(gl.MP3_ID3_BYTES,88377)
                    for offset,value in ((4,334685),(8,320000),(12,16),(16,rate),(20,2)):
                        m.write32(bbs+offset,value)
                    m.write32(bbs+0x1c,ptr)
                    m.write32(bbs+0x20,count)
                    m.write32(bbs+0x24,1)
                    m.ret(1)
                def tick():
                    cpu.reg_write(UC_ARM_REG_SP,native_v3.RETURN)
                    cpu.emu_start(0x03083771,gl.F['LOOP_CONT'],count=10000)
                    self.assertEqual(cpu.reg_read(UC_ARM_REG_PC),gl.F['LOOP_CONT'])
                hook('SELSTEP',step)
                hook('OPEN',opened)
                hook('FOPEN',lambda:m.ret(5))
                kicks=[]
                def kick():
                    kicks.append(True)
                    m.ret()
                hook('MBX_CMD',kick)
                for name in ('SNIFF','MBX_DAT','PENDSV_SET','META','LYRICS','SEND65','CLOSE_CODEC'):
                    hook(name,m.ret)
                tick()
                self.assertEqual((m.read32(pl),m.read32(gl.G['CURH'])),(0x10002,2))
                if extension!=b'MP3':
                    self.assertEqual(m.read32(gl.MP3_ID3_BYTES),86915)
                    self.assertEqual(m.read32(gl.GLD+4),gl.ST_DISABLED)
                    self.assertEqual(m.read32(gl.GLB+0x28),0)
                    continue
                self.assertEqual(m.read32(gl.GLD+4),gl.ST_ARMED)
                self.assertEqual(m.read32(gl.GLB+0x28),gl.MP3_EXTRA)
                m.write32(bbs+0x24,1)
                m.write32(bbs+0x2c,1)
                if marker:
                    m.call(gl.EXPORT['Prefetch'])
                    self.assertEqual(m.read32(gl.GLB+8),8)
                tick()
                compatible = rate==44100
                self.assertEqual(m.read32(gl.MP3_ID3_BYTES),88377)
                self.assertEqual(m.read32(gl.GLD+4),gl.ST_IDLE if compatible else gl.ST_DRAIN)
                self.assertEqual(m.read32(gl.GLB+8),8 if marker else 0)
                self.assertEqual((m.read32(gl.GLB+12),m.read32(gl.GLB+16)),(0,0))
                request=compatible and not (ptr and count)
                self.assertEqual(m.read32(bbs+0x24),int(not request))
                self.assertEqual(m.read32(bbs+0x2c),int(not compatible))
                self.assertEqual(len(kicks),int(request))
                if compatible:
                    self.assertEqual(m.read32(bbs+0x28),int(request))
                self.assertEqual((m.read32(pl),m.read32(gl.G['CURH'])),
                                 (0x20002,5) if compatible else (0x10002,2))
