"""Advance V3 CUE chapters without seeking or replacing the open stream.

The music task publishes the decoder clock at 03083bd4. The refill task
compares that clock with the current chapter end at 0306444e. Change the
chapter before publishing the new time so refill never sees a false EOF.
"""
import struct

import gapless_audio as gl
from build_controls_v8 import branch
from uac_v3 import require


HOOK = 0x03083BCE
GET_TIME = 0x03084106
READ_DB = 0x0306BCCC
TAGS = 0x030396A8 + 0x60


def install(image, patch, address):
    require(gl.SEG1 >= 0x420, 'Insufficient idle audio buffer for CUE metadata')
    # Check the instructions supplying r5/r8 and the clock publication too.
    off, room = image.region(33, HOOK - 20)
    require(room >= 30 and image.d[off:off+4] == bytes.fromhex('d5f80c80')
            and image.d[off+16:off+20] == bytes.fromhex('68460094')
            and image.d[off+24:off+30] == bytes.fromhex('0098c8f80400'),
            'Unexpected V3 music clock update')
    patch('cue_time', 33, HOOK, '00f09afa', branch(HOOK, address, 'bl'))


def source():
    return f"""
GL_CueTime:
 @ r0 points to the task's clock result, r5 is the music service, r8 the track.
 push.w {{r4-r10,lr}}
 mov r6,r0
 bl {GET_TIME:#x}
 ldr r4,={gl.G['PL']:#x}
 ldr r0,[r4,#0x44]
 cmp r0,#1
 bne cue_return
 ldr r6,[r6]
 ldr r1,[r4,#0x4c]
 cmp r6,r1
 blo cue_return
 ldr r0,[r8,#4]
 cmp r0,r1
 bhs cue_return
 ldr r0,[r4,#0x48]
 cmp r0,r1
 bhs cue_return
 ldr r0,[r8]
 cmp r6,r0
 bhs cue_return

 @ Only the ordinary forward, non-wrapping music library path has the
 @ V3 ordered index and chapter records used below.
 ldr r0,={gl.PREFERENCE:#x}
 ldrb r0,[r0]
 cmp r0,#1
 beq cue_return
 ldr r0,={gl.G['PLAYST']:#x}
 ldrh r0,[r0]
 cmp r0,#0
 bne cue_return
 ldr r0,={gl.G['AO'] + 8:#x}
 ldr r0,[r0]
 cmp r0,#0
 bne cue_return
 ldr r0,={gl.G['AB']:#x}
 ldr r0,[r0]
 cmp r0,#0
 bne cue_return
 ldrh r0,[r4,#0xc]
 cmp r0,#1
 beq cue_return
 ldr r0,[r8,#0x20]
 cmp r0,#1
 beq cue_return
 ldr r0,[r8,#0x1c]
 cmp r0,#9
 bhi cue_return
 @ Forward modes from the stock end-of-track table at 0308236e.
 movw r1,#0x2dd
 lsrs r1,r1,r0
 lsls r1,r1,#31
 beq cue_return
 ldrh r0,[r4,#2]
 cmp r0,#0
 beq cue_return
 ldrh r1,[r4]
 cmp r0,r1
 bhs cue_return
 ldrh.w r0,[r4,#0xf2]
 cmp r0,#100
 beq cue_list
 cmp r0,#2
 beq cue_return
 cmp r0,#5
 bhi cue_return
cue_list:
 ldrh.w r0,[r4,#0xf4]
 cmp r0,#7
 bhi cue_return
 add.w r9,r4,r0,lsl #1

 @ Never borrow a live ring. CUE tracks bypass prefetch and silence trim.
 ldr r0,={gl.GLD:#x}
 ldr r1,[r0]
 ldr r2,={gl.MAGIC:#x}
 cmp r1,r2
 bne cue_return
 ldr r1,[r0,#4]
 cmp r1,#{gl.ST_IDLE}
 bne cue_return
 ldr r0,={gl.GLB:#x}
 ldr r1,[r0,#8]
 ldr r2,[r0,#12]
 orrs r1,r2
 ldr r2,[r0,#16]
 orrs r1,r2
 ldr r2,[r0,#0x2c]
 orrs r1,r2
 bne cue_return
 movw r0,#0x1db
 bl {gl.F['CheckMsg']:#x}
 cmp r0,#0
 bne cue_return

 @ V3 library selector at 03060b58 uses a 16-bit ordered index, a
 @ 2 KiB record per entry and four adjacent 256-byte UTF-16 fields.
 @ Stage all reads so a failed lookup cannot replace the current title.
 ldr r7,={gl.RING1:#x}
 ldrh.w r0,[r9,#0x110]
 ldrh r1,[r4,#2]
 adds r0,r1
 ldr.w r1,[r4,#0xfc]
 lsls r1,r1,#9
 add.w r1,r1,r0,lsl #1
 movs r2,#2
 mov r3,r7
 bl cue_read
 cmp r0,#0
 bne cue_return
 ldrh r0,[r7]
 movw r1,#0xffff
 cmp r0,r1
 beq cue_return
 ldr.w r1,[r4,#0xf8]
 lsls r1,r1,#9
 add.w r10,r1,r0,lsl #11
 mov r1,r10
 movs r2,#20
 mov r3,r7
 bl cue_read
 cmp r0,#0
 bne cue_return
 @ The directory and file entry identify the stream within this library.
 ldr r0,[r7]
 ldr r1,[r4,#0x34]
 cmp r0,r1
 bne cue_return
 ldr r0,[r7,#4]
 ldr r1,[r4,#0x38]
 cmp r0,r1
 bne cue_return
 ldr r0,[r7,#12]
 ldr r1,[r4,#0x4c]
 cmp r0,r1
 bne cue_return
 ldr r0,[r7,#16]
 cmp r0,#0
 it eq
 ldreq r0,[r8]
 ldr r1,[r8]
 cmp r0,r1
 bhi cue_return
 cmp r0,r6
 bls cue_return
 str r0,[r7,#16]
 add.w r1,r10,#0x400
 mov.w r2,#0x400
 add.w r3,r7,#0x20
 bl cue_read
 cmp r0,#0
 bne cue_return

 @ Commit only the same-file selector fields. The clock remains absolute,
 @ and both the decoder and every queued output sample stay untouched.
 ldr r0,[r7,#16]
 str r0,[r4,#0x4c]
 ldr r0,[r7,#12]
 str r0,[r4,#0x48]
 ldrh r0,[r4,#2]
 strh.w r0,[r9,#0x100]
 adds r0,#1
 strh r0,[r4,#2]
 strh r0,[r4,#6]
 ldr r0,[r8,#0x1c]
 movs r1,#0x0d
 lsrs r1,r1,r0
 lsls r1,r1,#31
 itt ne
 movne r1,#2
 strhne r1,[r4,#0xa]
 movs r1,#0x90
 lsrs r1,r1,r0
 lsls r1,r1,#31
 itt ne
 movne r1,#3
 strhne r1,[r4,#0xa]
 ldr r4,={TAGS:#x}
 adds r7,#0x20
 movs r6,#4
 @ Match the stock selector's 254-byte destination stride exactly.
cue_tags:
 mov r0,r4
 mov r1,r7
 mov.w r2,#256
 bl {gl.F['MEMCPY']:#x}
 adds r4,#254
 add.w r7,r7,#256
 subs r6,#1
 bne cue_tags
 movs r1,#0
 str r1,[r5,#8]
 str r1,[r5,#0x10]
 ldr r0,=0x0300c12c
 strb r1,[r0,#0x15]
 movs r1,#2
 str r1,[r0,#4]
 ldr r1,[r0,#0x44]
 str r1,[r0]
 movs r0,#0xf7
 bl {gl.F['SendMsg']:#x}
 movs r0,#0x23
 bl {gl.F['SendMsg']:#x}
 mov.w r0,#0x110
 bl {gl.F['SendMsg']:#x}
 movs r0,#0x39
 bl {gl.F['SendMsg']:#x}
 b cue_return
cue_read:
 ldr r0,=0x30001
 b.w {READ_DB:#x}
 .ltorg
cue_return:
 pop.w {{r4-r10,lr}}
 bx lr
"""


class _CueFixture:
    """Run the patched V3 service and refill decision with a simulated album."""
    track = 0x0303D000
    playlist = gl.G['PL']
    tags = b''.join(text.encode('utf-16-le').ljust(256, b'\0')
                    for text in ('Chapter two', 'Artist', 'Album', 'Genre'))

    def __init__(self, image, native):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
        self.m = m = native.Machine(33, 0, image)
        m.load(gl.GL_SLOT)
        self.stack = native.RETURN
        self.time = 30008
        self.next_index = 1
        self.record = [47, 9, 1, 30000, 61000]
        self.pending = False
        self.fail_read = 0
        self.commands, self.reads = [], []
        pl = self.playlist
        m.write32(gl.GLD, gl.MAGIC)
        m.write32(gl.G['CODEC'], 6)
        m.write32(gl.G['MS']+12, self.track)
        m.write32(self.track, 90000)
        m.write32(self.track+4, 29990)
        m.write32(self.track+0x1c, 2)
        m.write32(pl, 3 | (1 << 16))
        m.write32(pl+0x34, 47)
        m.write32(pl+0x38, 9)
        m.write32(pl+0x44, 1)
        m.write32(pl+0x4c, 30000)
        m.write32(pl+0xf2, 3 | (2 << 16))
        m.write32(pl+0xf8, 100)
        m.write32(pl+0xfc, 10)
        m.write32(pl+0x114, 12)
        m.cpu.mem_write(TAGS, b'\x5a'*1018)

        def io(cpu, addr, size, data):
            a,b,c,d = (cpu.reg_read(r) for r in
                       (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
            if addr == gl.F['CheckMsg']:
                require(a == 0x1db, 'Unexpected CUE message query')
                m.ret(int(self.pending))
            elif addr == READ_DB:
                require(a == 0x30001, 'Wrong CUE library device')
                self.reads.append((b, c))
                if len(self.reads) == self.fail_read:
                    m.ret(-1)
                    return
                slot = 6 + self.next_index
                base = 100*512 + slot*2048
                blocks = {10*512 + (12+self.next_index)*2: struct.pack('<H',slot),
                          base: struct.pack('<5I', *self.record), base+1024: self.tags}
                for start, block in blocks.items():
                    if start <= b < b+c <= start+len(block):
                        cpu.mem_write(d, block[b-start:b-start+c])
                        break
                else:
                    raise ValueError('Wrong CUE record offset')
                m.ret()
            else:
                self.commands.append(a)
                require(a == 7, 'CUE transition attempted a decoder restart')
                m.write32(b, self.time)
                m.ret()
        for addr in (READ_DB, gl.GLUE_FLAC & ~1, gl.F['CheckMsg']):
            m.cpu.hook_add(UC_HOOK_CODE, io, begin=addr, end=addr)

    def run(self, transition):
        from unicorn.arm_const import (UC_ARM_REG_PC, UC_ARM_REG_R1, UC_ARM_REG_R5,
                                       UC_ARM_REG_R8, UC_ARM_REG_SP)
        m, pl = self.m, self.playlist
        cpu = m.cpu
        self.commands.clear()
        self.reads.clear()
        m.events.clear()
        end = m.read32(pl+0x4c)
        before = bytes(cpu.mem_read(pl, 0x140))
        title = bytes(cpu.mem_read(TAGS, 1018))
        cpu.reg_write(UC_ARM_REG_R5, gl.G['MS'])
        cpu.reg_write(UC_ARM_REG_SP, self.stack)
        cpu.emu_start(0x03083bbb, 0x03083bd8, count=25000)
        m.check_return(0x03083bd8)
        require(self.commands == [7] and m.read32(self.track+4) == self.time,
                'CUE transition changed the decoder clock')
        if transition:
            require(m.read32(pl) >> 16 == self.next_index+1
                    and m.read32(pl+4) >> 16 == self.next_index+1
                    and m.read32(pl+0x104) & 0xffff == self.next_index
                    and m.read32(pl+0x48) == end
                    and m.read32(pl+0x4c) == (self.record[4] or 90000),
                    'CUE playlist position or bounds are incorrect')
            require(m.events == [0xf7,0x23,0x110,0x39] and
                    all(cpu.mem_read(TAGS+254*i,254) == self.tags[i*256:i*256+254]
                        for i in range(4)), 'CUE chapter metadata did not refresh')
        else:
            require(before == cpu.mem_read(pl,0x140) and title == cpu.mem_read(TAGS,1018)
                    and not m.events, 'Rejected CUE transition changed the playlist or title')
        # Execute the native end-of-chapter comparison. A joined chapter
        # must take the continue branch instead of silencing output.
        if m.read32(pl+0x44) == 1:
            cpu.reg_write(UC_ARM_REG_R8, gl.G['MS'] + 12)
            cpu.reg_write(UC_ARM_REG_R1, pl)
            cpu.emu_start(0x0306444f, 0x03064476, count=5)
            play = transition or self.time < end
            require(cpu.reg_read(UC_ARM_REG_PC) == (0x03064476 if play else 0x0306445a),
                    'Unexpected V3 CUE audio refill decision')


def verify(image, native):
    _CueFixture(image, native).run(True)
    other = _CueFixture(image, native)
    other.record[1] += 1
    other.run(False)
    disabled = _CueFixture(image, native)
    disabled.m.cpu.mem_write(gl.PREFERENCE, b'\x01')
    disabled.run(False)
    require(not disabled.reads, 'Disabled CUE join accessed the library')
    return 'PASS: same-file CUE clock, metadata, audio refill and fallback'
