"""Playback mode, optional main menu shortcut and power settings for V3."""
import struct
from build_controls_v8 import branch
from configuration import assemble, ICON_ADDRESSES
from library_v3 import writer, labels


def install_power(image, project, changes):
    options = project['powerSaving']
    _, patch = writer(image, changes)
    if options['decoderClocks']:
        for rows, mhz in ((range(5,12),96), ((14,15,16),192), ((19,20),240)):
            for row in rows:
                # Keep the request id and the normal additional EQ/mixer requests.
                addr = 0x03077674 + 28*row
                if image.u32(image.region(0,addr)[0]) != row:
                    raise ValueError('Unexpected V3 clock request table')
                request = struct.pack('<6I',0,0,0,0,mhz*1000000,mhz*1000000)
                patch('power_decoder',0,addr+4,request)
    if options['idleSleep']:
        patch('power_idle',0,0x03064fcc,bytes.fromhex('1f20'))
        patch('power_inhibit',0,0x03064fd4,bytes.fromhex('08d0'))
    if options['wheelPolling']:
        for mod,addr in ((0,0x0306bc2c),(1,0x0307b378),(9,0x0307d806),(33,0x03083748)):
            patch('power_wheel',mod,addr,assemble('mov.w r2,#1000',addr,4))


def install_playback_mode(image, changes):
    # V3 resets the loop mode to Sequential on a firmware date change
    # (s01 0307aa6a) but restores the old shuffle flag independently.
    # Derive the playlist flag from the validated mode used by the icon,
    # including on ordinary boots with previously inconsistent settings.
    address = 0x0307ae4e
    original = bytes.fromhex('94f86f2087f86f20012a84bf95f82c2087f86f20')
    offset, room = image.region(1, address)
    if room < len(original) or image.d[offset:offset+len(original)] != original:
        raise ValueError('Unexpected V3 playback mode restore layout')
    source = """
        ldrb.w r2,[r7,#0x6d]
        and r2,r2,#3
        cmp r2,#3
        ite eq
        moveq r2,#1
        movne r2,#0
        strb.w r2,[r7,#0x6f]
    """
    _, patch = writer(image, changes)
    patch('playback_mode_restore', 1, address, assemble(source, address, len(original)))


def install_shuffle(image, project, changes):
    c = project['configuration']
    order = [i for i in c['order'] if c['menus'][i]['enabled']]
    if 5 not in order:
        return
    write, patch = writer(image, changes)
    labels(write, image, (0x85,))
    bits = project['shuffleIcon']
    pixels = bytes(sum((bits[20*(y+b)+x]=='0')<<b for b in range(8))
                   for y in (0,8) for x in range(20))
    patch('shuffle_icon',21,ICON_ADDRESSES[5],pixels)
    # Share the stock storage checks with Media Library, even after reordering.
    # Use a transient title to request one synthetic All Songs selection.
    route = f"""
        ldr r1,=0x0300c4ae
        ldr r2,=0x0300e6f0
        ldrh r2,[r2]
        cmp r2,#{order.index(5)}
        bne browser
        ldr r2,=0x0300c1c0
        ldrh r2,[r2]
        cbz r2,browser
        movs r0,#1
        strh r0,[r1]
        movs r0,#0
        ldr r1,=0x0300c5be
        strb r0,[r1]
        strh r0,[sp]
        movs r0,#0x85
        strh r0,[sp,#2]
        mov r1,sp
        movs r0,#2
        b.w 0x0307aeea
    browser:
        movs r0,#0
        b.w 0x0307aee0
        .ltorg
    """
    patch('shuffle_route',21,0x0307a89c,assemble(route,0x0307a89c,0x78))
    patch('shuffle_dispatch',21,0x0307aedc,branch(0x0307aedc,0x0307a89c))
    if len(order)==6:
        # The stock strip draws five positions in both the sliding and still pass.
        extra = """
            push {r0-r6,lr}
            ldr r4,=0x030048e8
            ldrb r2,[r4,#10]
            adds r2,#3
            cmp r2,#6
            bhs done
            ldrsh r0,[r4,#2]
            adds r0,#75
            ldrsh r1,[r4]
            ldr r3,=0x0307a854
            bl 0x03050a54
        done:
            pop {r0-r6,lr}
            b.w 0x0305082e
            .ltorg
        """
        patch('shuffle_strip',21,0x0307a914,assemble(extra,0x0307a914,48))
        for where in (0x0307b70c,0x0307b7c2):
            patch('shuffle_strip_call',21,where,branch(where,0x0307a914,'bl'))

    # Intercept the store *after* the configured key reader so normal bindings
    # still see their real caller. Consume the title once, even for an empty list.
    key = """
        ldr r1,=0x0300e7f4
        ldrh r2,[r1]
        cmp r2,#0x85
        bne save
        movs r2,#0x5a
        strh r2,[r1]
        ldr r3,=0x0300ea58
        ldrh r1,[r3]
        cbz r1,save
        ldr r2,=0x0300c170
        ldr r0,[r2]
        ldr r2,=0xe000e018
        ldr r2,[r2]
        eors r0,r2
        .byte 0xb0,0xfb,0xf1,0xf2  @ udiv r2,r0,r1
        mls r0,r2,r1,r0
        strh r0,[r3,#12]
        ldr r2,=0x0300c1fd
        ldrb r0,[r2]
        and r0,r0,#4
        adds r0,#3
        strb r0,[r2]
        movs r0,#1
        strb r0,[r2,#2]
        ldr r2,=0x03004102
        movs r0,#2
        strb r0,[r2]
        push {r4,lr}
        movw r0,#0x113
        bl 0x0306b9a0
        movw r0,#0x114
        bl 0x0306b9a0
        pop {r4,lr}
        ldr r0,=0x40000040
    save:
        str r0,[sp,#0x120]
        bx lr
        .ltorg
    """
    patch('shuffle_key',23,0x0307b1b0,assemble(key,0x0307b1b0,148))
    patch('shuffle_key_call',23,0x0307cc82,branch(0x0307cc82,0x0307b1b0,'bl'))
    # The spare byte above the menu-memory halfword belongs to this session.
    # 2 = first track pending, 1 = shortcut shuffle. Only explicit track opens
    # consume it. Browsing menus and ordinary next-track transitions do not.
    for mod,entry,tail,sites in (
        (23,0x0307b244,0x0307b270,(0x0307cf50,)),
        (31,0x0307c798,0x0307c7c8,(0x0307c882,0x0307d4f2,0x0307d844))):
        # Keep the two diagnostic string addresses in the file browser valid.
        if mod==31:
            for addr in (entry-4,tail-4):
                patch('shuffle_diagnostic',mod,addr,bytes(4))
        start = f"""
            ldr r2,=0x03004102
            ldrb r3,[r2]
            cbz r3,open
            subs r3,#1
            strb r3,[r2]
            bne open
            ldr r2,=0x0300c1fd
            ldrb r3,[r2,#2]
            cbz r3,open
            movs r3,#0
            strb r3,[r2,#2]
            ldrb r3,[r2]
            and r3,r3,#4
            strb r3,[r2]
            b.n {tail:#x}
        open:
            b.w 0x0306bbca
            .ltorg
        """
        finish = """
            push {r0,r1,r4,lr}
            movw r0,#0x113
            bl 0x0306b9a0
            movw r0,#0x114
            bl 0x0306b9a0
            pop {r0,r1,r4,lr}
            b.w 0x0306bbca
        """
        patch('shuffle_manual',mod,entry,assemble(start,entry,44))
        patch('shuffle_manual_events',mod,tail,assemble(finish,tail,28))
        for addr in sites:
            patch('shuffle_manual_call',mod,addr,branch(addr,entry,'bl'))

    # All Songs opens a track through the list extension (24), which runs
    # alongside its parent (23). Both a new track and a pick of the current
    # track must consume the first selection, just like the parent path.
    for addr in (0x0307d6a8, 0x0307db4c):
        off, room = image.region(24, addr)
        if room < 4 or image.d[off:off+4] != branch(addr, 0x0306bbca, 'bl'):
            raise ValueError('Unexpected V3 All Songs playback route')
        patch('shuffle_manual_call', 24, addr, branch(addr, 0x0307b244, 'bl'))
