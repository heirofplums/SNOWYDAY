"""Play large intros from SNOWBOOT.BIN after the official V3 updater scan."""
import hashlib
import struct

from configuration import assemble

NAME = 'SNOWBOOT.BIN'
MAGIC = b'SDB1'
SECTOR = 512
START, OPEN, PLAY = 0x03051878, 0x030518e8, 0x03051984
SCAN = 0x0307b792


def effective_project(project):
    # The sidecar owns the entire timeline, including retained stock frames.
    # Use the embedded compiler's empty replacement to keep LCD initialization
    # while suppressing both the first logo draw and the early animation loop.
    return {**project, 'intro': {'replace': True}, 'animationFps': {
        key: value for key, value in project.get('animationFps', {}).items() if key != 'boot'
    }}


def frames_for(project):
    frames = project.get('intro', {}).get('frames', [])
    if not frames or project['intro'].get('replace'):
        return frames
    from firmware import stock_image, asset_table, pixels
    stock = stock_image()
    rows = asset_table(stock)
    return [project['assets'].get(str(i)) or pixels(stock, rows[i]) for i in range(204, 240)] + frames


def write_animation(project, target):
    from boot import pack_mono_frame
    frames = frames_for(project)
    if not 1 <= len(frames) <= 65535:
        raise ValueError('External animation needs 1 to 65535 frames.')
    period = round(1000 / project.get('animationFps', {}).get('boot', 40))
    intro = project['intro']
    mask = (12 if intro.get('key') == 'VOLUME' else 64) if intro.get('skip') else 0
    header = struct.pack('<4sIIBB', MAGIC, len(frames), period, mask, bool(intro.get('skip') and intro.get('knob')))
    with target.open('wb') as out:
        out.write(header.ljust(SECTOR, b'\0'))
        for bits in frames:
            out.write(pack_mono_frame(bits))
    with target.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return dict(file=NAME, frames=len(frames), bytes=target.stat().st_size, sha256=digest)


def install(image, changes):
    # Three consecutive UART-only display diagnostics in resident module 0.
    # Keep their callable entry points as immediate returns. The new entry points
    # live inside their old bodies, outside the filesystem cache and overlay RAM.
    def patch(module, address, data):
        off = image.patch(module, address, data)
        changes.append(dict(kind='external_boot_reader', offset=off, length=len(data)))

    for start, expected in ((START, b'\x2d\xe9\xf0\x41'), (OPEN, b'\x2d\xe9\xf8\x4f'), (PLAY, b'\x2d\xe9\xf8\x4f')):
        offset = image.region(0, start-2)[0]
        if image.d[offset:offset+4] != expected:
            raise ValueError('Unexpected stock display diagnostic.')
        patch(0, start-2, b'\x70\x47')

    # Exactly the post-scan call in overlay 1. All install and recovery paths
    # retain precedence. Never mount, format, or change the selected drive.
    original = assemble('bl 0x0306031c', SCAN, 4)
    at = image.region(1, SCAN)[0]
    if image.d[at:at+4] != original:
        raise ValueError('Unexpected stock updater scan.')
    patch(1, SCAN, assemble(f'bl {START:#x}', SCAN, 4))
    patch(0, START, assemble("""
        push {r4,r5,r6,r7,r8,r9,r10,lr}
        bl 0x0306031c
        movw r0,#411
        bl 0x0306ba00
        cbnz r0,done
        ldr r0,=0x03077e74
        ldr r1,[r0,#8]
        ldr r2,=0x30002
        cmp r1,r2
        bne done
        ldrb r1,[r0,#1]
        cmp r1,#2
        bne done
        ldrh r1,[r0,#12]
        cmp r1,#512
        bne done
        adr r0,root
        adr r1,name
        adr r2,mode
        bl 0x0305c1c2
        cmp r0,#8
        bhs done
        mov r4,r0
        sub.w sp,sp,#520
        bl 0x030518e8
        add.w sp,sp,#520
        mov r0,r4
        bl 0x0305c388
    done:
        pop {r4,r5,r6,r7,r8,r9,r10,pc}
        .align 2
    root:
        .byte 92,0,0,0
    mode:
        .byte 82,0,0,0
    name:
        .ascii "SNOWBOOTBIN"
        .byte 0
        .ltorg
    """, START, 0x030518e6-START))
    patch(0, OPEN, assemble("""
        mov r10,lr
        mov r0,sp
        movw r1,#512
        mov r2,r4
        bl 0x0305c4a2
        cmp r0,#512
        bne done
        ldr r0,[sp]
        ldr r1,=0x31424453
        cmp r0,r1
        bne done
        ldr r5,[sp,#4]
        cbz r5,done
        lsrs r0,r5,#16
        bne done
        ldr r6,[sp,#8]
        cmp r6,#17
        blo done
        cmp r6,#1000
        bhi done
        ldrb.w r8,[sp,#12]
        cmp r8,#0
        beq size
        cmp r8,#64
        beq size
        cmp r8,#12
        bne done
    size:
        ldrb.w r9,[sp,#13]
        ldr r0,=0x030789b8
        movw r1,#638
        mla r0,r4,r1,r0
        ldr r0,[r0,#16]
        adds r1,r5,#1
        cmp.w r0,r1,lsl #9
        bne done
        movs r0,#4
        str r0,[sp,#516]
    next:
        bl 0x03067090
        mov r0,sp
        movw r1,#512
        mov r2,r4
        bl 0x0305c4a2
        cmp r0,#512
        bne done
        bl 0x03051984
        cbz r0,done
        bl 0x0306a9ec
        subs r5,#1
        bne next
    done:
        bx r10
        .ltorg
    """, OPEN, 0x03051982-OPEN))
    patch(0, PLAY, assemble("""
        push {r4,r5,r6,lr}
        add r4,sp,#16
        ldr r1,=0x0300c7d8
        ldrh r1,[r1]
        cmp r1,#1
        bhi stop
        ldr r0,=0x03007790
        add.w r0,r0,r1,lsl #14
        ldr r1,=0x0300c6f0
        ldrb r1,[r1]
        lsls r1,r1,#30
        asrs r1,r1,#31
        movs r2,#128
    col:
        ldr r3,[r4],#4
        eors r3,r1
        str r3,[r0],#128
        subs r2,#1
        bne col
        movs r0,#0
        mov r1,r0
        movs r2,#127
        movs r3,#31
        bl 0x03069cc2
        bl 0x0306a736
        movs r0,#0
        str r0,[r4]
        mov r0,r4
        bl 0x030675ec
        ldr r0,[r4]
        tst r0,r8
        bne stop
        mov r0,r6
        cmp r9,#0
        beq done
        ldr r1,=0x50030050
        ldr r1,[r1]
        ubfx r1,r1,#14,#2
        ldr r2,[r4,#4]
        str r1,[r4,#4]
        cmp r2,#4
        beq done
        cmp r1,r2
        it ne
        lsrne r0,r0,#2
    done:
        pop {r4,r5,r6,pc}
    stop:
        movs r0,#0
        b done
        .ltorg
    """, PLAY, 0x03051a22-PLAY))
