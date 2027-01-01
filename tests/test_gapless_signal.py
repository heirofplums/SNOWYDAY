"""Check the emulated V3 gapless path against one continuous stereo waveform.

Inject synthetic decoder replies. The ARM routines handle MP3 timing,
buffering, the track switch and the final playback buffer layout.
"""
import math
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_gapless_handoff as handoff
import test_gapless_mp3 as tags
import test_gapless_prebuffer as buffers
import firmware
import gapless_audio as gl
import gapless_flac as flac
import gapless_mp3 as mp
import gapless_v3
import native_v3 as native
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP


def sweep(frames, width=2, rate=44100):
    # A quarter-cycle offset keeps at least one channel audible at every cut.
    data = bytearray()
    phase = 0.0
    amplitude = 3200 << (8 * (width - 2))
    for i in range(frames):
        for v in (math.sin(phase), math.cos(phase)):
            data.extend(round(amplitude * v).to_bytes(width, 'little', signed=True))
        phase += math.tau * (220 + 660 * i / frames) / rate
    return bytes(data)


class ContinuousSignal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.images = {}
        for trim in (False, True):
            image = firmware.stock_image()
            gapless_v3.install(image, [], True, trim)
            cls.images[trim] = image

    def test_wav_short_final_blocks(self):
        expected = sweep(8192)
        for trim, image in self.images.items():
            for tail in (1, 317, 2047):
                with self.subTest(trim=trim, tail=tail):
                    player = buffers.Prebuffer()
                    player.image = image
                    # Split the short packet's header across the ring wrap.
                    player.player(False, gl.RSIZE - (4096 * 4 + 8) - 4)
                    cut = (4096 + tail) * 4
                    player.queue(expected[:4096*4])
                    player.queue(expected[4096*4:cut])
                    player.switch()
                    player.queue(expected[cut:])
                    self.assertEqual(bytes(player.play()), expected)

    def test_flac_24bit_odd_blocks(self):
        rate = 96000
        expected = sweep(8192, 3, rate)
        player = handoff.Handoff()
        player.image = self.images[False]
        m = player.player(codec=6)
        m.cpu.hook_add(UC_HOOK_CODE, lambda *_: m.ret(),
                       begin=gl.F['DelayUs'], end=gl.F['DelayUs'])
        m.write32(player.ti + 8, rate)
        m.write32(player.ti + 0x9c, 24)
        m.write32(player.bbs + 12, 24)
        m.write32(player.bbs + 16, rate)
        m.write32(flac.INFO, rate)
        m.write32(flac.INFO + 8, 24)
        m.write32(flac.TOTAL, 4 * rate)
        player.next_total = 3 * rate
        self.assertEqual(player.tick(), gl.ST_ARMED)

        # Each odd-length stereo packet has two alignment bytes. Poison them
        # so copying either into the waveform would break the comparison.
        pcm = 0x03041000
        for start, end in ((0, 4096), (4096, 4301), (4301, 8192)):
            m.cpu.mem_write(pcm, expected[start*6:end*6] + b'\xde\xad')
            m.cpu.mem_write(player.bbs + 28, struct.pack('<5I', pcm, end-start, 1, 0, 0))
            m.call(gl.EXPORT['Prefetch'], limit=180000)
            if end == 4301:
                m.write32(flac.CURSOR, 4 * rate)
                m.write32(player.bbs + 0x24, 1)
                m.write32(player.bbs + 0x2c, 1)
                self.assertEqual(player.tick(), gl.ST_IDLE)
        output = bytearray()
        for _ in range(3):
            m.cpu.reg_write(UC_ARM_REG_R1, pcm - 8)
            m.cpu.reg_write(UC_ARM_REG_R2, pcm - 4)
            self.assertEqual(m.call(gl.EXPORT['ShimFlac'], 10, limit=180000), 1)
            output.extend(m.cpu.mem_read(m.read32(pcm - 8), 6 * m.read32(pcm - 4)))
        self.assertEqual(m.read32(gl.GLB + 8), 0)
        self.assertEqual(bytes(output), expected)

    def test_mp3_timing_and_handoff(self):
        for trim, image in self.images.items():
            # Last packet has 97 samples or the entire packet is padding.
            for padding in (1584, 1722):
                with self.subTest(trim=trim, padding=padding):
                    self.check_mp3(image, padding)

    def check_mp3(self, image, padding):
        decoder = tags.MP3()
        decoder.load_player(image)
        player = buffers.Prebuffer()
        player.m = m = decoder.m
        frames, delay = 5, 576
        size = 417 * (frames + 1)
        audible = frames * mp.SAMPLES - delay - padding
        expected = sweep(2 * audible)
        header = tags.tag(frames=frames, size=size, delay=delay, padding=padding)
        next_id3 = 65537
        m.write32(gl.G['MS'] + 12, 0x0303d000)
        m.write32(gl.GLD, gl.MAGIC)
        for field, value in (('state', gl.ST_ARMED), ('rate', 44100), ('bps', 16),
                             ('ch', 2), ('h2', 2), ('size', size + next_id3)):
            m.write32(gl.GLD + gl.OFF[field], value)
        m.write32(gl.GLB + 12, 1)
        m.write32(gl.GLB + 0x28, gl.MP3_EXTRA)
        for addr in (gl.GLB, gl.GLB + 4):
            m.write32(addr, gl.RSIZE + gl.MP3_EXTRA - 4)
        m.write32(decoder.b + 0x34, size + m.read32(gl.MP3_ID3_BYTES))
        for name in ('CLOSE_CODEC', 'SEND65', 'PENDSV_SET', 'META', 'LYRICS'):
            address = gl.F[name]
            m.cpu.hook_add(UC_HOOK_CODE, lambda *_: m.ret(1), begin=address, end=address)

        for track in range(2):
            # Use nonzero padding to catch even a one-sample trim error.
            start = track * audible * 4
            audio = expected[start:start + audible * 4]
            data = (b'\x55' * 4 * (delay + mp.DELAY) + audio +
                    b'\xaa' * 4 * (padding - mp.DELAY))
            if track == 0:
                decoder.reply(0, header)
                m.call(gl.EXPORT['Prefetch'])
            else:
                # Let the music loop discover EOF. Pause at OPEN and inject
                # the new decoder's first reply on a separate interrupt stack.
                player.queue(b'')
                m.cpu.reg_write(UC_ARM_REG_SP, native.RETURN - 0x400)
                m.cpu.emu_start(0x03083771, gl.F['OPEN'], count=10000)
                self.assertEqual(m.cpu.reg_read(UC_ARM_REG_PC), gl.F['OPEN'])
                self.assertEqual(m.read32(gl.MP3_ID3_BYTES), 0)
                service = m.cpu.context_save()
                m.write32(gl.MP3_ID3_BYTES, next_id3)
                decoder.reply(0, header)
                m.cpu.context_restore(service)
                m.ret(1)
                m.cpu.emu_start(m.cpu.reg_read(UC_ARM_REG_PC) | 1, gl.F['LOOP_CONT'], count=10000)
                self.assertEqual(m.cpu.reg_read(UC_ARM_REG_PC), gl.F['LOOP_CONT'])
                self.assertEqual(m.read32(gl.GLD + 4), gl.ST_IDLE)
            block = mp.SAMPLES * 4
            for i in range(frames):
                m.cpu.mem_write(mp.PCM, data[i*block:(i+1)*block])
                decoder.reply(i + 1)
                m.call(gl.EXPORT['Prefetch'], limit=180000)
        self.assertEqual(bytes(player.play()), expected)


if __name__ == '__main__':
    unittest.main()
