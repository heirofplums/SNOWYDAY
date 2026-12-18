"""Dismiss V3 file errors without handing the dismissing key to the next screen."""
import struct

from configuration import assemble


NOTICE = 0x0300465c
STATUS = 0x030610e2
GATE, DRAW, RETRY, WAIT = 0x03072f90, 0x03072fb8, 0x03072fce, 0x03072fda
UPDATE, INPUT = 0x0307306c, 0x030730bc
SERVICE = 0x0307b704
SERVICE_SLOT = b'=== End MusicLrcInit Debug ===\n\n\0\0\0\0'

# These three resident strings are only format arguments to diagnostic output
# (0x03071f44). Keep every original pointer pointing to an empty C string and
# leave the neighbouring menu bitmaps, data and overlay modules untouched.
SLOTS = (
    (GATE, b'[INFO] ---------------------ffff is MSG_VIDEO_FILENOTSUPPORT--------------------- \n\0'),
    (UPDATE, b'[INFO] ----------------ffffffffffffffffff------------------LCD_ID_show:=0x%x\0\0\0\0'),
    (INPUT, b'sjlsjdlfjlsdf    0000 ----------------- pos:%d, end:%d, start:%d, len:%d \n\0\0'),
)


def install(image, changes):
    # The stock message descriptor is shared by many unrelated notices. Gate on
    # the body string ID (language-independent), never on translated text. No
    # changes to the separate Confirm/Cancel descriptor or the global key reader.
    gate = """
        ldrh r1,[r4,#2]
        cmp r1,#0x19
        beq error
        cmp r1,#0x33
        beq error
        cmp r1,#0x34
        beq error
        cmp r1,#0x37
        beq error
        cmp r1,#0x7f
        beq error
        @ 44..47 unsupported format / missing media, 54..57 file/card errors
        subs r1,#0x44
        bic r1,r1,#0x10
        cmp r1,#3
        bls error
        movs r1,#0
        bx lr
    error:
        movs r1,#1
        bx lr
    """
    # Scrolling text can reset the stock timeout every draw. Let the update
    # callback alone close errors. Replay both original branches for everything
    # else, including notices that should remain visible until scrolling ends.
    draw = f"""
        bl {GATE:#x}
        cmp r1,#0
        bne.w 0x03061168
        ldrh r1,[r0,#0x2e]
        cmp r1,#0
        beq.w 0x03061150
        b.w 0x030610e6
    """
    # The V3 dispatcher updates the top window, its parents, then runs input.
    # Use the original update frame and tails for expiry, close (including E3
    # and raw-key flush), and the optional one-shot callback. Never intercept
    # input belonging to a child dialog. The stock multi-tap counters for
    # Select and both rockers start at 0x030040f8. Custom controls reuse the
    # first two words for a tap timer and a pending gesture. The last word
    # belongs to the menu when either context hook is present.
    context = any(c['kind'] in ('configured_input_table', 'library_context') for c in changes)
    cancel_left = "" if context else "str r5,[r0,#8]"
    update = f"""
        push {{r4,r5,r6,lr}}
        ldr r4,=0x0300be64
        movs r5,#0
        bl {GATE:#x}
        cbz r1,stock
        ldr r6,={NOTICE:#x}
        ldr r0,[r6]
        cbnz r0,defer
        ldr r0,=0x030040f8
        str r5,[r0]
        str r5,[r0,#4]
        {cancel_left}
        @ Keep normal durations of 1..5 seconds, otherwise use 3.
        ldrh r0,[r4,#4]
        subs r0,#1
        cmp r0,#4
        itt hi
        movhi r0,#3
        strhhi r0,[r4,#4]
        @ Drain the entire dial burst, including both direction counters.
        add.w r0,r4,#0x5c
        ldr r1,[r0,#8]
        cbz r1,keys
        str r5,[r0,#8]
        strh r5,[r0,#2]
        str r5,[r0,#12]
    keys:
        b.n {INPUT:#x}
    stock:
        b.w 0x03061004
    defer:
        b.w 0x0306102c
        .ltorg
    """
    # Explicit dismissal (3) should restore the browser or library in the
    # same place as reaching the end of a playlist. The intervening loads
    # preserve CMP's flags. On timeout (2) keep the original retry count.
    retry = """
        bls increment
        b.w 0x0307ba04
    increment:
        adds r0,r0,#1
        uxth r0,r0
        bx lr
    """
    # Leaving the playback window alone leaves the decoder's no-progress
    # timer armed. On a deliberate exit (r4 == 1, status == 3), unregister
    # the music service through its native teardown. Do this at the final
    # service check, after the browser/library destination is set. An earlier
    # removal sends the player Home when the presence check fails.
    service = """
        cmp r4,#1
        bne ordinary
        ldrb r2,[r5,#1]
        cmp r2,#3
        bne ordinary
        movs r2,#0
        strb r2,[r5,#1]
        push {r4,lr}
        bl 0x03059ef4
        movs r0,#1
        pop {r4,pc}
    ordinary:
        ldr r0,[r0]
        b.w 0x03059f9c
    """
    # Acknowledge down/hold/repeat without executing any user mapping. Release
    # (short or long) dismisses exactly once. The sampler cannot publish another
    # event until pending bit 0 is cleared. USB/card events have no key bits.
    keys = f"""
        ldr r2,=0x0300c090
        ldr r3,[r2,#28]
        lsls r0,r3,#31
        beq idle
        ldrh r0,[r2]
        cbz r0,idle
        ldr r0,[r2]
        lsrs r0,r0,#28
        cmp r0,#4
        bhs close
        subs r3,#1
        str r3,[r2,#28]
        b.n {WAIT:#x}
    idle:
        ldr r0,[r2,#4]
        cbnz r0,held
        cbnz r1,close
        b.w 0x03061004
    held:
        b.n {WAIT:#x}
    close:
        ldr r0,[r6,#4]
        cbz r0,dismiss
        ldr r1,[r0,#8]
        ldr r2,=0x0307b80b
        adds r0,#0x24
        cmp r1,r2
        itttt eq
        ldrbeq r1,[r0,#1]
        cmpeq r1,#2
        moveq r1,#3
        strbeq r1,[r0,#1]
    dismiss:
        b.w 0x03061020
        .ltorg
    """
    programs = (
        assemble(gate, GATE, DRAW-GATE) + assemble(draw, DRAW, RETRY-DRAW)
        + assemble(retry, RETRY, WAIT-RETRY)
        + assemble('b.w 0x0306102c', WAIT, len(SLOTS[0][1])-4-(WAIT-GATE)),
        assemble(update, UPDATE, len(SLOTS[1][1])-4),
        assemble(keys, INPUT, len(SLOTS[2][1])-4),
    )
    patches = [
        (0, addr-4, old, bytes(4)+code)
        for (addr, old), code in zip(SLOTS, programs)
    ] + [
        (0, STATUS, bytes.fromhex('c18d99b3'), assemble(f'b.w {DRAW:#x}', STATUS, 4)),
        (0, NOTICE+8, struct.pack('<I', 0x03061003), struct.pack('<I', UPDATE|1)),
        (27, 0x0307b9a4, bytes.fromhex('0bd0'), bytes.fromhex('0bd2')),
        (27, 0x0307b9d0, bytes.fromhex('401c80b2'), assemble(f'bl {RETRY:#x}',0x0307b9d0,4)),
        (27, SERVICE-4, SERVICE_SLOT, bytes(4)+assemble(service, SERVICE, len(SERVICE_SLOT)-4)),
        (27, 0x0307bb2c, bytes.fromhex('0068def735fa'), assemble(f'bl {SERVICE:#x}\nnop',0x0307bb2c,6)),
    ]
    # RETRY depends on flags set by CMP and preserved by the register loads.
    for addr,expected in ((0x0307b9a0, '68780228'),
                          (0x0307b9be, 'ad48dff8acc2ac4a0368b9f80000bcf80210'),
                          (0x0307bb28, '4d484c49'), (0x0307bb32, '50b9'),
                          (0x0307bc5c, '84300203f4cb0003')):
        off = image.region(27,addr)[0]
        if image.d[off:off+len(expected)//2] != bytes.fromhex(expected):
            raise ValueError('Unexpected V3 playback error dispatch')
    for module, addr, old, data in patches:
        off, room = image.region(module, addr)
        if len(data) > room or image.d[off:off+len(data)] != old:
            raise ValueError(f'Unexpected V3 notice layout at {addr:#x}')
    for module, addr, old, data in patches:
        off = image.patch(module, addr, data)
        changes.append(dict(kind='notice_dismiss', module=module, address=addr, offset=off, length=len(data)))
