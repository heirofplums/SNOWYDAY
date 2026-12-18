"""Conservative V3 MPEG-1 stereo gapless boundaries.

The first PCM reply from module 73 is the encoded Xing/Info *metadata*
packet. Its libMad cursor already counts 1152 samples, its stream still
points at the metadata frame and the first audio frame follows in RAM.
Check all three before enabling compensation. Neither the decoder nor
the mailbox applies LAME's sample boundaries. The synthesis delay is
529 samples (see FFmpeg libavcodec/mpegaudio.h, MP3_DECODER_DELAY).
"""
from configuration import assemble
from gapless_audio import F, G, GLB, GLD, KICK_US, LI, MP3_ID3_BYTES, PREFERENCE, ST_SWITCH

OPEN, BLOCK = 0x03082736, 0x03082776
PCM, CURSOR, STREAM, INDEX = 0x0103E1A0, 0x010429F8, 0x01042A40, 0x01043BB4
INPUT, CAPACITY = 0x01046050, 2048
REFILL, STUB, GUARD = 0x01002E08, 0x01003208, 0x01003238
STATE = GLB + 0x38  # count, skip current packet, head, tail, last audio index
SAMPLES, DELAY = 1152, 529


def install(patch, export):
    from build_controls_v8 import branch
    # Publish a fully adjusted block before setting ready. No concurrent
    # reader sees a partially updated length or a moved pointer.
    patch('mp3_open', 33, OPEN, '01214162', branch(OPEN, export['Mp3Open'], 'bl'))
    patch('mp3_block', 33, BLOCK, 'c0e90945', branch(BLOCK, export['Mp3Block'], 'bl'))
    # V3 drops the last complete frame when the file has no trailing tag.
    # The first short read with space for MAD_BUFFER_GUARD gets eight zero
    # bytes in the live 2 KiB input buffer. A short read of 2041..2047 bytes
    # waits for the next compaction. The flag is cleared on consumption.
    # Preserve a NUL-terminated filename for the original assertion logger.
    before = rb'..\..\Common\Codec\Audio\Mp3\libMad\mp3_decinternal.c'.ljust(56, b'\0')
    code = assemble(f"""
        adds r2,r0,r5
        subs r0,r2,#1
        cmp.w r0,#{CAPACITY - 8}
        bhs guard_done
        ldr r1,[r4]
        ldr r3,guard_ptr
        cmp r1,r3
        bne guard_done
        adr r3,guard_flag
        ldrb r0,[r3]
        cbz r0,guard_done
        movs r0,#0
        strb r0,[r3]
        add r1,r2
        str r0,[r1]
        str r0,[r1,#4]
        adds r2,#8
    guard_done:
        str r2,[r4,#4]
        cmp r2,#0
        b.n {REFILL + 4:#x}
        nop
    guard_ptr:
        .word {INPUT:#x}
    guard_flag:
        .word 0
    """, STUB, GUARD + 4 - STUB)
    if code[-8:] != INPUT.to_bytes(4,'little') + bytes(4):
        raise ValueError('Unexpected MP3 guard layout')
    patch('mp3_guard', 73, STUB - 4, before, b'MP3\0' + code)
    patch('mp3_refill', 73, REFILL, '42196260', branch(REFILL, STUB))


def source(trim=False):
    def check_preference(reg, exit_label):
        if trim:
            return ''
        return f"{LI(reg,PREFERENCE)}\n ldrb {reg},[{reg}]\n cmp {reg},#1\n beq {exit_label}"
    return f"""
GL_Mp3Open:
 push {{r0,r4-r7,lr}}
 {LI('r4',STATE)}
 movs r1,#0
 str r1,[r4]
 str r1,[r4,#4]
 str r1,[r4,#16]
 mov r5,r0
 {LI('r1',G['CODEC'])}
 ldr r1,[r1]
 cmp r1,#0
 bne mp_open_done
 {LI('r2',GUARD)}
 strb r1,[r2]
 {LI('r1',G['PL'])}
 ldr r2,[r1,#0x44]
 cmp r2,#0
 bne mp_open_done
 ldrh r2,[r1,#0x1c]
 movw r3,#0x504d
 cmp r2,r3
 bne mp_open_done
 ldrb r2,[r1,#0x1e]
 cmp r2,#0x33
 bne mp_open_done
 {check_preference('r1','mp_open_done')}
 ldr r1,[r5,#0x38]
 cmp r1,#0
 bne mp_open_done
 @ The open reply retains the old BBS position until GL_DoSwitch
 @ publishes the new track. The decoder cursor and INDEX are fresh.
 ldr r1,[r5]
 cbz r1,mp_at_start
 {LI('r1',GLD)}
 ldr r1,[r1,#4]
 cmp r1,#{ST_SWITCH}
 bne mp_open_done
mp_at_start:
 bl mp_valid_pcm
 cmp r0,#1
 bne mp_open_done
 {LI('r1',CURSOR)}
 ldr r2,[r1]
 cmp.w r2,#{SAMPLES}
 bne mp_open_done
 {LI('r1',INDEX)}
 ldr r2,[r1]
 cmp r2,#0
 bne mp_open_done
 {LI('r1',STREAM)}
 {LI('r6',INPUT)}
 ldr r2,[r1]
 cmp r2,r6
 bne mp_open_done
 ldr r2,[r1,#0x14]
 cmp r2,r6
 bne mp_open_done
 ldr r2,[r1,#4]
 subs r2,r2,r6
 cmp.w r2,#{CAPACITY}
 bne mp_open_done
 ldr r2,[r1,#0x18]
 subs r2,r2,r6
 cmp r2,#192
 blo mp_open_done
 movw r3,#1441
 cmp r2,r3
 bhi mp_open_done
 @ MPEG-1 Layer III, no additional MPEG CRC, stereo 32/44.1/48 kHz.
 ldrh r0,[r6]
 movw r1,#0xfbff
 cmp r0,r1
 bne mp_open_done
 ldrb r0,[r6,#3]
 cmp r0,#0xc0
 bhs mp_open_done
 ldrb r0,[r6,#2]
 ands r0,r0,#12
 cmp r0,#12
 beq mp_open_done
 movw r1,#44100
 cmp r0,#4
 it eq
 movweq r1,#48000
 cmp r0,#8
 it eq
 movweq r1,#32000
 ldr r2,[r5,#0x10]
 cmp r1,r2
 bne mp_open_done
 @ Require the full canonical layout with frames, bytes, TOC and quality.
 ldr r0,[r6,#36]
 {LI('r1',int.from_bytes(b'Xing','little'))}
 cmp r0,r1
 beq mp_tag
 {LI('r1',int.from_bytes(b'Info','little'))}
 cmp r0,r1
 bne mp_open_done
mp_tag:
 ldr r0,[r6,#40]
 cmp.w r0,#0xf000000
 bne mp_open_done
 ldr r7,[r6,#44]
 rev r7,r7
 cmp r7,#3
 blo mp_open_done
 {LI('r1',0xffffffff // SAMPLES)}
 cmp r7,r1
 bhi mp_open_done
 ldr r0,[r6,#48]
 rev r0,r0
 {LI('r1',MP3_ID3_BYTES)}
 ldr r1,[r1]
 ldr r2,[r5,#0x34]
 subs r2,r2,r1
 blo mp_open_done
 @ The Info byte count excludes an optional trailing 128-byte ID3v1
 @ record. For that layout require the second CRC-covered length too.
 subs r2,r2,r0
 beq mp_size_ok
 cmp r2,#128
 bne mp_open_done
 ldr r1,[r6,#184]
 rev r1,r1
 cmp r1,r0
 bne mp_open_done
mp_size_ok:
 @ Reject impossible frame counts for the declared byte count.
 movs r1,#96
 mul r1,r7,r1
 cmp r0,r1
 blo mp_open_done
 ldr r0,[r6,#156]
 {LI('r1',int.from_bytes(b'LAME','little'))}
 cmp r0,r1
 beq mp_crc
 {LI('r1',int.from_bytes(b'Lavc','little'))}
 cmp r0,r1
 bne mp_open_done
 @ LAME tag CRC-16, initialized to zero, including the MPEG header.
mp_crc:
 movs r0,#0
 movs r1,#0
 movw r3,#0xa001
mp_byte:
 ldrb r2,[r6,r1]
 eors r0,r2
 movs r2,#8
mp_bit:
 lsrs r0,#1
 it cs
 eorcs r0,r3
 subs r2,#1
 bne mp_bit
 adds r1,#1
 cmp r1,#190
 bne mp_byte
 ldrh r1,[r6,#190]
 rev16 r1,r1
 cmp r0,r1
 bne mp_open_done
 @ Confirm the entire metadata packet has empty MPEG side information.
 movs r1,#4
mp_side:
 ldr r0,[r6,r1]
 cbnz r0,mp_open_done
 adds r1,#4
 cmp r1,#36
 bne mp_side
 ldr r0,[r6,#176]
 rev r0,r0
 ubfx r1,r0,#12,#12
 cbz r1,mp_open_done
 addw r1,r1,#{DELAY}
 cmp.w r1,#{SAMPLES}
 bhs mp_open_done
 ubfx r2,r0,#0,#12
 subw r2,r2,#{DELAY}
 cmp.w r2,#{SAMPLES * 2}
 bhs mp_open_done
 str r1,[r4,#8]
 str r2,[r4,#12]
 str r7,[r4]
 movs r0,#1
 str r0,[r4,#4]
 {LI('r1',GUARD)}
 strb r0,[r1]
 @ The first reply is metadata. Keep it available for DAC warmup but
 @ do not count it as music against the decoder's duration limit.
 {LI('r1',CURSOR)}
 movs r0,#0
 str r0,[r1]
mp_open_done:
 pop.w {{r0,r4-r7,lr}}
 movs r1,#1
 str r1,[r0,#0x24]
 bx lr

mp_valid_pcm:
 movs r0,#0
 ldr r1,[r5,#0x0c]
 cmp r1,#16
 bne mp_invalid
 ldr r1,[r5,#0x14]
 cmp r1,#2
 bne mp_invalid
 ldr r1,[r5,#0x20]
 cmp.w r1,#{SAMPLES}
 bne mp_invalid
 ldr r1,[r5,#0x1c]
 {LI('r2',PCM)}
 cmp r1,r2
 bne mp_invalid
 movs r0,#1
mp_invalid:
 bx lr

GL_Mp3Block:
 push {{r0,r4-r7,lr}}
 {LI('r4',STATE)}
 ldr r7,[r4]
 movs r1,#0
 str r1,[r4,#4]
 cmp r7,#0
 beq mp_block_done
 mov r5,r0
 bl mp_valid_pcm
 cmp r0,#1
 bne mp_cancel
 {check_preference('r0','mp_cancel')}
 {LI('r0',INDEX)}
 ldr r6,[r0]
 ldr r1,[r4,#16]
 adds r1,#1
 cmp r6,r1
 bne mp_cancel
 str r6,[r4,#16]
 @ Disable trimming after a seek, a decode failure, or a format change.
 @ At EOF the factory clamps its sample clock to whole milliseconds.
 {LI('r0',CURSOR)}
 ldr r1,[r0]
 mov.w r0,#{SAMPLES}
 mul r0,r6,r0
 subs r0,r0,r1
 cmp r0,#48
 bhi mp_cancel
 cmp r6,#1
 bne mp_tail
 ldr r1,[r4,#8]
 ldr r0,[r5,#0x1c]
 add r0,r0,r1,lsl #2
 str r0,[r5,#0x1c]
 b mp_crop
mp_tail:
 subs r7,r7,r6
 cmp r7,#1
 bhi mp_block_done
 ldr r1,[r4,#12]
 cbz r7,mp_last
 subs.w r1,r1,#{SAMPLES}
 bls mp_block_done
 b mp_crop
mp_last:
 movs r0,#0
 str r0,[r4]
 cmp.w r1,#{SAMPLES}
 blo mp_crop
 movs r1,#1
 str r1,[r4,#4]
 b mp_block_done
mp_crop:
 rsb.w r1,r1,#{SAMPLES}
 str r1,[r5,#0x20]
 b mp_block_done
mp_cancel:
 movs r0,#0
 str r0,[r4]
 {LI('r1',GUARD)}
 strb r0,[r1]
mp_block_done:
 pop.w {{r0,r4-r7,lr}}
 strd r4,r5,[r0,#0x24]
 bx lr

@ GL_DoSwitch has parked the mailbox. Consume a validated metadata
@ packet now so ds_kick fills the next reply while the old ring drains.
GL_Mp3Prepare:
 ldr r0,[r6,#0x3c]
 cbz r0,mp_keep_open
 str r1,[r6,#0x3c]
 str r1,[r5,#0x20]
mp_keep_open:
 bx lr

@ Drop only complete metadata/padding packets, never emit a zero sample DMA.
@ Both the ordinary path and the prefetcher use the same single-use flag.
GL_Mp3Skip:
 movs r2,#0
 b mp_skip
GL_Mp3SkipPf:
 movs r2,#1
mp_skip:
 ldr r0,[r4,#0x3c]
 cbz r0,mp_keep
 {LI('r1',G['BBS'])}
 ldr r0,[r1,#0x24]
 cmp r0,#1
 bne mp_keep
 movs r0,#0
 str r0,[r4,#0x3c]
 ldr r3,[r1,#0x2c]
 cbnz r3,mp_keep
 str r0,[r1,#0x24]
 movs r0,#1
 str r0,[r1,#0x28]
 push {{r2,lr}}
 movs r0,#{KICK_US}
 bl {F['DelayUs']:#x}
 bl send_decode
 pop.w {{r2,lr}}
 cmp r2,#1
 beq pf_loop
 movs r0,#2
 pop {{r4-r8,pc}}
mp_keep:
 bx lr
"""


def verify(image, native):
    """Exercise the installed mailbox branches and the actual BB refill guard."""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP
    from uac_v3 import require
    m = native.Machine(33, 0, image)
    m.load(45)
    cpu = m.cpu
    cpu.mem_map(0x01000000, 0x50000)
    m.load(73)
    b = G['BBS']
    w = m.write32
    # Four seconds of MPEG-1, 128 kbps, 155 frames plus a metadata frame.
    # Delay 576 and padding 1584 give 176400 audible stereo samples.
    cpu.mem_write(INPUT, bytes.fromhex('fffb9000'))
    cpu.mem_write(INPUT + 36, b'Info' + bytes.fromhex('0000000f0000009b0000feb0'))
    cpu.mem_write(INPUT + 156, b'LAME3.100')
    cpu.mem_write(INPUT + 177, bytes.fromhex('240630'))
    cpu.mem_write(INPUT + 184, bytes.fromhex('0000feb000006a79'))
    cpu.mem_write(G['PL'] + 28, b'MP3')
    for addr, value in ((b + 12, 16), (b + 16, 44100), (b + 20, 2), (b + 52, 65245),
                        (MP3_ID3_BYTES, 45), (STREAM, INPUT), (STREAM + 4, INPUT + CAPACITY),
                        (STREAM + 20, INPUT), (STREAM + 24, INPUT + 417)):
        w(addr, value)

    def reply(index):
        w(INDEX, index)
        w(CURSOR, max(1, index) * SAMPLES)
        w(b + 28, PCM)
        w(b + 32, SAMPLES)
        w(b + 36, 0)
        addr = BLOCK if index else OPEN
        cpu.reg_write(UC_ARM_REG_SP, native.RETURN)
        cpu.reg_write(UC_ARM_REG_R0, b)
        cpu.reg_write(UC_ARM_REG_R4, 1)
        cpu.reg_write(UC_ARM_REG_R5, 0)
        cpu.emu_start(addr | 1, addr + 4, count=25000)
        m.check_return(addr + 4)
        require(m.read32(b + 36) == 1, 'MP3 packet was not published')
        return m.read32(b + 32)

    require(reply(0) == SAMPLES and m.read32(STATE) == 155 and m.read32(STATE + 4) == 1
            and m.read32(CURSOR) == 0, 'MP3 tag detection failed')
    first = reply(1)
    require(first == 47 and m.read32(b + 28) == PCM + 1105 * 4, 'Incorrect MP3 head samples')
    w(STATE + 16, 153)
    require(reply(154) == SAMPLES, 'Unexpected MP3 penultimate cut')
    # At EOF the 320 kbps decoder can have 1003 bytes left and read 42.
    data = STREAM - 0x3c
    w(data, INPUT)
    cpu.mem_write(INPUT + 1044, b'\xaa' * 10)
    cpu.reg_write(UC_ARM_REG_R0, 42)
    cpu.reg_write(UC_ARM_REG_R4, data)
    cpu.reg_write(UC_ARM_REG_R5, 1003)
    cpu.emu_start(REFILL | 1, REFILL + 4, count=64)
    m.check_return(REFILL + 4)
    require(m.read32(data + 4) == 1053 and m.read32(GUARD) == 0
            and cpu.mem_read(INPUT + 1044, 10) == b'\xaa' + bytes(8) + b'\xaa',
            'Incomplete MP3 final frame guard')
    require(first + 153 * SAMPLES + reply(155) == 176400, 'Incorrect MP3 output length')
    w(GUARD, 1)
    cpu.mem_write(INPUT + 36, bytes(4))
    require(reply(0) == SAMPLES and m.read32(STATE) == m.read32(GUARD) == 0
            and reply(1) == SAMPLES and m.read32(b + 28) == PCM,
            'An untagged MP3 inherited compensation')
