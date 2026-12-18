"""Exercise the actual V3 ring and service loop with synthetic stereo PCM."""
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import firmware
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4,
                               UC_ARM_REG_SP)
import gapless_audio as gl
import native_v3 as native


def stereo(left, right):
    return struct.pack('<hh', left, right)


class Prebuffer(unittest.TestCase):
    pcm = 0x03041000
    bbs = gl.G['BBS']

    @classmethod
    def setUpClass(cls):
        cls.image = firmware.compose(dict(firmware.DEFAULT, gaplessPlayback=True,
                                          trimSilence=True))[1]

    def player(self, mp3=True, start=0):
        with patch.object(native, 'UC_MODE_THUMB', native.UC_MODE_THUMB | UC_MODE_MCLASS):
            self.m = m = native.Machine(33, 0, self.image)
        m.load(gl.GL_SLOT)
        m.cpu.mem_map(gl.MP3_ID3_BYTES & ~0xfff, 4096)
        self.wakes = 0

        def service(cpu, address, size, data):
            if address == gl.F['PENDSV_SET']:
                self.wakes += 1
            m.ret(1)

        for name in ('CLOSE_CODEC', 'SEND65', 'OPEN', 'PENDSV_SET', 'META', 'LYRICS',
                     'MBX_CMD', 'MBX_DAT', 'DelayUs'):
            a = gl.F[name]
            m.cpu.hook_add(UC_HOOK_CODE, service, begin=a, end=a)
        m.write32(gl.G['MS']+12, 0x0303d000)
        m.write32(gl.GLD, gl.MAGIC)
        m.write32(gl.G['CODEC'], 0 if mp3 else 3)
        m.write32(gl.GLB, start)
        m.write32(gl.GLB+4, start)
        m.write32(gl.GLB+0x28, gl.MP3_EXTRA if mp3 else 0)
        m.write32(gl.GLB+12, 1)
        for name, value in [('state',gl.ST_ARMED), ('rate',44100), ('bps',16),
                            ('ch',2), ('h2',2), ('codec',0 if mp3 else 3)]:
            m.write32(gl.GLD+gl.OFF[name], value)
        m.cpu.mem_write(self.bbs+4, struct.pack('<5I', 10000, 320000, 16, 44100, 2))
        return m

    def queue(self, data):
        if data:
            self.m.cpu.mem_write(self.pcm, data)
        self.m.cpu.mem_write(self.bbs+28, struct.pack('<5I', self.pcm, len(data)//4,
                                                     1, 0, int(not data)))
        self.m.call(gl.EXPORT['Prefetch'], limit=180000)

    def switch(self, marker=True):
        m = self.m
        if marker:
            self.queue(b'')
        m.write32(gl.GLD+4, gl.ST_SWITCH)
        m.write32(self.bbs+32, 0)
        m.cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
        m.cpu.emu_start(0x03083771, gl.F['LOOP_CONT'], count=10000)
        self.assertEqual(m.read32(gl.GLD+4), gl.ST_IDLE)
        self.assertEqual(m.read32(gl.GLB+12), gl.HEAD_BLOCKS+2)

    def play(self, sizes=None):
        m = self.m
        result = bytearray()
        while m.read32(gl.GLB+8):
            before = m.read32(gl.GLB+8)
            m.cpu.reg_write(UC_ARM_REG_R1, self.pcm-8)
            m.cpu.reg_write(UC_ARM_REG_R2, self.pcm-4)
            self.assertEqual(m.call(gl.EXPORT['ShimWav'], 10, limit=180000), 1)
            if sizes is not None:
                sizes.append(m.read32(self.pcm-4))
            result.extend(m.cpu.mem_read(m.read32(self.pcm-8), 4*m.read32(self.pcm-4)))
            self.assertLess(m.read32(gl.GLB+8), before)
        return result

    def test_b_queued_behind_a_and_next_reply_left_in_mailbox(self):
        m = self.player()
        a = stereo(42, -2)*1152
        self.queue(a)
        self.switch()
        head = [stereo(i+1, -1)*(47 if not i else 1152) for i in range(gl.HEAD_BLOCKS)]
        for block in head:
            self.queue(block)
        self.assertEqual(m.read32(gl.GLB+12), 0)
        self.queue(a)
        self.assertEqual(m.read32(self.bbs+36), 1)
        self.assertEqual(self.play(), a+b''.join(head))

    def test_lossless_edges_wrap_preserve_quiet_channels_and_internal_rest(self):
        for marker in (True, False):
            self.player(False, gl.RSIZE-4)
            a = stereo(0, 1)*400
            b = stereo(-1, 0)*300
            pause = bytes(4096)
            for block in (a, pause, a+bytes(200), pause, pause):
                self.queue(block)
            self.switch(marker)
            self.queue(pause)
            self.queue(bytes(200)+b)
            self.queue(pause)
            self.queue(a)
            self.assertEqual(self.play(), a+pause+a+b+pause+a)

    def test_match_requires_two_abrupt_compatible_edges(self):
        a = stereo(-8400, -2300)*460
        residue = stereo(8, -4)*(2304-460)
        b = stereo(-8800, -2000)*105
        prefix = bytes(640)+stereo(40, 30)*(1152-105-160)
        for start in (gl.SEG1-4, gl.RSIZE-4, gl.RSIZE+gl.MP3_EXTRA-4):
            self.player(True, start)
            self.queue((a+residue)[:4608])
            self.queue((a+residue)[4608:])
            self.switch()
            self.queue(prefix+b)
            self.assertEqual(self.play(), a+b)
        for head in (prefix+stereo(-8800, 3500)*105, prefix+stereo(530,-5)*105,
                     stereo(1,0)+prefix[4:]+b):
            self.player()
            self.queue((a+residue)[:4608])
            self.queue((a+residue)[4608:])
            self.switch()
            self.queue(head)
            self.assertEqual(self.play(), a+residue+head)

    def test_short_next_track_keeps_eof_until_queue_drains(self):
        m = self.player()
        a = stereo(42, -2)*1152
        self.queue(a)
        self.switch()
        self.queue(a)
        self.queue(b'')
        self.assertEqual(m.read32(gl.GLB+12), 0)
        self.assertEqual(self.play(), a+a)
        self.assertEqual(m.read32(self.bbs+44), 1)

    def test_pending_refill_waits_for_next_file_commit(self):
        m = self.player(False)
        block = stereo(24, -3)*512
        self.queue(block)
        self.switch()
        m.write32(gl.GLD+4, gl.ST_SWITCH)
        self.queue(block)
        self.assertEqual(m.read32(self.bbs+36), 1)
        self.assertEqual(m.read32(gl.GLB+8), len(block)+8)
        m.write32(gl.GLD+4, gl.ST_IDLE)
        m.call(gl.EXPORT['Prefetch'], limit=90000)
        self.assertEqual(self.play(), block+block)

    def test_tick_recovers_reply_before_native_refill_arms_wait(self):
        m = self.player()
        m.load(42)  # V3 MP3 reader
        cpu, ao = m.cpu, gl.G['AO']
        m.write32(gl.G['VT_PENDSV'], gl.EXPORT['PendSV'] | 1)
        m.write32(gl.GLD+4, gl.ST_IDLE)
        m.write32(gl.GLB+12, 0)  # the queue has drained after the join
        m.write32(ao+0x10, 1)
        m.write32(ao+0x14, 1)
        cpu.mem_write(self.bbs+28, struct.pack('<5I', self.pcm, 1152, 0, 1, 0))
        cpu.mem_write(self.pcm, stereo(42, -2)*1152)

        # Interrupt the real refill after it returned WAIT, just before
        # the caller subscribes to the decoder's completion interrupt.
        cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
        cpu.reg_write(UC_ARM_REG_LR, native.RETURN | 1)
        cpu.emu_start(gl.EXPORT['PendSV'] | 1, 0x03064476, count=20000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x03064476)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 2)
        interrupted = cpu.context_save()
        reply = 0x03045000
        cpu.mem_write(reply, bytes(cpu.mem_read(self.bbs, 48)))
        cpu.reg_write(UC_ARM_REG_R4, reply)
        cpu.emu_start(0x03082747, 0x0308278a, count=100)  # V3 block-ready handler
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), 0x0308278a)
        cpu.context_restore(interrupted)
        cpu.emu_start(0x03064477, native.RETURN, count=20000)
        m.check_return(native.RETURN)
        m.call(0x0306422a)  # last DMA interrupt sees a refill already pending
        self.assertEqual([m.read32(ao+i) for i in (0x10, 0x14, 0x18)], [1, 0, 1])
        self.assertEqual(self.wakes, 0)

        cpu.emu_start(0x03083771, gl.F['LOOP_CONT'], count=10000)
        self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), gl.F['LOOP_CONT'])
        self.assertEqual(self.wakes, 1)
        self.assertEqual([m.read32(self.bbs+i) for i in (28, 32, 36, 40)],
                         [self.pcm, 1152, 1, 0])

    def test_prefetch_catches_reply_just_before_subscribing(self):
        m = self.player()
        pcm = stereo(380, -920)*1152
        m.cpu.mem_write(self.pcm, pcm)
        m.cpu.mem_write(self.bbs+28, struct.pack('<5I', self.pcm, 1152, 0, 1, 0))
        wait = gl.G['AO']+0x18
        replies = []

        def reply(cpu, access, address, size, value, data):
            if value and not replies:
                replies.append(m.read32(wait))
                cpu.mem_write(self.bbs+36, struct.pack('<II', 1, 0))

        m.cpu.hook_add(UC_HOOK_MEM_WRITE, reply, begin=wait, end=wait)
        m.call(gl.EXPORT['Prefetch'], limit=180000)
        self.assertEqual(replies, [0])
        self.assertEqual(self.play(), pcm)
        self.assertEqual(m.read32(self.bbs+36), 0)
        self.assertEqual(m.read32(self.bbs+40), 1)

    def test_retry_only_services_active_player_with_a_ready_reply(self):
        m = self.player()
        ao = gl.G['AO']
        m.write32(gl.GLD+4, gl.ST_IDLE)
        m.write32(gl.GLB+12, 0)
        m.write32(gl.GLB+8, 4616)  # bypass unrelated arming
        m.write32(gl.G['VT_PENDSV'], gl.EXPORT['PendSV'] | 1)
        m.write32(ao+0x10, 1)
        m.write32(ao+0x18, 1)
        m.write32(self.bbs+36, 1)

        def tick():
            m.cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
            m.cpu.emu_start(0x03083771, gl.F['LOOP_CONT'], count=10000)

        for address, blocked in ((ao+8, 1), (ao+8, 1<<16), (gl.GLB+16, 1),
                                 (ao+0x10, 0), (ao+0x18, 0),
                                 (self.bbs+36, 0), (self.bbs+40, 1),
                                 (gl.G['VT_PENDSV'], gl.F['REFILL'] | 1)):
            value = m.read32(address)
            m.write32(address, blocked)
            tick()
            self.assertEqual(self.wakes, 0, hex(address))
            m.write32(address, value)
        m.write32(self.bbs+40, 1)
        m.write32(self.bbs+44, 1)  # native EOF can still have request=1
        tick()
        self.assertEqual(self.wakes, 1)

    def test_short_mp3_packets_share_the_output_buffer(self):
        # LAME boundary, untagged boundary, two tiny packets and a full one.
        for lengths, expected in (((1105,47),[1152]), ((445,95),[540]),
                                  ((97,47,1152),[640,656]), ((47,1152),[576,623])):
            for boundary in (gl.SEG1,gl.RSIZE,gl.RSIZE+gl.MP3_SEG,gl.RSIZE+gl.MP3_EXTRA):
                # Make the header following the first packet straddle this boundary.
                m = self.player(True,boundary-lengths[0]*4-12)
                pcm = [stereo(5000+i,-9000+i)*n for i,n in enumerate(lengths)]
                self.queue(pcm[0])
                self.switch()
                for data in pcm[1:]:
                    self.queue(data)
                sizes = []
                self.assertEqual(self.play(sizes), b''.join(pcm))
                self.assertEqual(sizes, expected)
                self.assertEqual(m.read32(gl.GLB+0x58),0)

    def test_short_packet_does_not_consume_compressed_rest(self):
        self.player()
        a,b = stereo(9,4)*97, stereo(3,1)*1152
        self.queue(a)
        self.queue(bytes(4608))
        self.queue(b)
        self.assertEqual(self.play(), a+bytes(4608)+b)

    def test_pending_partial_is_cleared_when_playback_stops(self):
        m = self.player()
        self.queue(stereo(8,-3)*47)
        self.queue(stereo(1,-1)*1152)
        m.cpu.reg_write(UC_ARM_REG_R1,self.pcm-8)
        m.cpu.reg_write(UC_ARM_REG_R2,self.pcm-4)
        self.assertEqual(m.call(gl.EXPORT['ShimMp3'],10,limit=90000),1)
        self.assertEqual(m.read32(gl.GLB+0x58),623)
        m.call(gl.EXPORT['BufReset'])
        self.assertEqual(m.read32(gl.GLB+0x58),0)
        self.assertEqual(m.read32(gl.GLB+8),0)

    def test_oversized_flac_replies_stay_available_for_native_split(self):
        for count in (4608,4609,8192):
            m = self.player(False)
            m.write32(gl.G['CODEC'],6)
            pcm = stereo(1100,-3200)*count
            self.queue(pcm)
            if count==4608:
                self.assertEqual(self.play(),pcm)
            else:
                self.assertEqual(m.read32(gl.GLB+8),0)
                self.assertEqual(m.read32(self.bbs+36),1)
                self.assertEqual(m.read32(self.bbs+32),count)

    def test_eq_matches_continuous_stock_audio_for_partial_blocks(self):
        # Run V3's complete EQ dispatch, including both filter stages and
        # both stereo channels, with non-trivial gain and filter history.
        def process(image, segments):
            m = native.Machine(33,0,image)
            m.load(37)
            cpu = m.cpu
            pcm = gl.G['BUF_A']
            m.write32(gl.G['MS']+12,0x03042000)
            cpu.mem_write(0x03039684, bytes((1,1,0)))
            cpu.mem_write(0x03039fa4, bytes([1])*31)
            cpu.mem_write(0x03039fa4+10, bytes(1))
            cpu.mem_write(0x03039fa4, bytes(1))
            filters, bands = 0x0300b7e0, 0x0300bb30
            cpu.mem_write(filters,bytes(0x350))
            cpu.mem_write(bands,bytes(0x348))
            cpu.mem_write(filters+0x2a0,struct.pack('<hh',512,-256))
            cpu.mem_write(filters+0x2f4,struct.pack('<hh',384,192))
            cpu.mem_write(filters+0x348,struct.pack('<h',5000))
            cpu.mem_write(bands+0x148,struct.pack('<iiiii',918,64,24,40,-100))
            source = struct.pack('<2304i',*((i*65537%1000000)-500000 for i in range(2304)))
            out = bytearray()
            for count in segments:
                cpu.mem_write(pcm,source[len(out):len(out)+8*count]+b'Z'*64)
                cpu.reg_write(UC_ARM_REG_R1,count)
                m.call(0x03084642,pcm,limit=800000)
                self.assertEqual(cpu.mem_read(pcm+8*count,64),b'Z'*64)
                out.extend(cpu.mem_read(pcm,count*8))
            self.assertNotEqual(out,source)
            return out,cpu.mem_read(filters,0x2a0),cpu.mem_read(bands,0x140)
        expected = process(firmware.stock_image(),[1152])
        for parts in ([1152],[540,612],[1105,47],[445,95,612],list(range(1,9))+[1116]):
            self.assertEqual(process(self.image,parts), expected)
