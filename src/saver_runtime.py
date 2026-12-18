"""V3 screensaver for manual display-off and the normal idle timeout."""
from configuration import assemble


# Leave a terminating NUL at every original resident debug string address.
# No overlay or persistent settings space is used for the eight bytes of state.
START, INIT, DRAW, STATE, POLL = 0x03073108, 0x03073134, 0x0307315c, 0x03073178, 0x03073184
PRIORITY = 0x03051c0c
SLOTS = (
    (START, b'WLDECODER_VeriryDictDataStream return 000 \n\0'),
    (INIT, b'WLDECODER_VeriryDictDataStream3333 \n\0\0\0\0'),
    (DRAW, b'WLDECODER_VeriryDictDataStream 4444\n\0\0\0\0'),
    (POLL, b'=== Frame Buffer Region: Cols %d-%d, Rows %d-%d (Buf: %dx%d) ===\r\n\0\0'),
    (PRIORITY, b'=== Frame Buffer Region: Cols %d-%d, Rows %d-%d ===\r\n\0\0\0'),
)
PREFERENCE = 0x0300c3ec
# Tail of the unused resident text dump, after the optional power bindings.
ACTIVITY, WAKE_KEY, ACTIVITY_END = 0x03051418, 0x03051478, 0x0305147e


def activity_hook(image):
    """Wake synchronously before the stock reader passes input to the UI."""
    import hashlib
    from build_controls_v8 import branch

    addr = 0x03063754
    off = image.region(0, ACTIVITY)[0]
    original = image.d[off:off+ACTIVITY_END-ACTIVITY]
    if hashlib.sha256(original).hexdigest() != 'adb5d225688b94f7919e249923e35c6e1043f2cc2e030d62783dc94d54ae6b55':
        raise ValueError('Unexpected V3 screensaver input space')
    # A wheel tick or a fresh button-down wakes the saver, including in
    # Original layout. Do not treat repeats/releases as a new gesture. The
    # power key retains its dedicated tap vs. long-hold decision on release.
    code = assemble(f"""
        ldrb r0,[r7]
        cmp r0,#1
        bne done
        ldr r1,={PREFERENCE:#x}
        ldrb r0,[r1]
        cbnz r0,done
        ldr r2,={STATE:#x}
        ldrh r0,[r2,#4]
        cbz r0,done
        ldr r0,[r6,#8]
        cbnz r0,wheel
        ldr r1,=0x0300c090
        ldrb r0,[r1,#28]
        tst r0,#1
        beq done
        ldr r0,[r1]
        lsrs r1,r0,#28
        cmp r1,#1
        bne done
        uxtb r0,r0
        cmp r0,#1
        bls done
        b.n wake
    wheel:
        movs r0,#0
    wake:
        ldr r1,={WAKE_KEY:#x}
        strb r0,[r1]
        movs r0,#0
        str r0,[r2,#4]
        push {{r4,lr}}
        bl 0x0305639c
        movs r0,#0x19
        bl 0x0306b9a0
        pop.w {{r4,lr}}
    done:
        b.w 0x03063292
        .ltorg
    """, ACTIVITY, WAKE_KEY-ACTIVITY)
    return [(ACTIVITY, original, code+bytes(ACTIVITY_END-WAKE_KEY)),
            (addr, bytes.fromhex('fff79dfd'), branch(addr, ACTIVITY, 'bl'))]


def playback_priority(buffered):
    import gapless_audio as gl

    # Read data only. Never branch into an overlay that may have been unloaded.
    # With no playback overlay, yield just while the native refill is pending.
    # With it, gate on the magic before sampling queued bytes, head prefetch
    # count and closed EOF gate. Do not block the multi-second arming period.
    check = f"""
        ldr r1,={gl.GLB+8:#x}
        ldr r2,[r1,#{gl.GLD-gl.GLB-8}]
        ldr r3,={gl.MAGIC:#x}
        cmp r2,r3
        bne render
        ldmia r1!,{{r2,r3,r4}}
        cbnz r4,defer
        cmp r3,#2
        bhi defer
        cbnz r3,render
        subs r2,#1
        lsrs r2,#14
        beq defer
    """ if buffered else """
        ldr r2,[r1,#0x10]
        cbnz r2,defer
    """
    # Hold the last displayed frame through staging and the final 1..16 KiB
    # of queued PCM. POLL already consumed this deadline. Only DRAW advances
    # the frame ID, so the next normal deadline resumes without a burst.
    return f"""
        ldr r1,={gl.G['AO']:#x}
        ldrh r2,[r1,#8]
        cbnz r2,render
        {check}
    render:
        b.w {DRAW:#x}
    defer:
        pop {{r4,r5,r6,pc}}
        .ltorg
    """


def install(image, changes, first_id, count, fps, brightness, buffered=False):
    if not (240 <= first_id and count > 0 and first_id + count <= 65535):
        raise ValueError('Invalid screensaver image directory')
    if not (1 <= fps <= 60 and 1 <= brightness <= 5):
        raise ValueError('Invalid screensaver speed or brightness')

    # V3 reaches this display-off call after the idle timer expires or the
    # user presses Power. Keep the stock timing, Always On and wake logic.
    # Native wake restores normal brightness without changing the preference.
    start = f"""
        push {{r4,r5,r6,lr}}
        ldr r4,={PREFERENCE:#x}
        ldrb r0,[r4]
        cbnz r0,off
        ldrb r0,[r4,#1]
        cmp r0,#5
        it hs
        movhs r0,#{brightness-1}
        b.n {INIT:#x}
    off:
        pop.w {{r4,r5,r6,lr}}
        b.w 0x0306a37e
        .ltorg
    """
    # The word at STATE+4 holds a 16-bit packed frame ID (zero means off)
    # and a 16-bit fractional phase. A fresh activation starts on frame one.
    init = f"""
        bl 0x0306aa0c
        ldr r5,={STATE:#x}
        ldr r0,=0x0300c170
        ldr r0,[r0]
        str r0,[r5]
        movw r0,#{first_id}
        str r0,[r5,#4]
        b.n {DRAW:#x}
        .ltorg
    """
    draw = f"""
        movw r1,#{first_id+count}
        cmp r0,r1
        it hs
        movwhs r0,#{first_id}
        strh r0,[r5,#4]
        bl 0x030697a8
        bl 0x0306a736
        pop {{r4,r5,r6,pc}}
    """
    # On entry r0 is the display-off flag and CMP's flags are live. Keep the
    # stock awake path. While asleep, schedule at most one frame each pass and
    # carry fractions of a 100 Hz tick. Never block on a delay or catch up in
    # a tight loop if the player was busy decoding audio.
    poll = f"""
        subw r5,pc,#{POLL+4-STATE}
        beq.n {INIT+28:#x}
        ldrh r0,[r5,#4]
        cbz r0,done
        ldr r1,=0x0300c170
        ldr r1,[r1]
        ldr r2,[r5]
        subs r2,r1,r2
        beq done
        str r1,[r5]
        ldrh r3,[r5,#6]
        movw r1,#{round(fps*100)}
        mla r1,r2,r1,r3
        movw r3,#10000
        cmp r1,r3
        bhs advance
        strh r1,[r5,#6]
    done:
        pop {{r4,r5,r6,pc}}
    advance:
        subs r1,r1,r3
        cmp r1,r3
        it hs
        movhs r1,#0
        strh r1,[r5,#6]
        adds r0,#1
        b.w {PRIORITY:#x}
        .ltorg
    """
    # A still needs exactly one draw. Leave the fast return untouched.
    sources = (start, init, draw, poll, playback_priority(buffered)) if count > 1 else (start, init, draw)
    patches = []
    for (addr, original), source in zip(SLOTS, sources):
        size = STATE - DRAW if addr == DRAW else len(original) - 4
        if addr == INIT and count > 1:
            code = assemble(source, addr, 28)
            code += assemble('str r0,[r5,#4]\nb.w 0x0306aa60', addr+28, size-28)
        else:
            code = assemble(source, addr, size)
        data = bytes(4) + code
        patches.append((addr - 4, original, data.ljust(len(original), b'\0')))
    patches.append((0x0306aac6, bytes.fromhex('fff75afc'), assemble(f'bl {START:#x}', 0x0306aac6, 4)))
    if count > 1:
        patches.append((0x0306aa5c, bytes.fromhex('18bf70bd'), assemble(f'b.w {POLL:#x}', 0x0306aa5c, 4)))
    patches.extend(activity_hook(image))
    if not any(c['kind'] in ('screen_action','power_controls') for c in changes):
        patches.append((0x03051328, bytes.fromhex('70b5'), bytes.fromhex('7047')))
    for addr, original, data in patches:
        off, room = image.region(0, addr)
        if len(data) > room or image.d[off:off+len(data)] != original:
            raise ValueError(f'Unexpected V3 screensaver layout at {addr:#x}')
    for addr, original, data in patches:
        off = image.patch(0, addr, data)
        changes.append(dict(kind='screensaver_runtime', module=0, address=addr, offset=off, length=len(data)))


def verify(candidate, project, native):
    """Run the actual V3 timeout, manual sleep, animation and wake paths."""
    import screensaver
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0

    frames = screensaver.frames_for(project)
    fps = project.get('animationFps', {}).get('screensaver', screensaver.DEFAULT_FPS)
    shutdown = project.get('shutdownFrames', ())
    first = 240 + len(project.get('intro', {}).get('frames', ()))
    if len(shutdown) > 1:
        first += len(shutdown)

    m = native.Machine(4, 0, candidate)
    # Restore the display function pointers installed at startup. Observe
    # actual panel commands, stubbing only I/O and the separately tested draw.
    m.write32(0x03075640, 0x0307a3e5)
    m.write32(0x03075650, 0x0307a04b)
    m.write32(0x03075654, 0x0307a067)
    m.cpu.mem_write(0x0300c3e2, b'\0')  # reference OLED variant
    m.cpu.mem_write(0x0300c1a7, b'\x01')  # ordinary brightness level 2
    commands, draws = [], []

    def observe(cpu, addr, size, user):
        if addr == 0x0307a022:
            commands.append(cpu.reg_read(UC_ARM_REG_R0))
        if addr == 0x030697a8:
            draws.append(cpu.reg_read(UC_ARM_REG_R0))
        m.ret()

    for addr in (0x0307a022, 0x030697a8, 0x03055638, 0x03059490, 0x030594ca, 0x030554ec):
        m.cpu.hook_add(UC_HOOK_CODE, observe, begin=addr, end=addr)

    def check(condition, path):
        if not condition:
            raise ValueError(f'V3 screensaver verification failed during {path}')

    def poll(ticks):
        m.write32(native.TICKS, m.read32(native.TICKS) + ticks)
        m.call(0x0306aa54)

    def wake():
        commands.clear()
        m.call(0x0305639c)
        poll(100)
        check(not m.read32(0x0300c800) & 255, 'wake')
        check(commands[-1:] == [0xaf] and bytes((0x81, 0x24)) in bytes(commands),
              'system brightness restore')
        commands.clear()

    def sleep(manual):
        # Start a fresh inactivity period. The stock 15 s timeout uses a
        # strict comparison at 100 ticks per second.
        m.call(0x0305639c)
        if manual:
            m.call(0x0306b9a0, 0x17)
            poll(0)
        else:
            poll(1500)
            check(not commands and not draws and not m.read32(0x0300c800) & 255,
                  'idle timeout fired early')
            poll(1)
        check(m.read32(0x0300c800) & 255 == 1,
              'manual screen-off state' if manual else 'idle screen-off state')

    def check_animation(level):
        check(commands == [0x81, (10, 36, 97, 245, 255)[level]], 'saver brightness')
        check(draws == [first], 'first frame')
        for _ in range(100):
            poll(1)
        count = 1 + round(fps*100)//100 if len(frames) > 1 else 1
        check(draws == [first + i % len(frames) for i in range(count)], 'frame timing and order')
        if len(frames) > 1:
            m.write32(STATE+4, first+len(frames)-1)
            poll(100)
            check(len(draws) == count+1 and draws[-1] == first, 'loop boundary')

    level = project.get('screensaverBrightness', screensaver.DEFAULT_BRIGHTNESS) - 1
    # Exercise both the compiled project default and a later change on the player.
    for disabled in ((0, 1) if frames else (0,)):
        m.cpu.mem_write(PREFERENCE, bytes((disabled, level)))
        for manual in (False, True):
            sleep(manual)
            if frames and not disabled:
                check_animation(level)
            else:
                poll(100)
                check(commands == [0xae, 0xad, 0x8b] and not draws,
                      'disabled manual screen-off' if manual else 'disabled idle timeout')
            draws.clear()
            wake()
            check(not draws, 'return from screensaver')
    if frames:
        # Verify the common physical input path before the menu/playback
        # action can paint a volume display over a dim animation.
        m.cpu.mem_write(PREFERENCE, bytes((0, level)))
        for key in (4, 8, 64, 0x8000, 0x4000):
            sleep(True)
            commands.clear()
            draws.clear()
            if key in (4, 8, 64):
                m.queue(0x10000000 | key)
            else:
                m.cpu.mem_write(native.STATE+(2 if key==0x8000 else 3), b'\x01')
                m.write32(native.STATE+8, 1)
            m.call(0x03063322)
            check(not m.read32(0x0300c800) & 255 and not m.read32(STATE+4), 'input wake')
            check(commands[-1:] == [0xaf] and bytes((0x81,0x24)) in bytes(commands),
                  'brightness before input dispatch')
            m.call(0x03064d36)  # consume the ordinary refresh notification
            poll(100)
            check(not draws, 'no saver frames after input')
    return (f'PASS: screensaver ({len(frames)} frames), manual display off, idle timeout '
            'and wake brightness')
