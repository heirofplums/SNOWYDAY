"""Drive both actual AP mailbox patches and the V3 module 73 refill."""
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from firmware import stock_image
from unicorn import UC_HOOK_CODE, UC_MODE_MCLASS
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R7, UC_ARM_REG_PC,
                               UC_ARM_REG_SP)
import gapless_audio as gl
import gapless_mp3 as mp
import gapless_v3
import native_v3 as native


def tag(identifier=b'Info', encoder=b'LAME3.100', delay=576, padding=1584,
        frames=155, size=65200, flags=15, side=0, encoder_size=None):
    data = bytearray(192)
    data[:4] = bytes.fromhex('fffb9000')
    data[4] = side
    struct.pack_into('>4sIII', data, 36, identifier, flags, frames, size)
    data[156:165] = encoder
    data[177:180] = ((delay << 12) | padding).to_bytes(3, 'big')
    struct.pack_into('>I', data, 184, size if encoder_size is None else encoder_size)
    crc = 0
    for byte in data[:190]:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xa001 if crc & 1 else 0)
    struct.pack_into('>H', data, 190, crc)
    return bytes(data)


def ape(payload=0, *, header=False, id3v1=False, version=2000, flags=0, size=None):
    def record(bits):
        return struct.pack('<8sIIIIQ', b'APETAGEX', version,
                           payload+32 if size is None else size, 0, bits, 0)
    start = record(0xa0000000) if header else b''
    end = b'TAG' + bytes(125) if id3v1 else b''
    return start + bytes(payload) + record(flags | (0x80000000 if header else 0)) + end


class MP3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = stock_image()
        gapless_v3.install(cls.image, [], True, False)

    def setUp(self):
        self.load_player(self.image)

    def load_player(self, image):
        with patch.object(native, 'UC_MODE_THUMB', native.UC_MODE_THUMB | UC_MODE_MCLASS):
            m = self.m = native.Machine(33, 0, image)
        m.load(gl.GL_SLOT)
        cpu = self.cpu = m.cpu
        cpu.mem_map(0x01000000, 0x50000)
        m.load(73)
        self.b = gl.G['BBS']
        self.w = m.write32
        self.r = m.read32
        cpu.mem_write(gl.G['PL'] + 0x1c, b'MP3')
        cpu.mem_write(self.b + 4, struct.pack('<5I', 4075, 128000, 16, 44100, 2))
        self.w(self.b + 0x34, 65245)
        self.w(gl.MP3_ID3_BYTES, 45)
        self.w(mp.STREAM, mp.INPUT)
        self.w(mp.STREAM + 4, mp.INPUT + mp.CAPACITY)
        self.w(mp.STREAM + 20, mp.INPUT)
        self.w(mp.STREAM + 24, mp.INPUT + 417)
        self.requests = []
        for name in ('DelayUs', 'MBX_CMD', 'MBX_DAT'):
            a = gl.F[name]
            def stub(uc, addr, *_):
                if addr == gl.F['MBX_CMD']:
                    self.requests.append(uc.reg_read(UC_ARM_REG_R0))
                m.ret()
            cpu.hook_add(UC_HOOK_CODE, stub, begin=a, end=a)

    def run_hook(self, addr, r0, r4, r5):
        cpu = self.cpu
        cpu.reg_write(UC_ARM_REG_R0, r0)
        cpu.reg_write(UC_ARM_REG_R4, r4)
        cpu.reg_write(UC_ARM_REG_R5, r5)
        cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
        cpu.emu_start(addr | 1, addr + 4, count=25000)
        self.m.check_return(addr + 4)

    def reply(self, index, header=None, count=1152, cursor=None):
        if header is not None:
            self.cpu.mem_write(mp.INPUT, header)
        self.w(mp.INDEX, index)
        self.w(mp.CURSOR, max(index, 1)*1152 if cursor is None else cursor)
        self.cpu.mem_write(self.b + 28, struct.pack('<5I', mp.PCM, count, 0, 1, 0))
        self.run_hook(mp.BLOCK if index else mp.OPEN, self.b, 1, 0)
        self.assertEqual(self.r(self.b + 36), 1)
        return self.r(self.b + 32)

    def probe_footer(self, data, *, short_read=False, scan_id3=False):
        """Run V3 module 73 from preparse entry through rewind and first read."""
        length, seek, read = 0x0104ff00, 0x0104ff10, 0x0104ff20
        self.w(0x010220f8, length | 1)
        self.w(0x010220ec, seek | 1)
        self.w(0x010220e8, read | 1)
        pos, seeks, reads = 0, [], []

        def file_service(cpu, addr, *_):
            nonlocal pos
            r0, r1 = cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)
            if addr == length:
                return self.m.ret(len(data))
            if addr == seek:
                self.assertEqual(r1, 0)
                self.assertLessEqual(r0, len(data))
                pos = r0
                seeks.append(pos)
                return self.m.ret()
            self.assertEqual(addr, read)
            if len(reads) < 2:
                self.assertEqual(r0, mp.INPUT)
            self.assertLessEqual(r1, mp.CAPACITY)
            reads.append(r1)
            size = r1-1 if short_read and len(reads) == 1 else r1
            chunk = data[pos:pos+size]
            cpu.mem_write(r0, chunk)
            pos += len(chunk)
            self.m.ret(len(chunk))

        hook = self.cpu.hook_add(UC_HOOK_CODE, file_service, begin=length, end=read)
        target = 0x01004a4a if scan_id3 else 0x01004874
        if scan_id3:
            self.w(gl.MP3_ID3_BYTES, 0)
            log = self.cpu.hook_add(UC_HOOK_CODE, lambda *_: self.m.ret(),
                                    begin=0x0100099e, end=0x0100099e)
        try:
            self.cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
            self.cpu.emu_start(0x010047d9, target, count=50000)
        finally:
            self.cpu.hook_del(hook)
            if scan_id3:
                self.cpu.hook_del(log)
        self.assertEqual(self.cpu.reg_read(UC_ARM_REG_PC), target)
        self.assertEqual(seeks[:2], [max(0, len(data)-160), 0])
        self.assertEqual(reads[:2], [160, 2048])
        if scan_id3:
            return self.r(mp.TRAILER_BYTES)
        self.assertEqual(self.cpu.reg_read(UC_ARM_REG_R7), 0x010220ec)
        self.assertEqual(self.cpu.mem_read(mp.INPUT, min(len(data), mp.CAPACITY)),
                         data[:mp.CAPACITY])
        return self.r(mp.TRAILER_BYTES)

    def test_installed_self_check(self):
        mp.verify(self.image, native)

    def test_tag_skip_once_and_audio_boundaries(self):
        self.assertEqual(self.reply(0, tag()), 1152)
        self.assertEqual(self.r(mp.CURSOR), 0)
        self.assertEqual(self.m.call(gl.EXPORT['ShimMp3'], 10), 2)
        self.assertEqual(self.requests, [4])
        self.assertEqual(self.r(mp.STATE + 4), 0)
        self.assertEqual(self.r(self.b + 36), 0)
        self.assertEqual(self.r(self.b + 40), 1)
        first = self.reply(1)
        self.assertEqual(first, 47)
        self.assertEqual(self.r(self.b + 28), mp.PCM + 1105*4)
        # Copy via the real prefetcher, checking the pointer shift is
        # respected by both the queue writer and the playback reader.
        samples = struct.pack('<1152I', *range(1152))
        self.cpu.mem_write(mp.PCM, samples)
        self.w(gl.GLB + 12, 1)
        self.m.call(gl.EXPORT['Prefetch'])
        self.assertEqual(self.requests, [4, 4])
        self.cpu.reg_write(UC_ARM_REG_R1, 0x03041000)
        self.cpu.reg_write(UC_ARM_REG_R2, 0x03041004)
        self.assertEqual(self.m.call(gl.EXPORT['ShimMp3'], 10), 1)
        self.assertEqual(self.r(0x03041004), first)
        self.assertEqual(self.cpu.mem_read(self.r(0x03041000), 4*first), samples[1105*4:])
        self.assertEqual([self.reply(i) for i in range(2, 155)], [1152]*153)
        self.assertEqual(self.reply(155), 97)
        self.assertEqual(self.r(mp.STATE), 0)

    def test_stages_first_music_packet_while_previous_track_drains(self):
        # Enter the actual service loop with the decoder parked at EOF.
        # OPEN returns the same tagged reply we prepared in the mailbox.
        ti = 0x0303d000
        self.w(gl.G['MS'] + 12, ti)
        self.w(ti, 4075)
        self.w(gl.GLD, gl.MAGIC)
        for field, value in (('state', gl.ST_SWITCH), ('rate', 44100),
                             ('bps', 16), ('ch', 2), ('h2', 2), ('size', 65245)):
            self.w(gl.GLD + gl.OFF[field], value)
        self.w(gl.GLB + 8, 4616)
        self.w(gl.GLB + 0x28, gl.MP3_EXTRA)
        self.w(self.b, 4048)
        self.reply(0, tag())
        self.assertEqual(self.r(mp.STATE + 4), 1)
        for name in ('CLOSE_CODEC', 'SEND65', 'OPEN', 'PENDSV_SET', 'META', 'LYRICS'):
            addr = gl.F[name]
            self.cpu.hook_add(UC_HOOK_CODE, lambda *_: self.m.ret(1), begin=addr, end=addr)
        self.cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
        self.cpu.emu_start(0x03083771, gl.F['LOOP_CONT'], count=10000)
        self.assertEqual(self.r(gl.GLD + gl.OFF['state']), gl.ST_IDLE)
        self.assertEqual(self.r(gl.GLB + 8), 4616)
        self.assertEqual(self.r(mp.STATE + 4), 0)
        self.assertEqual(self.r(self.b + 36), 0)
        self.assertEqual(self.r(self.b + 40), 1)
        self.assertEqual(self.requests, [4])
        self.assertEqual(self.reply(1), 47)

    def test_chained_vbr_stale_clock_and_two_block_padding(self):
        self.w(self.b, 4048)
        self.w(gl.GLD + 4, gl.ST_SWITCH)
        self.w(gl.GLB + 12, 1)
        self.reply(0, tag(b'Xing', b'Lavc62.28', padding=1722))
        self.m.call(gl.EXPORT['Prefetch'])
        self.assertEqual(self.requests, [4])
        self.assertEqual(self.r(gl.GLB + 8), 0)
        self.assertEqual(self.reply(1), 47)
        self.w(mp.STATE + 16, 153)
        self.assertEqual(self.reply(154), 1111)
        self.reply(155, cursor=155*1152 - 17)
        self.m.call(gl.EXPORT['Prefetch'])
        self.assertEqual(self.requests, [4, 4])
        self.assertEqual(self.r(gl.GLB + 8), 0)
        self.assertEqual(self.r(mp.STATE + 4), 0)

    def test_unknown_tags_and_invalid_boundaries_stay_untouched(self):
        corrupt = tag()[:-1] + b'\0'
        for data in (bytes(192), corrupt, tag(b'VBRI'), tag(encoder=b'Unknown!!'),
                     tag(delay=0), tag(delay=623), tag(padding=528), tag(padding=2833),
                     tag(size=65201), tag(frames=0), tag(frames=0xffffffff),
                     tag(side=1), tag(flags=3)):
            with self.subTest(header=data[36:52], delay=data[177:180]):
                self.w(mp.GUARD, 1)
                self.w(mp.STATE, 155)
                self.w(mp.STATE + 4, 1)
                self.reply(0, data)
                self.assertEqual(self.r(mp.STATE), 0)
                self.assertEqual(self.r(mp.STATE + 4), 0)
                self.assertEqual(self.r(mp.GUARD), 0)
                self.assertEqual(self.r(mp.CURSOR), 1152)
                self.assertEqual(self.reply(1), 1152)
                self.assertEqual(self.r(self.b + 28), mp.PCM)

    def test_disabled_resume_cue_and_already_trimmed(self):
        for addr, value in ((gl.PREFERENCE, 1), (self.b, 150),
                            (self.b + 0x38, 1234), (gl.G['PL'] + 0x44, 1),
                            (mp.STREAM + 20, mp.INPUT + 1),
                            (mp.STREAM + 4, mp.INPUT + 80),
                            (self.b + 12, 24), (self.b + 20, 1)):
            with self.subTest(addr=hex(addr)):
                before = self.r(addr)
                self.w(addr, value)
                self.reply(0, tag())
                self.assertEqual(self.r(mp.STATE), 0)
                self.assertEqual(self.reply(1), 1152)
                self.w(addr, before)
        self.reply(0, tag(), count=47)
        self.assertEqual(self.r(mp.STATE), 0)
        self.reply(0, tag(), cursor=0)
        self.assertEqual(self.r(mp.STATE), 0)

    def test_seeking_or_partial_output_cancels_compensation(self):
        for idx, count, cursor in ((12,1152,12*1152), (1,1152,2111), (1,47,1152)):
            self.reply(0, tag())
            self.assertEqual(self.r(mp.GUARD), 1)
            self.assertEqual(self.reply(idx, count=count, cursor=cursor), count)
            self.assertEqual(self.r(self.b + 28), mp.PCM)
            self.assertEqual(self.r(mp.STATE), 0)
            self.assertEqual(self.r(mp.GUARD), 0)

    def test_guard_never_writes_past_input_or_twice(self):
        data = mp.STREAM - 0x3c
        self.reply(0, tag())
        baseline = b'\xa5'*(mp.CAPACITY + 8)
        self.cpu.mem_write(mp.INPUT, baseline)
        for pointer, count in ((mp.INPUT + 4, 2000), (mp.INPUT, 0), (mp.INPUT, 2048),
                               (mp.INPUT, 2041)):
            self.w(data, pointer)
            self.run_hook(mp.REFILL, count, data, 0)
            self.assertEqual(self.r(data + 4), count)
            self.assertEqual(self.cpu.mem_read(mp.INPUT, len(baseline)), baseline)
            self.assertEqual(self.r(mp.GUARD), 1)
        self.run_hook(mp.REFILL, 95, data, 1945)
        self.assertEqual(self.r(data + 4), 2048)
        self.assertEqual(self.r(mp.GUARD), 0)
        self.run_hook(mp.REFILL, 0, data, 800)
        self.assertEqual(self.r(data + 4), 800)
        self.assertEqual(self.cpu.mem_read(mp.INPUT, len(baseline)),
                         baseline[:2040] + bytes(8) + baseline[2048:])

    def test_exact_id3v1_trailer_with_validated_encoder_timing(self):
        for extra in (127, 128, 129):
            self.w(self.b + 0x34, 65245 + extra)
            self.reply(0, tag(padding=576))
            self.assertEqual(self.r(mp.STATE), 155 if extra == 128 else 0)

    def test_ape_trailers_with_and_without_id3v1(self):
        for payload, header, id3 in ((0, False, False), (0, False, True),
                                     (300067, True, True), (2097152, True, False)):
            trailer = ape(payload, header=header, id3v1=id3)
            with self.subTest(extra=len(trailer)):
                data = bytes(65245) + trailer
                self.assertEqual(self.probe_footer(data), len(trailer))
                # Preserve the decoder's view of APE-only tags and seek offsets.
                self.assertEqual(self.r(gl.MP3_ID3_BYTES+4), 0 if id3 else payload+32)
                self.w(self.b+0x34, len(data))
                self.reply(0, tag(b'Xing'))
                self.assertEqual(self.r(mp.STATE+4), 1)
                self.assertEqual(self.reply(1), 47)
                self.w(mp.STATE+16, 154)
                self.assertEqual(self.reply(155), 97)
                # A file service reporting only the MPEG bytes plus ID3v2
                # must never have the APE count subtracted a second time.
                self.w(self.b+0x34, 65245)
                self.reply(0, tag())
                self.assertEqual(self.r(mp.STATE), 155)

    def test_stacked_id3v2_headers_and_footer_resync(self):
        def id3(version, length, footer=False):
            size = bytes((length >> shift) & 127 for shift in (21, 14, 7, 0))
            fields = bytes((version, 0, 16 if footer else 0)) + size
            return b'ID3' + fields + bytes(length) + (b'3DI' + fields if footer else b'')
        for leading, trailing in (
                (id3(3, 100052) + id3(4, 150052), ape(300067, header=True, id3v1=True)),
                (id3(4, 2000052, footer=True), b'')):
            audio = tag(b'Xing').ljust(65200, b'\0')
            data = leading + audio + trailing
            self.assertEqual(self.probe_footer(data, scan_id3=True), len(trailing))
            self.assertEqual(self.r(gl.MP3_ID3_BYTES), len(leading))
            self.w(self.b+0x34, len(data))
            self.reply(0, audio[:mp.CAPACITY])
            self.assertEqual(self.r(mp.STATE), 155)
            self.assertEqual(self.reply(1), 47)

    def test_ape_preparse_clears_stale_sizes_and_rejects_false_matches(self):
        ok = bytes(65245) + ape(1000, header=True, id3v1=True)
        for trailer in (bytes(160), bytes(1152), ape(version=2001), ape(size=31),
                        ape(size=0x1000021), ape(flags=0x20000000),
                        ape(id3v1=True).replace(b'APETAGEX', b'APETAGEx'),
                        ape(id3v1=True).replace(b'TAG\0', b'tag\0')):
            with self.subTest(extra=len(trailer)):
                self.assertEqual(self.probe_footer(ok), 1192)
                data = bytes(65245) + trailer
                self.assertEqual(self.probe_footer(data), 0)
                self.w(self.b+0x34, len(data))
                self.reply(0, tag())
                self.assertEqual(self.r(mp.STATE), 0)
        self.assertEqual(self.probe_footer(ok, short_read=True), 0)
        self.assertEqual(self.probe_footer(bytes(80)), 0)

    def test_tagged_stream_requires_exact_file_and_encoder_sizes(self):
        data = bytes(65245) + ape(991, header=True, id3v1=True)
        self.assertEqual(self.probe_footer(data), 1183)
        for length, header in ((len(data)+1, tag()), (len(data)-1, tag()),
                               (len(data), tag(encoder_size=65199)), (len(data), tag(frames=3)),
                               (len(data), tag()[:-1] + b'\0'),
                               (len(data), tag(size=0xffffffff)), (44, tag())):
            self.w(self.b+0x34, length)
            self.reply(0, header)
            self.assertEqual(self.r(mp.STATE), 0)
            self.assertEqual(self.reply(1), 1152)

    def test_trim_uses_validated_timing_with_gapless_off(self):
        for gapless in (False, True):
            image = stock_image()
            gapless_v3.install(image, [], gapless, True)
            self.load_player(image)
            self.cpu.mem_write(gl.PREFERENCE, b'\x01')
            self.w(self.b + 0x34, 65245 + 128)
            self.reply(0, tag(padding=576))
            self.assertEqual(self.reply(1), 47)
            self.w(mp.STATE + 16, 154)
            self.assertEqual(self.reply(155), 1105)


if __name__ == '__main__':
    unittest.main()
