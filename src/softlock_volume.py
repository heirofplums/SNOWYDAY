"""Briefly power the OLED for the native volume popup without waking the UI."""
import hashlib

from configuration import assemble


# Retired LRC diagnostic strings referenced only by the dump routine already
# replaced by the shared knob handler. Eight private bytes hold ticks and state.
MARK, DRAW, POLL, STATE = 0x030516a0, 0x030516b8, 0x030516e4, 0x03051738
DIGEST = 'dc2e1fb45ef55638d7694340e016be56515d692dd46670b00aec37e851db74f3'
TIMEOUT = 100  # 100 Hz ticks since the last allowed adjustment.
TICKS, ASLEEP = 0x0300c170, 0x0300c800
FLUSH_CALL, POLL_CALL = 0x0305023c, 0x03064f48


def install(image, changes, saver=False):
    from saver_runtime import STATE as SAVER
    if not any(c['kind'] == 'power_double' for c in changes):
        raise ValueError('Screen Softlock requires the shared knob handler.')
    size = STATE + 8 - MARK
    off, room = image.region(0, MARK)
    if room < size or hashlib.sha256(image.d[off:off+size]).hexdigest() != DIGEST:
        raise ValueError('Unexpected V3 volume popup storage')
    # The action dispatcher tail-calls here with the volume action in r0.
    # Keep a visible popup lit across repeated adjustments.
    mark = assemble(f"""
        adr r1,#{STATE-MARK-4}
        ldr r2,={TICKS:#x}
        ldr r2,[r2]
        str r2,[r1]
        ldrb r2,[r1,#4]
        cbnz r2,done
        movs r2,#1
        strb r2,[r1,#4]
    done:
        bx lr
        .ltorg
    """, MARK, DRAW-MARK)
    # V3 renders the real level, including the volume limit, even when
    # logically asleep. Wait until that frame is ready before powering up.
    draw = assemble(f"""
        adr r0,#{STATE-DRAW-4}
        ldrb r1,[r0,#4]
        cmp r1,#1
        bne flush
        ldr r1,={ASLEEP:#x}
        ldrb r1,[r1]
        cbz r1,flush
        movs r1,#2
        strb r1,[r0,#4]
        push {{r4,lr}}
        bl 0x0306a3b0
        pop.w {{r4,lr}}
    flush:
        movs r0,#0
        movs r1,#0
        movs r2,#128
        movs r3,#31
        b.w 0x030653f8
        .ltorg
    """, DRAW, POLL-DRAW)
    # Leave a genuine wake and a running screensaver in charge of the
    # display. In particular do not enter the screen-off or saver path a
    # second time when the temporary popup expires.
    animation = f"""
        ldr r3,={SAVER+4:#x}
        ldrh r3,[r3]
        cbnz r3,cancel
    """ if saver else ''
    poll = assemble(f"""
        adr r1,#{STATE-POLL-4}
        ldrb r2,[r1,#4]
        cbz r2,normal
        ldr r3,={ASLEEP:#x}
        ldrb r3,[r3]
        cbz r3,cancel
        {animation}
        ldr r3,={TICKS:#x}
        ldr r3,[r3]
        ldr r0,[r1]
        subs r3,r3,r0
        cmp r3,#{TIMEOUT}
        bhs expire
        cmp r2,#2
        bne normal
        @ Also stop if the native popup closes before the timeout.
        ldr r3,=0x0300cbb0
        ldrb r3,[r3]
        tst r3,#2
        bne normal
    expire:
        cmp r2,#2
        bne cancel
        push {{r1,lr}}
        bl 0x0306a37e
        pop.w {{r1,lr}}
    cancel:
        movs r2,#0
        strb r2,[r1,#4]
    normal:
        b.w 0x0306aa54
        .ltorg
    """, POLL, STATE-POLL)
    entries = [(MARK, mark+draw+poll+bytes(8))]
    for addr, original, target in ((FLUSH_CALL, 0x030653f8, DRAW), (POLL_CALL, 0x0306aa54, POLL)):
        pos = image.region(0, addr)[0]
        if image.d[pos:pos+4] != assemble(f'bl {original:#x}', addr, 4):
            raise ValueError(f'Unexpected V3 volume popup call at {addr:#x}')
        entries.append((addr, assemble(f'bl {target:#x}', addr, 4)))
    for addr, data in entries:
        pos = image.patch(0, addr, data)
        changes.append(dict(kind='softlock_volume', module=0, address=addr, offset=pos, length=len(data)))


def verify(image, native, saver=False):
    """Run the actual V3 volume renderer, OLED command routines and timeout."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0
    from saver_runtime import PREFERENCE

    m = native.Machine(4, 0, image)
    m.write32(0x03075650, 0x0307a04b)
    m.write32(0x03075654, 0x0307a067)
    m.cpu.mem_write(0x0300c3e2, b'\0')
    if saver:
        m.cpu.mem_write(PREFERENCE, b'\x01')  # Feature installed, switched off on device.
    m.write32(ASLEEP, 1)
    m.write32(TICKS, 0xfffffff0)  # The deadline must work across a tick wrap.
    commands, assets = [], []

    def io(cpu, addr, size, data):
        if addr == 0x0307a022:
            commands.append(cpu.reg_read(UC_ARM_REG_R0))
        if addr == 0x0305228c:
            assets.append(cpu.reg_read(UC_ARM_REG_R0))
        m.ret()

    for addr in (0x0307a022, 0x0305228c, 0x030653f8, 0x03055638, 0x03059490, 0x030594ca, 0x030554ec):
        m.cpu.hook_add(UC_HOOK_CODE, io, begin=addr, end=addr)

    def check(ok, what):
        if not ok:
            raise ValueError(f'Screen Softlock volume check failed during {what}')

    def draw(level):
        assets.clear()
        m.cpu.mem_write(0x0300c1a2, bytes([level]))
        m.call(0x0306b9a0, 1)
        m.call(0x0306b9a0, 0x26)
        m.call(0x03050138)
        check(assets[2:5] == [ord(ch)-0x1d for ch in f'{level:03d}'], 'volume digits')

    def poll(ticks):
        m.write32(TICKS, m.read32(TICKS)+ticks)
        m.get_key(None, POLL_CALL)  # Execute the patched BL only.
        check(m.read32(ASLEEP) & 255 == 1 and 0x19 not in m.events, 'dark screen state')

    draw(30)
    check(not commands, 'unrequested popup')
    check(m.call(MARK, 9) == 9 and not commands, 'volume up')
    draw(31)
    check(commands[-1:] == [0xaf], 'panel on')
    commands.clear()
    poll(TIMEOUT-1)
    check(m.call(MARK, 10) == 10, 'volume down')
    draw(30)
    poll(TIMEOUT-1)
    check(not commands, 'extended visibility')
    poll(1)
    poll(1)
    check(commands == [0xae, 0xad, 0x8b] and not m.read32(STATE+4), 'return to black')
    commands.clear()
    m.call(MARK, 9)
    draw(31)
    m.call(0x0305639c)
    commands.clear()
    m.get_key(None, POLL_CALL)
    check(not commands and not m.read32(STATE+4) and not m.read32(ASLEEP) & 255, 'explicit wake')
    return 'PASS: Screen Softlock volume popup, repeated changes, timeout and explicit wake'
