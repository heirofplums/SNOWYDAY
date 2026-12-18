"""Move V3 shutdown to a button while the player is running.

Only the normal input scanner is patched. Battery startup and the hardware
power/reset path stay untouched.
"""
import hashlib

from build_controls_v8 import branch
from configuration import assemble


POLL, SCAN, END = 0x0306772A, 0x03067748, 0x0306784A
SCAN_HASH = 'c9381c7bfb976fdd819429b06e5d45290e4065ddd762f789c461106fee426ad6'
# Retired resident diagnostic routine. Reserve its final word for the key
# latch, initialized to blocked on every firmware load.
ROUTE, ROOM = 0x03051580, 256
DUMP_HASH = '308b355bf3e0020a26cff4f7730f0f52701554bd5a02f67ed012dc90a390c6d3'
ARMED = ROUTE + ROOM - 4
PENDING, ORIENTATION = 0x0300C178, 0x0300BEDC
KNOB, SELECT = 1, 0x40
# One poll every other 100 Hz tick. The first 20 scans distinguish a
# normal tap from a hold, independently of the two shutdown thresholds.
HOLD, POWER_HOLD, KNOB_HOLD = 20, 156, 400
KNOB_WINDOW = 0x030677BA


def _scanner_offset(image):
    start, available = image.region(0, POLL)
    if available < END-POLL or hashlib.sha256(image.d[start:start+END-POLL]).hexdigest() != SCAN_HASH:
        raise ValueError('Unexpected V3 physical scanner')
    return start


def match_knob_hold(image, changes):
    """Use the same shutdown threshold for every primary button in Custom."""
    offset = _scanner_offset(image) + KNOB_WINDOW - POLL
    # V3 tests 0 <= (polls - 51) < 49 at polls 20, 28, 36, ... .
    # Shift only the start of that window. Keep the native eligibility
    # checks, repeat cadence, tap delivery and separate boot reader intact.
    if (POWER_HOLD - HOLD) % 8 or image.d[offset:offset+4] != bytes.fromhex('33383128'):
        raise ValueError('Unexpected V3 shutdown timing window')
    image.d[offset] = POWER_HOLD - 1
    changes.append(dict(kind='shutdown_knob_threshold', module=0, address=KNOB_WINDOW,
                        offset=offset, length=1))


def _validate(key, safeguard):
    if type(key) is not int or key not in (SELECT, 4, 8):
        raise ValueError('Assign shutdown to Select or one volume button.')
    if type(safeguard) is not bool:
        raise ValueError('Choose whether to keep the emergency knob hold.')


def install(image, changes, key, safeguard, *, playback_back=False):
    """Reserve the specified button hold globally, mirroring volume on rotation."""
    _validate(key, safeguard)
    start = _scanner_offset(image)
    storage, room = image.region(0, ROUTE)
    if room < ROOM or hashlib.sha256(image.d[storage:storage+ROOM]).hexdigest() != DUMP_HASH:
        raise ValueError('Unexpected V3 shutdown scanner storage')

    # Classify the physical key here, before the input reader's orientation
    # guard. Never rewrite the raw mask; the reader still mirrors short taps.
    target = f'movs r3,#{key}' if key == SELECT else f"""
        ldr r3,={ORIENTATION:#x}
        ldr r3,[r3]
        cmp r3,#0
        ite eq
        moveq r3,#{key ^ 12}
        movne r3,#{key}
    """
    # Only a knob down in playback (environment 1, knob slot 13) can
    # dispatch Back early. Ignore bit 7 for a held second press. Let the
    # native scanner issue phase 2 once, then resume counting for shutdown.
    early_hold = f"""
        bne later
        cmp r1,#{KNOB}
        bne later
        ldr r3,=0x030040fc
        ldr r3,[r3]
        bic r3,r3,#0x80
        cmp r3,#0x1d
        beq.w 0x03067750
    later:
    """ if playback_back else ''
    # Phase 3 means phase 2 was already delivered. Consume the release
    # even if Back has since switched out of the playback module.
    suppress_release = """
        ldr r1,[r5,#0x38]
        cmp.w r1,#0x30000000
        beq.w 0x03067828
    """ if playback_back else ''
    # With the safeguard off, saturate the knob count at HOLD.
    threshold = f"""
        movs r3,#{POWER_HOLD}
        cmp r1,#{KNOB}
        it eq
        moveq.w r3,#{KNOB_HOLD}
    """ if safeguard else f"""
        movs r3,#{POWER_HOLD}
        cmp r1,#{KNOB}
        bne count
        movs r0,#{HOLD}
        str r0,[r5,#0x3c]
        b wait
    """
    body = assemble(f"""
        ldr r1,[r5,#0x2c]
        ldr r0,[r5,#0x3c]
        ldr r3,[r5,#0x34]
        ldr r2,={ARMED:#x}
        cmp r1,#0
        beq neutral
        @ Latch states: 0 blocked, 1 neutral, 2 ordinary, 3 reserved.
        @ Reject changes without a release, including a rotation that
        @ changes the role of a held rocker. Only isolated keys may arm.
        ldrb r12,[r2]
        cbz r3,fresh
        cmp r3,r1
        bne blocked
        cmp r12,#0
        beq blocked
    fresh:
        subs r3,r1,#1
        tst r3,r1
        bne blocked
        cmp r1,#{KNOB}
        beq reserved
        {target}
        cmp r1,r3
        beq reserved
        cmp r12,#3
        beq blocked
        movs r3,#2
        strb r3,[r2]
        b.w 0x03067750
    reserved:
        cmp r12,#1
        beq armed
        cmp r12,#3
        bne blocked
    armed:
        movs r3,#3
        strb r3,[r2]
        cmp r0,#{HOLD-1}
        blo.w 0x03067750
        {early_hold}
        {threshold}
    count:
        adds r0,#1
        str r0,[r5,#0x3c]
        cmp r0,r3
        blo wait
        @ Use native shutdown eligibility, pause and pending handling.
        @ Consume even a vetoed request until the user releases the key.
        strb r6,[r2]
        str r6,[r5,#0x3c]
        movs r0,#0x1d
        bl 0x0306ba00
        ldr r4,={PENDING:#x}
        ldr r1,[r4]
        orrs r0,r1
        beq.w 0x030677d8
        b wait
    blocked:
        strb r6,[r2]
        str r6,[r5,#0x3c]
    wait:
        b.w 0x03067844
    neutral:
        ldrb r1,[r2]
        movs r6,#1
        strb r6,[r2]
        movs r6,#0
        cmp r1,#0
        beq.w 0x03067828
        cmp r1,#3
        bne.w 0x030677f8
        cmp r0,#{HOLD}
        blo.w 0x030677f8
        @ A reserved button hold is exclusively shutdown. The knob alone
        @ gets one phase-2 hold unless already delivered before release.
        cmp r3,#{KNOB}
        bne.w 0x03067828
        {suppress_release}
        ldr r0,[r4]
        orr r0,r0,#1
        str r0,[r4]
        orr r0,r3,#0x20000000
        b.w 0x03067826
        .ltorg
    """, ROUTE, ROOM-4)
    for name, address, offset, data in (
            ('shutdown_scan', ROUTE, storage, body + bytes(4)),
            ('shutdown_entry', SCAN, start + SCAN-POLL, branch(SCAN, ROUTE))):
        image.d[offset:offset+len(data)] = data
        changes.append(dict(kind=name, module=0, address=address,
                            offset=offset, length=len(data)))


def verify(image, native, key, safeguard):
    """Exercise the actual compiled candidate before allowing a download."""
    from uac_v3 import require
    _validate(key, safeguard)

    def scan(mask, count=1):
        m.physical = mask
        outputs = []
        for _ in range(count):
            m.write32(native.TICKS, m.read32(native.TICKS)+2)
            m.call(POLL)
            flags = m.read32(native.FLAGS)
            if flags & 1:
                m.write32(native.FLAGS, flags & ~1)
                raw = m.read32(native.RAW)
                if raw:
                    outputs.append(raw)
        return outputs

    for physical, rotated in [(KNOB, False), (key, False)] + ([(key ^ 12, True)] if key != SELECT else []):
        m = native.Machine(21, 0, image)
        m.write32(native.ORIENTATION, int(not rotated))
        knob = physical == KNOB
        threshold = KNOB_HOLD if knob else POWER_HOLD
        down = [0x10000000 | physical]
        hold = [0x20000000 | KNOB] if knob else []
        require(not scan(physical, threshold+1) and not scan(0) and not m.read32(PENDING),
                'A key carried through startup triggered an action')
        require(scan(physical, HOLD-1)==down and scan(0)==[0x40000000 | physical],
                'The shutdown scanner changed a tap')
        require(scan(physical, HOLD)==down and scan(0)==hold and not m.read32(PENDING),
                'A normal hold conflicted with shutdown')
        require(scan(physical, threshold-1)==down and not m.read32(PENDING),
                'Shutdown fired early or repeated an action')
        if knob and not safeguard:
            require(not scan(physical, 32) and scan(0)==hold and not m.read32(PENDING),
                    'Disabled emergency shutdown still active')
        else:
            require(not scan(physical) and m.read32(PENDING)==2,
                    'Assigned shutdown hold did not power off')
            m.write32(PENDING, 0)
            require(not scan(physical, threshold+1) and not scan(0) and not m.read32(PENDING),
                    'Shutdown fired twice or leaked a release')
    return 'PASS: assigned shutdown button, knob hold and emergency shutdown setting'
