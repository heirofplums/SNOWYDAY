"""FLAC handoff checks for ECHO NANO V3, decoder module 78."""
import struct

import gapless_audio as gl


# Shared with the BB decoder. STREAMINFO is copied at 0x01003a2e. The
# cursor counts decoded samples per channel, including a pending split block.
INFO = 0x010529B0
TOTAL = INFO + 0x18
CURSOR = INFO + 0x28


def source():
    """Check the live decoder after opening a track or before prefetching."""
    return f"""
GL_FlacCanJoin:
 {gl.LI('r0', INFO)}
 {gl.LI('r1', gl.G['BBS'])}
 ldr r2, [r0]
 ldr r3, [r1, #0x10]
 cmp r2, #0
 beq flac_no
 cmp r2, r3
 bne flac_no
 ldr r2, [r0, #4]
 ldr r3, [r1, #0x14]
 cmp r2, #2
 bne flac_no
 cmp r2, r3
 bne flac_no
 ldr r2, [r0, #8]
 ldr r3, [r1, #0xc]
 cmp r2, r3
 bne flac_no
 cmp r2, #16
 beq flac_depth_ok
 cmp r2, #24
 bne flac_no
flac_depth_ok:
 ldr r2, [r0, #0xc]
 cmp r2, #16
 blo flac_no
 @ The factory glue splits larger frames before the in-place expansion.
 @ Leave those files on that path rather than queuing raw decoder replies.
 cmp.w r2, #{gl.OUTPUT_FRAMES}
 bhi flac_no
 ldrd r2, r3, [r0, #0x18]
 cmp r3, #15
 bhi flac_no
 orrs.w r1, r2, r3
 beq flac_no
 ldrd r0, r1, [r0, #0x28]
 subs r2, r2, r0
 sbcs r3, r3, r1
 blo flac_no
 movs r0, #1
 bx lr
flac_no:
 movs r0, #0
 bx lr
"""


def fixture(m):
    """Live FLAC state for the V3 activation verifier."""
    if not any(start <= INFO and end >= CURSOR + 7 for start, end, _ in m.cpu.mem_regions()):
        m.cpu.mem_map(INFO & ~0xfff, 0x1000)
    m.cpu.mem_write(INFO, struct.pack('<4I', 44100, 2, 16, 4096))
    m.cpu.mem_write(TOTAL, struct.pack('<Q', 4 * 44100))
    m.cpu.mem_write(CURSOR, struct.pack('<Q', 3 * 44100))
    m.cpu.mem_write(gl.G['BBS'] + 12, struct.pack('<3I', 16, 44100, 2))


def verify(image, native):
    """Run the real STREAMINFO reader and track gate on the compiled image."""
    from unicorn.arm_const import UC_ARM_REG_R1
    from uac_v3 import require

    m = native.Machine(33, 0, image)
    m.cpu.mem_map(0x01000000, 0x60000)
    m.load(78)
    m.load(gl.GL_SLOT)
    fixture(m)
    m.cpu.mem_write(CURSOR, bytes(8))
    context = m.read32(0x01004694)
    gate = gl.EXPORT['FlacCanJoin']
    for samples in (0, 0x1234f6, (1 << 32) + 2, (1 << 36) - 1):
        packed = (44100 << 44) | (1 << 41) | (15 << 36) | samples
        meta = struct.pack('>HH6xQ16x', 4096, 4096, packed)
        m.cpu.mem_write(0x01055000, meta)
        m.cpu.reg_write(UC_ARM_REG_R1, 0x01055000)
        m.call(0x0100399e, context)
        require(m.cpu.mem_read(TOTAL, 8) == struct.pack('<Q', samples),
                'FLAC STREAMINFO sample count changed')
        require(m.call(gate) == int(samples != 0), 'Incorrect FLAC handoff decision')
    for block in (4608, 4609, 8192, 16384):
        m.write32(INFO + 12, block)
        require(m.call(gate) == int(block <= 4608), 'FLAC stereo output buffer limit')
    m.write32(INFO + 12, 4096)
    m.cpu.mem_write(CURSOR, struct.pack('<Q', 1 << 36))
    require(m.call(gate) == 0, 'FLAC handoff beyond stream end')
    m.cpu.mem_write(CURSOR, bytes(8))
    m.write32(gl.G['BBS'] + 16, 48000)
    require(m.call(gate) == 0, 'FLAC format changed before handoff')
