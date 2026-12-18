"""V3 knob actions and screen routing after physical shutdown recognition."""
from copy import deepcopy
import hashlib

from build_controls_v8 import branch
from configuration import assemble
from control_configuration import ACTION, SCROLL_ACTION, SLOTS


ENVIRONMENTS = ('menu', 'playback', 'scroll', 'confirm')
SCREEN = 'SCREEN ON / OFF'
READER = 0x03063ac2
INPUT_RETURN = 0x03063cbf
# One unreferenced resident diagnostic dump routine in the verified V3 image.
BASE, END = 0x03051276, 0x03051328
GATE, DECODE, TABLE = BASE + 2, BASE + 98, BASE + 130
DIGEST = '6e618c76af3af7c7ea6437ad6fb42369b05914496cb6143de489857d9b98e52d'
SCREEN_READ, SLEEP, REPEAT, LIMIT = 0x0305132c, 0x0305137c, 0x030513bc, 0x03051418
# Next retired diagnostic routine, between the saver activity hook and the
# physical shutdown scanner. Keep its first instruction as a safe return.
DOUBLE, KNOB_ACTION, DOUBLE_END = 0x03051480, 0x030514a0, 0x03051580
DOUBLE_DIGEST = 'c113dd50fb845e02c55179a18ec69e6e04700653b508335435533817daad6fdc'


def screen_environments(bindings):
    return {env for env in ENVIRONMENTS if any(SCREEN in bindings[control][env].values()
                                                for control in ('select', 'rocker'))}


def effective_bindings(bindings, key, reserved='NONE'):
    """The scanner consumes this hold. It cannot also serve as a wake gesture."""
    if key == 'knob':
        return bindings
    control, gesture = {'select': ('select', 'hold'), 'left': ('rocker', 'down_hold'),
                        'right': ('rocker', 'up_hold')}[key]
    effective = deepcopy(bindings)
    for env in ENVIRONMENTS:
        effective[control][env][gesture] = reserved
    return effective


def install(image, patch, sources, press, screen_envs=(), saver=False, hold=None, doubles=None, lock=None):
    off, available = image.region(0, BASE)
    size = END - BASE
    if available < size or hashlib.sha256(image.d[off:off+size]).hexdigest() != DIGEST:
        raise ValueError('Unexpected V3 power press code space')
    if screen_envs or hold or doubles:
        consumed = _install_screen_action(image, patch, sources, saver,
                                           KNOB_ACTION if doubles else SCREEN_READ, lock)
    if not doubles and not hold and (not press or all(action == SCREEN for action in press.values())):
        return
    entry = image.region(0, READER)[0]
    if image.d[entry:entry+4] != bytes.fromhex('14f0010f'):
        raise ValueError('Unexpected V3 power press reader')

    # The reader has consumed the raw key and updated the idle timer. Its
    # stack contains the caller's saved r5 (tag), r6 (environment) and LR.
    # Preserve native screen bindings, USB DAC and other readers.
    sleep_branch = f'beq.w {SLEEP:#x}\n        and r3,r3,#15' if screen_envs else 'beq wake'
    select_action = f"""
        ldrb r3,[r3,r2]
        cmp r3,#{ACTION[SCREEN]}
        beq native
        @ The stock scanner emits phase 4 for taps and phase 5 after holds.
        lsrs r2,r4,#28
        cmp r2,#4
        bne.w 0x03063d26
        ldrb r2,[r7]
        cmp r2,#1
        {sleep_branch}
    """
    wake = """
        movs r0,#0x19
        bl 0x0306b9a0
        b.w 0x03063d26
    """
    if hold:
        # The alternate scanner resolves taps (4) and holds (2) on release.
        # Neither a held shutdown nor a carried key gets a release action.
        screen_envs = set(screen_envs) | {env for env in ENVIRONMENTS if hold[env] == SCREEN}
        select_action = f"""
            lsrs r1,r4,#28
            cmp r1,#2
            it eq
            addeq r2,#4
            it ne
            cmpne r1,#4
            bne.w 0x03063d26
            ldrb r3,[r3,r2]
            ldrb r2,[r7]
            cmp r2,#1
            beq.w {SLEEP:#x}
            and r3,r3,#15
            cmp r3,#{ACTION[SCREEN]}
            beq.n {TABLE+8:#x}
        """
        wake = ''
    resolve = f"""
        ldr r3,={TABLE:#x}
        {select_action}
        orr r4,r3,#0x01000000
        b.w 0x03063c62
    wake:
        {wake}
    """
    if doubles:
        # The shared button handler recognizes phase 1 (down), 4 (tap
        # release) and 2 (ordinary hold). Factory holds are power only.
        phases = 'cmp r1,#2\n        beq mark' if hold else ''
        resolve = f"""
        lsrs r1,r4,#28
        {phases}
        cmp r1,#1
        beq mark
        cmp r1,#4
        bne.w 0x03063d26
    mark:
        orr r4,r4,#12
        b.w 0x03063c62
        """
    gate = assemble(f"""
        bic r2,r4,#0xf0000000
        cmp r2,#1
        bne native
        ldr r2,[sp,#36]
        ldr r3,={INPUT_RETURN:#x}
        cmp r2,r3
        bne native
        ldr r2,[sp,#4]
        cmp r2,#0xc9
        beq native
        cmp r2,#0x7d
        beq native
        ldr r2,[sp,#8]
        cmp r2,#3
        bhi native
        {resolve}
    native:
        tst r4,#1
        bx lr
        .ltorg
    """, GATE, DECODE-GATE)

    if doubles:
        _install_double(image, patch, sources, gate, press, doubles, hold, screen_envs, saver, lock, consumed)
        return

    # The tag carries a resolved action directly to the normal dispatcher.
    # Z selects the side button, N selects a power tap, otherwise keep the
    # regular rocker/wheel path. No double-tap timer or second power key.
    decode = assemble("""
        bic r2,r4,#15
        cmp r2,#0x01000000
        bne ordinary
        uxtb r0,r1
        cmp r0,#16
        bx lr
    ordinary:
        cmp r1,#0x40
        beq done
        cmp r1,#0x10
        it lo
        lsllo r1,r1,#2
        movs r0,#1
    done:
        bx lr
    """, DECODE, TABLE-DECODE)
    original = '''cmp r1,#0x40
    beq select
    cmp r1,#0x10
    it lo
    lsllo r1,r1,#2'''
    if sources['input'].count(original) != 1:
        raise ValueError('Unexpected V3 button decoder')
    # Skip the first two instructions that look up an ordinary binding.
    dispatch = SLOTS['action'][0] + 4
    sources['input'] = sources['input'].replace(
        original, f'bl {DECODE:#x}\n    beq select\n    bmi.w {dispatch:#x}')
    table = bytes((SCROLL_ACTION if env == 'scroll' else ACTION)[press[env]] |
                  (128 if env in screen_envs and press[env] != SCREEN else 0)
                  for env in ENVIRONMENTS)
    if hold:
        table += bytes((SCROLL_ACTION if env == 'scroll' else ACTION)[hold[env]] |
                       (128 if hold[env] != SCREEN else 0) for env in ENVIRONMENTS)
        table += assemble("""
            movs r0,#0x17
            bl 0x0306b9a0
            b.w 0x03063d26
        """, TABLE+8, END-TABLE-8)
    patch('power_press', 0, BASE, b'\x70\x47' + gate + decode + table)
    patch('power_press_reader', 0, READER, branch(READER, GATE, 'bl'))


def _install_double(image, patch, sources, gate, press, doubles, hold, screen_envs, saver, lock, consumed):
    """Use the same context-aware tap timer as Select, without taking its slots."""
    from saver_runtime import PREFERENCE, STATE, WAKE_KEY
    start = DOUBLE-2
    off, room = image.region(0, start)
    if room < DOUBLE_END-start or hashlib.sha256(image.d[off:off+DOUBLE_END-start]).hexdigest() != DOUBLE_DIGEST:
        raise ValueError('Unexpected V3 knob double press code space')

    table = bytearray()
    for env in ENVIRONMENTS:
        actions = SCROLL_ACTION if env == 'scroll' else ACTION
        held = hold[env] if hold else 'NONE'
        # A single tap can always wake a player with no other screen control.
        fallback = env not in screen_envs and SCREEN not in (held, doubles[env])
        table.extend((actions[press[env]], actions[doubles[env]], actions[held], int(fallback)))

    # Tag 13 survives the temporary pending-tap token. Never write the
    # ordinary table's slots 13..15, which belong to DAC and rocker repeats.
    decode = assemble("""
        movs r0,#13
        cmp r1,#13
        beq done
        movs r0,#0
        cmp r1,#0x40
        beq done
        cmp r1,#0x10
        it lo
        lsllo r1,r1,#2
        cmp r0,#1
    done:
        bx lr
    """, DECODE, TABLE-DECODE)
    # Only start the wait if this environment has a double action. Preserve
    # r0 and r2, the pending slot and the address of the gesture timer.
    double = assemble(f"""
        and r1,r0,#15
        cmp r1,#13
        beq knob
        ldr r1,={SLOTS['table'][0]+1:#x}
        ldrb r1,[r1,r0]
        bx lr
    knob:
        ldr r1,={TABLE+1:#x}
        add r1,r1,r6,lsl #2
        ldrb r1,[r1]
        bx lr
        .ltorg
    """, DOUBLE, KNOB_ACTION-DOUBLE)
    wake_saver = f"""
        ldr r3,={PREFERENCE:#x}
        ldrb r3,[r3]
        cbnz r3,dark
        ldr r3,={STATE:#x}
        ldrh r2,[r3,#4]
        cbz r2,dark
        movs r2,#0
        str r2,[r3,#4]
        ldr r3,={WAKE_KEY:#x}
        strb r2,[r3]
        b wake
    """ if saver else ''
    ordinary = f'bne.w {SCREEN_READ:#x}'
    shared = ''
    dark = 'cbz r1,ignore'
    if lock:
        import softlock
        ordinary = 'bne ordinary'
        shared = softlock.ordinary_lookup(consumed)
        dark = 'cbnz r1,wake\n' + softlock.dark_actions(lock)
    action = assemble(f"""
        and r1,r4,#15
        cmp r1,#13
        {ordinary}
        and r1,r0,#15
        subs r1,#13
        ldr r2,={TABLE:#x}
        add r2,r2,r6,lsl #2
        ldrb r0,[r2,r1]
        @ Only a single tap (slot zero) can use the fallback wake.
        cmp r1,#0
        ite eq
        ldrbeq r1,[r2,#3]
        movne r1,#0
        {shared}
        ldr r3,=0x0300c800
        ldrb r3,[r3]
        cmp r3,#1
        beq sleeping
        cmp r0,#{ACTION[SCREEN]}
        it ne
        bxne lr
        movs r0,#0x17
        b post
    sleeping:
        {wake_saver}
    dark:
        cmp r0,#{ACTION[SCREEN]}
        beq wake
        {dark}
    wake:
        movs r0,#0x19
    post:
        push {{r1,lr}}
        bl 0x0306b9a0
        movs r0,#0
        pop {{r1,pc}}
    ignore:
        movs r0,#0
        bx lr
        .ltorg
    """, KNOB_ACTION, DOUBLE_END-KNOB_ACTION)
    def replace(name, old, new):
        if sources[name].count(old) != 1:
            raise ValueError(f'Unexpected V3 knob gesture layout in {name}')
        sources[name] = sources[name].replace(old, new)
    replace('input', '''cmp r1,#0x40
    beq select
    cmp r1,#0x10
    it lo
    lsllo r1,r1,#2''', f'bl {DECODE:#x}\n    beq button')
    replace('input', 'select:\n    movs r0,#0\n', '')
    replace('buttons', 'ldr r1,=table+1\n    ldrb r1,[r1,r0]', f'bl {DOUBLE:#x}')
    patch('power_press', 0, BASE, b'\x70\x47' + gate + decode + bytes(table))
    patch('power_double', 0, start, b'\x70\x47' + double + action)
    patch('power_press_reader', 0, READER, branch(READER, GATE, 'bl'))


def _install_screen_action(image, patch, sources, saver, action_read, lock):
    from saver_runtime import PREFERENCE, STATE, WAKE_KEY
    start = SCREEN_READ-4
    off, room = image.region(0, start)
    if room < LIMIT-start or hashlib.sha256(image.d[off:off+LIMIT-start]).hexdigest() != (
            'af95e934fb95a0a7472800b827209bb5fa381b09c385891858fa9feec252014d'):
        raise ValueError('Unexpected V3 screen button space')
    # Resolve the table entry before the ordinary dispatcher, where codes
    # above 13 otherwise reach Favorites. Return NONE after toggling so the
    # same gesture cannot also invoke a media or navigation action.
    lookup = 'ldr r1,=table\n    ldrb r0,[r1,r0]'
    if sources['action'].count(lookup) != 1:
        raise ValueError('Unexpected V3 action lookup')
    # One gesture may both wake the saver on key-down and resolve as a
    # screen toggle on release. Consume the wake once, including double taps.
    consumed = f"""
        ldr r2,={WAKE_KEY:#x}
        ldrb r3,[r2]
        movs r1,#0
        strb r1,[r2]
        cbz r3,dispatch
        cmp r0,#{ACTION[SCREEN]}
        it eq
        moveq r0,#0
    dispatch:
    """ if saver else ''
    reader = assemble(f"""
        ldr r1,={SLOTS['table'][0]:#x}
        ldrb r0,[r1,r0]
        {consumed}
        cmp r0,#{ACTION[SCREEN]}
        it ne
        bxne lr
        push {{r1,lr}}
        ldr r1,=0x0300c800
        ldrb r0,[r1]
        cmp r0,#1
        ite eq
        moveq r0,#0x19
        movne r0,#0x17
        bl 0x0306b9a0
        movs r0,#0
        pop {{r1,pc}}
        .ltorg
    """, SCREEN_READ, SLEEP-SCREEN_READ)
    # Bit 7 marks a reachable screen binding in this environment. A dark
    # display then ignores the short knob tap. A visible saver always wakes.
    live_saver = f"""
        ldr r0,={PREFERENCE:#x}
        ldrb r0,[r0]
        cbnz r0,ignore
        ldr r0,={STATE:#x}
        ldrh r1,[r0,#4]
        cbz r1,ignore
        movs r1,#0
        str r1,[r0,#4]
        b.n wake
    """ if saver else ''
    sleep = assemble(f"""
        tst r3,#128
        beq wake
        {live_saver}
    ignore:
        b.w 0x03063d26
    wake:
        movs r0,#0x19
        bl 0x0306b9a0
        b.w 0x03063d26
        .ltorg
    """, SLEEP, REPEAT-SLEEP)
    # V3 opens the main menu after seven Select repeats. Suppress that
    # shortcut during a softlock or a display gesture, even after wake.
    repeat_guard = ''
    if lock:
        repeat_guard = """
            ldrb r0,[r7]
            cmp r0,#1
            beq.w 0x03063d26
        """
        if lock['mode'] == 'wake':
            repeat_guard += """
                ldr r0,=0x030040fc
                ldr r0,[r0]
                cmp r0,#0x200
                beq.w 0x03063d26
            """
    repeat = assemble(f"""
        ldr r0,=0x30000040
        cmp r4,r0
        bne original
        ldr r0,[sp,#36]
        ldr r1,={INPUT_RETURN:#x}
        cmp r0,r1
        bne original
        {repeat_guard}
        ldr r0,[sp,#8]
        cmp r0,#3
        bhi original
        ldr r1,={SLOTS['table'][0]+2:#x}
        lsls r0,r0,#4
        ldrb r0,[r1,r0]
        cmp r0,#{ACTION[SCREEN]}
        beq.w 0x03063d26
    original:
        b.w 0x03063b56
        .ltorg
    """, REPEAT, LIMIT-REPEAT)
    handlers = reader + sleep
    if lock:
        import softlock
        # All bindings share KNOB_ACTION in this layout. Reuse the vacant
        # reader and sleep slots for wake-on-input before gesture resolution.
        handlers = softlock.install_input(image, patch, sources, lock, saver, SCREEN_READ, REPEAT-SCREEN_READ)
    patch('screen_action', 0, start, bytes.fromhex('704700bf') + handlers + repeat)
    patch('screen_hold_repeat', 0, 0x03063b00, branch(0x03063b00, REPEAT))
    # BL replaces two 16-bit instructions. Knob taps still enter at +4.
    sources['action'] = sources['action'].replace(lookup, f'bl {action_read:#x}')
    return consumed
