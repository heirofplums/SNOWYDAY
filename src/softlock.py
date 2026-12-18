"""Fully dark display policy, after V3 physical shutdown and gesture recognition."""
from build_controls_v8 import branch
from configuration import assemble
from control_configuration import ACTION, SLOTS


def install_input(image, patch, sources, settings, saver, start, size):
    # V3 wakes on rotation before looking up the wheel assignment. Let the
    # regular input caller see the turn, including its normal orientation.
    site = 0x03063316
    off = image.region(0, site)[0]
    if image.d[off:off+2] != bytes.fromhex('ebd1'):
        raise ValueError('Unexpected V3 dark wheel handler')
    patch('softlock_wheel', 0, site, branch(site, 0x030632f0, 'b.n'))
    if settings['mode'] != 'wake':
        return bytes(size)

    # Check before gesture resolution so even NONE wakes, without waiting for
    # a double-click timer. The native power scanner still owns shutdown.
    # 0x200 is outside the single/double/held gesture slots. It discards the
    # rest of this wake press, including a release in another environment.
    # The next fresh down replaces it normally. Wheel turns are complete keys.
    original = 'mov r4,r0\n    bic r1,r4,#0xf0000000'
    if sources['input'].count(original) != 1:
        raise ValueError('Unexpected V3 gesture entry')
    sources['input'] = sources['input'].replace(original, f'bl {start:#x}\n    nop')
    visible_saver = ''
    if saver:
        from saver_runtime import PREFERENCE, STATE
        visible_saver = f"""
            ldr r3,={PREFERENCE:#x}
            ldrb r3,[r3]
            cbnz r3,wake
            ldr r3,={STATE:#x}
            ldrh r3,[r3,#4]
            cbnz r3,done
        """
    return assemble(f"""
        mov r4,r0
        bic r1,r4,#0xf0000000
        cbz r1,done
        ldr r2,=0x030040fc
        cmp r1,#0x4000
        bhs check
        lsrs r3,r4,#28
        cmp r3,#1
        beq check
        ldr r3,[r2]
        cmp r3,#0x200
        beq consume
    check:
        ldr r3,=0x0300c800
        ldrb r3,[r3]
        cmp r3,#1
        bne done
        {visible_saver}
    wake:
        mov.w r3,#0x200
        str r3,[r2]
        push {{r1,lr}}
        movs r0,#0x19
        bl 0x0306b9a0
        pop.w {{r1,lr}}
    consume:
        movs r4,#0
        movs r1,#0
    done:
        bx lr
        .ltorg
    """, start, size)


def ordinary_lookup(consumed):
    """Merge side keys and wheel with the knob after resolving their actions."""
    return f"""
        b route
    ordinary:
        ldr r1,={SLOTS['table'][0]:#x}
        ldrb r0,[r1,r0]
        {consumed}
        movs r1,#0
    route:
    """


def dark_actions(settings):
    # Screen On / Off and the existing last-resort wake are handled first.
    # A separate allowed-action mask prevents a hidden navigation, Favorite
    # or Repeat operation regardless of which physical input produced it.
    if settings['mode'] != 'selected':
        return 'b ignore'
    mask = 0
    if settings['playPause']:
        mask |= 1 << ACTION['PLAY / PAUSE']
    if settings['tracks']:
        mask |= (1 << ACTION['PREVIOUS TRACK']) | (1 << ACTION['NEXT TRACK'])
    volume = ''
    if settings['volume']:
        import softlock_volume
        volume = f"""
            cmp r0,#{ACTION['VOLUME +']}
            beq.w {softlock_volume.MARK:#x}
            cmp r0,#{ACTION['VOLUME −']}
            beq.w {softlock_volume.MARK:#x}
        """
    return f"""
        {volume}
        movw r2,#{mask}
        lsrs r2,r2,r0
        tst r2,#1
        beq ignore
        bx lr
    """
