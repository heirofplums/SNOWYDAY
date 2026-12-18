"""V3 refresh overlay and library views. See scan/LICENSE for upstream credits."""
from pathlib import Path
import hashlib
import struct

from build_controls_v8 import branch
from configuration import assemble
from library_text import LABELS
from scan.symbols import DIGEST, SYMBOLS

DISPLAY = 0x0300e720
# Feature indices are persistent. The two new flags come after the original eight.
ROWS = ((0x59,0,0), (0x5a,1,1), (0x61,2,None), (0x88,9,2), (0x89,3,8),
        (0x5c,4,3), (0x5d,5,4), (0x5f,10,5), (0x5e,14,6), (0x8a,7,9), (0x62,6,7))


def labels(patch, image, ids):
    for sid in ids:
        for lang, text in enumerate(LABELS[sid]):
            off = image.lang_text(lang, sid)
            patch('library_label', off, text.encode('utf-16-le').ljust(200, b'\0'))


def writer(image, changes):
    def write(kind, off, data):
        image.d[off:off+len(data)] = data
        changes.append(dict(kind=kind, offset=off, length=len(data)))
    def patch(kind, mod, addr, data):
        off, room = image.region(mod, addr)
        if len(data)>room:
            raise ValueError(f'{kind} exceeds V3 module {mod}')
        write(kind, off, data)
    return write, patch


# The V3 updater saves 300 for NANOV300.IMG in the old settings block.
# Startup validates the block but deliberately does not restore this field.
# Store the requested drive in the startup overlay's own RAM until mount.
# No persistent bytes are added and the standard updater is left alone.
RESTORE_COUNTS = 0x0307b0b6
CHECK_REFRESH = 0x0307b0e8
REFRESH_POLICY = 0x0307b6d8
PENDING_DRIVE = 0x0307b104


def install_auto_refresh(image, changes, source):
    _, patch = writer(image, changes)
    original = bytes.fromhex(
        'a28e4ff6ff7cba86624508bfbe86628e7a86624508bf7e86228e3a86624508bf3e86'
        'e28efa86624508bffe86e28dfa85624508bffe850022238f3b87634508bf3e87521c'
        '082af7d3628f7a87624508bf7e87')
    for module,addr,expected in (
        (1,RESTORE_COUNTS,original), (1,REFRESH_POLICY,bytes.fromhex('95f84002022818bfa5f84240')),
        (1,0x0307b776,bytes.fromhex('a5f8d242')), (21,0x0307ac46,bytes.fromhex('baf842000128')),
        (5,0x0307a932,bytes.fromhex('b4f842000d782843'))):
        off,room=image.region(module,addr)
        if room<len(expected) or image.d[off:off+len(expected)]!=expected:
            raise ValueError('Unexpected V3 refresh or settings layout')
    # Replace the unrolled restore with the equivalent loop. All seven
    # counters still treat 0xffff as zero. Keep the rest of SysConfig intact.
    restore=f"""
        movw ip,#0xffff
        movs r3,#0x2e
    copy_count:
        ldrh r2,[r4,r3]
        cmp r2,ip
        it eq
        moveq r2,r6
        strh r2,[r7,r3]
        adds r3,#2
        cmp r3,#0x3c
        blo copy_count
        ldrh.w r2,[r4,#0x2d2]
        cmp.w r2,#300
        bne restored
        ldr r3,={PENDING_DRIVE:#x}
        movs r2,#{4 if source=='tf' else 2}
        str r2,[r3]
    restored:
        b.w 0x0307b108
        .ltorg
    """
    # V3 forces internal storage to install. Restore the chosen volume before
    # the regular card detection / flash fallback. +0x42 requests the full
    # walk and index rebuild. Leave the separate FAT reorder flag alone.
    policy=f"""
        ldr r0,[pc,#{PENDING_DRIVE-CHECK_REFRESH-4}]
        cbz r0,ordinary
        strb.w r0,[r5,#0x2a]
        movs r0,#1
        strh.w r0,[r5,#0x42]
        movs r0,#2
        bx lr
    ordinary:
        ldrb.w r0,[r5,#0x240]
        bx lr
    """
    patch('auto_refresh_signal',1,RESTORE_COUNTS,
          assemble(restore,RESTORE_COUNTS,CHECK_REFRESH-RESTORE_COUNTS))
    patch('auto_refresh_policy',1,CHECK_REFRESH,
          assemble(policy,CHECK_REFRESH,PENDING_DRIVE-CHECK_REFRESH)+bytes(4))
    patch('auto_refresh_call',1,REFRESH_POLICY,branch(REFRESH_POLICY,CHECK_REFRESH,'bl'))
    install_usb_refresh(image, changes, source)


# Only overlay 12 implements USB mass storage. The controller initializes
# 0x0300e730 for every USB session and invokes this class's close callback
# only after stopping its endpoints. DAC (overlay 11) has a separate callback.
USB_CONFIGURE = 0x0307cd94
USB_CLOSE = 0x0307c594
USB_DRIVE = 0x0307ce54
USB_MOUNT = 0x0307ce74


def install_usb_refresh(image, changes, source):
    _, patch = writer(image, changes)
    for addr, expected in (
        (0x0307c548, bytes.fromhex('2549012008717047')),
        (USB_CLOSE, bytes.fromhex('10b500f000fe11481249007928b10120a1f84200002081f86c00'
                                  '02208873def734fcbde810404ff4cb70eff7efb9')),
        (0x0307c5e0, struct.pack('<III', 0x0300e730, 0x0300c170, 0x0300c190)),
        (USB_CONFIGURE, bytes.fromhex('69882fa0f5f7d4f8a87810f0010060751bd0')),
        (0x0307cdf6, bytes.fromhex('617d1ea0f5f7a3f8')),
        (0x0307ce10, bytes.fromhex('69881ea0f5f796f8')),
        (USB_DRIVE, b'\nUSB:Set Config = %d'.ljust(24, b'\0')),
        (USB_MOUNT, b'\nUSB:get Config = %d'.ljust(24, b'\0') + b'\nUSB:set Interface = %d\0'),
    ):
        off, room = image.region(12, addr)
        if room < len(expected) or image.d[off:off+len(expected)] != expected:
            raise ValueError(f'Unexpected V3 USB storage layout at {addr:#x}')

    # Latch a successful SET_CONFIGURATION using the native completed-write
    # flag. Repeated enumeration and writes coalesce. Do not request a scan
    # yet, since the host may still have the filesystem open.
    configure = """
        ldrb r0,[r5,#2]
        ands r0,r0,#1
        strb r0,[r4,#0x15]
        beq.n 0x0307cdde
        bl 0x0307c548
        nop
        nop
    """
    # Retain the native pending-write flush and callback unregister at entry.
    # Unconfigured USB and firmware upgrades keep the stock Flash remount.
    close = f"""
        ldr r0,[pc,#0x44]
        ldr r4,[pc,#0x48]
        ldrb r1,[r0,#4]
        cbz r1,stock
        movs r1,#0
        strb r1,[r0,#4]
        movw r0,#0x19b
        b.w {USB_DRIVE:#x}
    stock:
        movs r0,#2
        strb r0,[r4,#0xe]
        bl 0x0305ae1e
    """
    # V3 card detect is GPIO (0,11), active low. Use the selected drive
    # instead of relying on the last browser selection or the startup overlay.
    drive = """
        bl 0x0306ba00
        cmp r0,#0
        bne.w 0x0307c5ae
    """
    if source == 'tf':
        drive += """
            movs r1,#11
            bl 0x030594ea
            cmp r0,#0
            bne.n 0x0307ce7c
            movs r0,#4
            b.n 0x0307ce74
        """
    else:
        drive += 'b.n 0x0307ce7c'
    # The main menu dispatches window 13 for +0x42. The refresh overlay
    # consumes it once and copies +0xe into +0xf before walking the drive.
    mount = """
        strb r0,[r4,#0xe]
        bl 0x0305ae1e
        cbz r0,mounted
    flash:
        movs r0,#2
        strb r0,[r4,#0xe]
        bl 0x0305ae1e
        cmp r0,#0
        bne.w 0x0307c5b6
    mounted:
        strb.w r0,[r4,#0x6c]
        movs r0,#1
        strh.w r0,[r4,#0x42]
        b.w 0x0307c5b6
    """
    # Reuse only the three USB diagnostic strings. Keep the two endpoint
    # descriptor pointers between them and the actual control transfers.
    for addr in (0x0307cdf6, 0x0307ce10):
        patch('auto_refresh_usb_log', 12, addr, b'\x00\xbf' * 4)
    for name, addr, code, room in (
        ('configure', USB_CONFIGURE, configure, 18),
        ('close', USB_CLOSE+6, close, 28),
        ('drive', USB_DRIVE, drive, 24),
        ('mount', USB_MOUNT, mount, 48),
    ):
        patch('auto_refresh_usb_' + name, 12, addr, assemble(code, addr, room))


def verify_usb_refresh(image, native, project):
    """Exercise the generated USB control transfer, close and scanner dispatch."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC

    config, session = 0x0300c190, 0x0300e730
    drive = 4 if project['refreshSource'] == 'tf' else 2
    for case in ('read', 'write', 'absent', 'mount_error', 'no_disk', 'upgrade', 'unconfigured'):
        def check(ok, reason):
            if not ok:
                raise ValueError(f'USB refresh ({case}): {reason}')

        m = native.Machine(10, 0, image)
        m.load(12)
        cpu = m.cpu
        calls = []
        def requested():
            return int.from_bytes(cpu.mem_read(config+0x42, 2), 'little')

        def service(cpu, addr, size, user):
            check(not requested(), 'scan requested before the drive was available')
            arg = cpu.reg_read(UC_ARM_REG_R0)
            if addr == 0x030594ea:
                check((arg, cpu.reg_read(UC_ARM_REG_R1)) == (0, 11), 'wrong card detector')
                return m.ret(int(case == 'absent'))
            if addr == 0x0305ae1e:
                check(cpu.mem_read(config+0xe, 1)[0] == arg, 'drive and mount disagree')
                calls.append(arg)
                if case == 'no_disk' or (case == 'mount_error' and arg == 4):
                    return m.ret(0xffffffff)
            if addr == 0x0306c0be:
                calls.append('flush')
            if addr == 0x0306c2da:
                calls.append('unregister')
            m.ret()

        for addr in (0x0307a9dc, 0x0307ad90, 0x0306c0be, 0x0306c2da,
                     0x030594ea, 0x0305ae1e, 0x030705a2, 0x0307065c, 0x0307a768):
            cpu.hook_add(UC_HOOK_CODE, service, begin=addr, end=addr)
        m.write32(session, 1)
        packet, device, state = 0x03031000, 0x03031010, 0x03031100
        m.write32(device+0x2c, state)
        m.write32(state+0x7c, state+0x80)
        cpu.mem_write(config+0xe, bytes([6-drive, 6-drive]))
        for enabled in ((0,) if case == 'unconfigured' else (1, 1, 0)):
            cpu.mem_write(packet, struct.pack('<BBHHH', 0, 9, enabled, 0, 0))
            cpu.reg_write(UC_ARM_REG_R1, device)
            check(m.call(0x0307cd52, packet) == 0 and cpu.mem_read(state+0x15, 1)[0] == enabled,
                  'USB SET_CONFIGURATION failed')
        if case == 'write':
            m.call(0x0307c548)  # Completed SCSI write, plus one buffered write to flush.
            cpu.mem_write(0x0303145c, b'\x2a')
        if case == 'upgrade':
            m.call(0x0306b9a0, 0x19b)
        check(not requested() and not calls, 'storage touched while USB was active')
        m.call(m.read32(0x0300e6bc+12))  # Controller's mass-storage close callback.
        ordinary = case in ('unconfigured', 'upgrade')
        mounts = [2] if ordinary or case == 'absent' else [drive]
        if drive == 4 and case in ('mount_error', 'no_disk'):
            mounts.append(2)
        expected = (['flush'] if case == 'write' else []) + ['unregister'] + mounts
        check(calls == expected and m.events[-1:] == [0x196], 'incorrect release / remount order')
        check(not m.read32(session+4), 'stale session flag')
        check(m.call(0x0306ba00, 0x19b) == (case == 'upgrade'), 'firmware update state changed')
        scan = not ordinary and case != 'no_disk'
        check(requested() == int(scan), 'incorrect full-scan request')
        if scan:
            m.load(5)
            cpu.emu_start(0x0307a92b, 0x0307a7f4, count=128)
            check(cpu.reg_read(UC_ARM_REG_PC) == 0x0307a7f4 and not requested()
                  and cpu.mem_read(config+0xf, 1)[0] == mounts[-1], 'wrong library scan target')
            cpu.emu_start(0x0307a92b, 0x0307a960, count=64)
            check(cpu.reg_read(UC_ARM_REG_PC) == 0x0307a960, 'duplicate scan')
    return 'PASS: USB storage refresh after disconnect, volume selection, fallback and update priority'


def install_scan(image, changes):
    _, patch = writer(image, changes)
    code = Path(__file__).with_name('scan').joinpath('refresh.bin').read_bytes()
    if hashlib.sha256(code).hexdigest() != DIGEST:
        raise ValueError('Incorrect V3 library scanner build')
    # Module 40 already replaces the music service and its scratch RAM during
    # refresh. The audio service reloads its own overlays on the next start.
    stage = SYMBOLS['cfw_stub']
    off = image.region(40, stage)[0]
    if any(image.d[off:off+len(code)]):
        raise ValueError('Library scanner staging area in use')
    patch('library_scanner', 40, stage, code)
    driver = f"""
        movs r1,#7
        movs r0,#40
        bl 0x0306c01c
        bl {stage:#x}
        mov r0,r4
        ldr r1,[r8]
        bl {SYMBOLS['cfw_scan']:#x}
        ldr r5,[r7]
        b.w 0x0307a83a
    """
    patch('library_driver',5,0x0307a80e,assemble(driver,0x0307a80e,44))
    for mod,addr,name in (
        (39,0x0307d53e,'hook_dir'), (39,0x0307d8a6,'hook_file'), (39,0x0307dae6,'hook_file'),
        (39,0x0307d9c6,'tags'), (40,0x0307c514,'keyread'), (40,0x0307c52e,'keyread'),
        (40,0x0307c270,'cmp')):
        patch('library_'+name,mod,addr,branch(addr,SYMBOLS['cfw_'+name],'b.w' if name=='cmp' else 'bl'))


def install_views(image, project, changes):
    write, patch = writer(image, changes)
    labels(write, image, (0x88,0x89,0x8a))
    config = project['configuration']
    order = [i for i in config['order'] if config['menus'][i]['enabled']]
    playback = order.index(2) if 2 in order else 255
    masks = []
    for index in (1,2):
        selected = config['menus'][index]['features']
        mask = sum(1 << i for i,(_,_,key) in enumerate(ROWS)
                   if (not project['features']['hideFavorites'] if key is None else selected[key]))
        if not mask:
            raise ValueError('Keep at least one item in each library list.')
        masks.append(mask)
    # The original dispatcher reads table[type] to get a browser title.
    # Keep it intact, and build a separate compact display table on entry.
    patch('library_album_label',22,0x0300e6b8,struct.pack('<H',0x89))
    for ptr in (0x0307b248,0x0307b7f4):
        patch('library_display',22,ptr,struct.pack('<I',DISPLAY))
    flag_address = 0x03004100
    if not project['features']['controls'] and masks[0]!=masks[1]:
        # Keep independent views with stock controls too. Do not change startup selection.
        hook = """
            ldrh r1,[r1]
            ldr r2,=0x03004100
            strh r1,[r2]
            cmp r1,#14
            bx lr
            .ltorg
        """
        patch('library_context',21,0x0307a944,assemble(hook,0x0307a944,24))
        patch('library_context_call',21,0x0307ae76,branch(0x0307ae76,0x0307a944,'bl'))
    init = f"""
        push {{r4,r5,r6,r7,lr}}
        mov r7,r0
        ldr r4,={DISPLAY:#x}
        movs r5,#0
        ldr r0,={flag_address:#x}
        ldrb r0,[r0]
        movw r6,#{masks[0]}
        cmp r0,#{playback}
        it eq
        movweq r6,#{masks[1]}
        adr r3,rows
    next:
        ldrb r1,[r3],#1
        ldrb r2,[r3],#1
        lsrs r6,r6,#1
        bcc skip
        movs r0,#0
        strh r0,[r4]
        strh r1,[r4,#2]
        strh r2,[r4,#4]
        adds r4,#6
        adds r5,#1
    skip:
        cmp r6,#0
        bne next
        ldr r4,=0x0300e898
        strb r5,[r4]
        ldrh r0,[r7]
        bl 0x0307a826
        ldr r1,=0x0300c4ae
        strh r0,[r1]
        strb r0,[r4,#5]
        bic r1,r0,#1
        strb r1,[r4,#1]
        subs r0,r0,r1
        strb r0,[r4,#2]
        movs r0,#0
        strb r0,[r4,#3]
        subs r5,r5,r1
        cmp r5,#2
        it hi
        movhi r5,#2
        strb r5,[r4,#4]
        pop {{r4,r5,r6,r7,pc}}
        .balign 4
    rows: .byte {','.join(str(n) for label,kind,_ in ROWS for n in (label,kind))}
        .ltorg
    """
    lookup = f"""
        ldr r1,={DISPLAY:#x}
        ldr r3,=0x0300e898
        ldrb r3,[r3]
        movs r2,#0
    next:
        ldrh ip,[r1,#4]
        cmp r0,ip
        beq found
        adds r1,#6
        adds r2,#1
        cmp r2,r3
        blo next
        movs r2,#0
    found:
        mov r0,r2
        bx lr
        .ltorg
    """
    patch('configured_library_lookup',22,0x0307a826,assemble(lookup,0x0307a826,0x26))
    patch('configured_library_init',22,0x0307a84c,assemble(init,0x0307a84c,0x90))
    # Reuse the stock artist / album browser for these two new list types.
    dispatch = """
        cmp r4,#7
        beq recent
        cmp r4,#9
        bne.w 0x0307ac84
        movs r0,#3
        movs r1,#0x88
        b open
    recent:
        movs r0,#4
        movs r1,#0x8a
    open:
        strh r0,[r8]
        ldrh r0,[r9,#0x2e]
        cmp r0,#0
        beq.w 0x0307aa64
        strh r5,[sp]
        strh r1,[sp,#2]
        b.w 0x0307aa54
    """
    patch('library_dispatch',22,0x0300e7b0,assemble(dispatch,0x0300e7b0,52))
    for addr,op in ((0x0307a9ae,'beq.w'),(0x0307a9b8,'b.w')):
        patch('library_route',22,addr,branch(addr,0x0300e7b0,op))
    setup = """
        push {r4,lr}
        bl 0x0307c624
        ldrh r2,[r4,#2]
        ldr r1,=0x0300e824
        ldr r0,[r1]
        cmp r2,#0x8a
        beq recent
        cmp r2,#0x88
        bne done
        movw r2,#0x100
        strh r2,[r1,#4]
        ldr r2,=0x52800
        adds r0,r0,r2
        str r0,[r1,#12]
        adds r0,#32
        str r0,[r1,#16]
        adds r0,#128
        str r0,[r1,#20]
        pop {r4,pc}
    recent:
        ldr r2,=0x52380
        adds r0,r0,r2
        str r0,[r1,#16]
    done:
        pop {r4,pc}
        .ltorg
    """
    count = """
        push {r4,lr}
        bl 0x0307a768
        ldr r4,=0x0300e7f4
        ldrh r1,[r4]
        cmp r1,#0x88
        bne done
        ldrh r1,[r4,#0x26e]
        cbnz r1,done
        ldr r0,[r4,#0x40]
        movs r1,#0
        movs r2,#4
        bl 0x0307c5b8
        ldr r1,=0x0300c1be
        ldrh r1,[r1]
        cmp r0,r1
        it hi
        movhi r0,#0
    done:
        pop {r4,pc}
        .ltorg
    """
    for addr,call,code,room in ((0x0307b130,0x0307b2da,setup,72),(0x0307b178,0x0307b2b0,count,56)):
        patch('library_browser',23,addr,assemble(code,addr,room))
        patch('library_browser_call',23,call,branch(call,addr,'bl'))

    # The browser uses base type 3/4 internally. On Back, restore the actual
    # list entry rather than selecting Album Artists / Albums by accident.
    restore = """
        ldr r2,=0x0300e7f4
        ldrh r2,[r2]
        cmp r2,#0x88
        itt eq
        moveq r3,#9
        strheq r3,[r1]
        cmp r2,#0x8a
        itt eq
        moveq r3,#7
        strheq r3,[r1]
        b.w 0x0306bbca
        .ltorg
    """
    patch('library_back',23,0x0307b28c,assemble(restore,0x0307b28c,32))
    for call in (0x0307d346,0x0307d4c0):
        patch('library_back_call',23,call,branch(call,0x0307b28c,'bl'))
