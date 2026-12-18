"""Compile boot artwork and the optional player-side intro controls."""
import struct
from configuration import assemble


class AnimationCapacityError(ValueError):
    """The packed image section is too small. No image bytes have been written."""


def pack_mono_frame(bits):
    # Four vertical page bytes per column, least significant bit at the top.
    rows=bits.encode('ascii').translate(bytes.maketrans(b'01', b'\x01\x00'))
    frame=bytearray(512)
    for page in range(4):
        columns=0
        for bit in range(8):
            start=(page*8+bit)*128
            columns |= int.from_bytes(rows[start:start+128], 'little') << bit
        frame[page::4]=columns.to_bytes(128, 'little')
    return bytes(frame)


def install_mono_renderer(image, changes):
    # One row-chunk loop replaces the stock small, large, and remainder paths.
    # The original SDIV r0,r0,r4 encoding is used for the player's Thumb core.
    chunks = """
        mov.w r0,#512
        .byte 0x90,0xfb,0xf4,0xf0
        movs r5,r0
        beq finish
    next_chunk:
        cmp r5,r9
        it gt
        movgt r5,r9
        mul r8,r4,r5
        lsl.w r8,r8,#1
        ldr r0,=0x0300c490
        ldr r0,[r0]
        add r0,r6
        add r1,sp,#8
        mov r2,r8
        bl 0x03069f5a
        add r1,sp,#8
        movs r0,#16
        strd r0,r1,[sp]
        uxth r0,r10
        uxth r1,r7
        uxth r2,r4
        uxth r3,r5
        bl 0x03069470
        add r6,r8
        add r7,r5
        sxth r7,r7
        sub.w r9,r9,r5
        cmp.w r9,#0
        bne next_chunk
    finish:
        addw sp,sp,#0x40c
        pop.w {r4,r5,r6,r7,r8,r9,r10,r11,pc}
        .ltorg
    """
    # Stock fullscreen IDs still use the original descriptor and blitter.
    # Packed frames are bytes. The stock RGB16 reader swaps each pair of bytes.
    # Read raw flash and update one complete LCD column per store.
    draw = """
        cmp r0,#240
        bhs packed
        movs r2,#0
        mov r1,r2
        b.n 0x030696ee
    packed:
        push {r4,r5,r6,lr}
        sub.w sp,sp,#512
        mov r6,sp
        mov r1,r6
        bl 0x030696de
        ldr r0,=0x0300c490
        ldr r0,[r0]
        ldr r1,[r6,#12]
        add r0,r1
        mov r1,r6
        movw r2,#512
        bl 0x0305652c
        ldr r0,=0x0300c7d8
        ldrh r1,[r0]
        ldr r0,=0x03007790
        add.w r0,r0,r1,lsl #14
        ldr r1,=0x0300c6f0
        ldrb r1,[r1]
        lsls r1,r1,#30
        asrs r1,r1,#31
        movs r2,#128
    column:
        ldr r3,[r6],#4
        eors r3,r1
        str r3,[r0],#128
        subs r2,#1
        bne column
        add.w sp,sp,#512
        pop.w {r4,r5,r6,lr}
        movs r0,#0
        movs r1,#0
        movs r2,#127
        movs r3,#31
        b.w 0x03069cc2
        .ltorg
    """
    packed_entry = 0x03069664
    for address,room,source in ((0x030695f6,packed_entry-0x030695f6,chunks),
                                (packed_entry,0x030696de-packed_entry,draw),
                                (0x030697a8,6,f'b.n {packed_entry:#x}')):
        blob=assemble(source,address,room)
        offset=image.patch(0,address,blob)
        changes.append(dict(kind='animation_renderer',offset=offset,length=len(blob)))


def pack_extra_frames(image, rows, extra, changes):
    # Reuse identical bitmaps, keeping the original names trailer and section bounds.
    section = next(s for s in image.sections if s['name'] == 'images')
    base = section['offset']
    end = max(r['offset'] + r['size'] for r in rows[:240]) - base
    count = 240 + len(extra)
    if count > 65535:
        raise AnimationCapacityError('Animation directory exceeds the player image format.')
    header = bytearray(image.d[base:base+32])
    struct.pack_into('<I', header, 16, count)
    directory = bytearray()
    payload = bytearray()
    offsets = {}
    start = max(rows[0]['offset']-base, 32+16*count)
    for index in range(count):
        if index < 240:
            row = rows[index]
            data = bytes(image.d[row['offset']:row['offset']+row['size']])
            descriptor = bytes(image.d[base+32+16*index:base+44+16*index])
        else:
            bits = extra[index-240]
            data = pack_mono_frame(bits)
            descriptor = struct.pack('<HHII',128,32,0,len(data))
        if data not in offsets:
            offsets[data] = start + len(payload)
            if offsets[data]+len(data)>end:
                raise AnimationCapacityError('Packed animation data exceeds the firmware image storage.')
            payload.extend(data)
        directory.extend(descriptor+struct.pack('<I',offsets[data]))
    if start>end:
        raise AnimationCapacityError('Boot frame directory exceeds the player image storage.')
    header.extend(directory)
    header.extend(bytes(start-len(header)))
    data = header+payload
    image.d[base:base+len(data)] = data
    changes.append(dict(kind='boot_image_directory',offset=base,length=len(data)))


def apply_shutdown(image, first, count, changes, frame_ms):
    # Both shutdown routines can reach the early and late draws in sequence.
    # Play the animation only at the late draw, including when the early stage is skipped.
    helper=0x03065088
    loop=0x03064ce4
    delay=0x03065040
    advance=0x03064cbe
    blocks=[
        (0x0306503a,6,'b.n 0x0306504a'),
        (0x03064cb8,6,'b.n 0x03064cc8'),
        (0x03065080,8,f'bl {helper:#x}\nmovs r4,#10\nb.n 0x0306509a'),
        (0x03064cdc,8,f'bl {helper:#x}\nmovs r4,#10\nb.n 0x03064cf8'),
        (helper,18,f'push {{r4,r5,r6,lr}}\nmovw r4,#{first}\nmovw r5,#{count}\nmovw r6,#{frame_ms}\nb.w {loop:#x}'),
        (loop,20,f'bl 0x03067090\nmov r0,r4\nbl 0x030697a8\nbl 0x0306a736\nb.w {delay:#x}'),
        (delay,10,f'mov r0,r6\nbl 0x0306a9ec\nb.w {advance:#x}'),
        (advance,10,f'adds r4,#1\nsubs r5,#1\nbne.n {loop:#x}\npop {{r4,r5,r6,pc}}'),
    ]
    for address,size,source in blocks:
        offset=image.patch(0,address,assemble(source,address,size))
        changes.append(dict(kind='shutdown_animation',offset=offset,length=size))


def apply_intro(image, rows, intro, changes, shutdown=(), rates=None, saver=()):
    """Pack independent sequences into one directory and return the first saver ID."""
    rates = rates or {}
    frame_ms = round(1000 / rates.get('boot',40))
    extra = intro.get('frames',[])
    skip = intro.get('skip',False)
    replace = intro.get('replace',False)
    # A still (and an empty sequence) is compiled into native bitmap 1.
    shutdown=shutdown if len(shutdown)>1 else ()
    if extra or shutdown or saver:
        pack_extra_frames(image,rows,[*extra,*shutdown,*saver],changes)
        install_mono_renderer(image,changes)
    if shutdown:
        apply_shutdown(image,240+len(extra),len(shutdown),changes,round(1000 / rates.get('shutdown',40)))
    # The stock loop advances into ID 240 before repainting its last logo.
    # Bound it to 239 even when the screensaver is the only new artwork.
    if extra or skip or replace or shutdown or saver or 'boot' in rates:
        apply_boot_loop(image, changes, intro, rates, frame_ms)
    return 240+len(extra)+len(shutdown)


def apply_boot_loop(image, changes, intro, rates, frame_ms):
    extra = intro.get('frames',[])
    skip = intro.get('skip',False)
    replace = intro.get('replace',False)

    def patch(kind, address, data):
        off=image.patch(0,address,data)
        changes.append(dict(kind=kind,offset=off,length=len(data)))

    timed_first_frame = replace or 'boot' in rates
    if timed_first_frame:
        # Keep the LCD startup delay separate from the first artwork frame.
        patch('intro_first_frame',0x030505fa,b'\x00\xbf'*3)
        if replace and not extra:
            patch('intro_loop',0x03050628,assemble("movs r0,#0\npop {r4,r5,r6,pc}",0x03050628,48))
            return

    # The adjacent volume display expands a byte into three ASCII digits.
    # The equivalent division loop frees 52 resident bytes for polling input.
    if skip:
        digits = """
            movs r2,#4
        digit:
            movs r1,#0
        divide:
            cmp r0,#10
            blo store
            subs r0,#10
            adds r1,#1
            b divide
        store:
            adds r0,#48
            strh r0,[r7,r2]
            mov r0,r1
            subs r2,#2
            bpl digit
            b.n 0x03050348
        """
        patch('intro_display_digits',0x030502f6,assemble(digits,0x030502f6,26))
        mask = 64 if intro['key']=='SELECT' else 12
        # Use the stock physical-key sampler with a private, cleared stack word.
        # STMDB/PUSH leaves the caller's stack aligned at every native call.
        poll=f"""
            push {{r3,lr}}
            movs r0,#0
            str r0,[sp]
            mov r0,sp
            bl 0x030675ec
            ldr r0,[sp]
            tst r0,#{mask}
            bne pressed
            mov r0,r5
        """
        if intro['knob']:
            poll+=f"""
                ldr r1,=0x50030050
                ldr r1,[r1]
                ubfx r1,r1,#14,#2
                cmp r6,r1
                it ne
                movne r0,#{max(1,round(frame_ms/5))}
                cmp r6,#4
                it eq
                moveq r0,r5
                mov r6,r1
            """
        poll+="""
            pop {r3,pc}
        pressed:
            movs r0,#0
            pop {r3,pc}
            .ltorg
        """
        patch('intro_input',0x03050310,assemble(poll,0x03050310,56))
    last = 239+len(extra)
    first = 240 if replace else 204 if timed_first_frame else 205
    code = f'movs r4,#{first}\n'
    if skip:
        code += f'movw r5,#{frame_ms}\n'
    if skip and intro['knob']:
        code += 'movs r6,#4\n'
    code += """
    next:
        bl 0x03067090
        mov r0,r4
        bl 0x030697a8
        bl 0x0306a736
    """
    code += 'bl 0x03050310\ncbz r0,done\n' if skip else f'movw r0,#{frame_ms}\n'
    code += f"""
        bl 0x0306a9ec
        adds r4,#1
        movw r0,#{last}
        cmp r4,r0
        bls next
    done:
        movs r0,#0
        pop {{r4,r5,r6,pc}}
        .ltorg
    """
    patch('intro_loop',0x03050628,assemble(code,0x03050628,48))

