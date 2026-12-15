"""Native menu patches for the verified V3 image; no new RAM or code sections."""
import struct
import re

ICON_ADDRESSES = (0x03072f63, 0x03072f13, 0x03072ec3, 0x03072eeb, 0x03072f3b)
SETTINGS = {3: (0xf0, (0xf1, 0xfa, 0x103, 0x109, 0x10a, 0x10b)),
            4: (0x123, (0x124, 0x136, 0x75, 0x146, 0x15c, 0x15d, 0x15e, 0x15f, 0x160))}


def assemble(source, address, room):
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    from build_controls_v8 import branch
    relocations = []
    def relocate(match):
        marker = bytes((len(relocations),0xde)) if match[1].endswith('.n') else bytes((0xe0, len(relocations), 0xad, 0xde))
        relocations.append((marker, match[1], int(match[2],16)))
        return '.byte '+','.join(str(x) for x in marker)
    source = re.sub(r'^\s*(bl|b\.[wn]|b[a-z]{2}\.[wn])\s+(0x[0-9a-f]+)\s*$', relocate, source, flags=re.M)
    encoded,_ = Ks(KS_ARCH_ARM,KS_MODE_THUMB).asm(source,addr=address)
    if encoded is None:
        raise ValueError('Configuration assembler returned no instructions')
    result = bytearray(encoded)
    for marker,mnemonic,target in relocations:
        offset = result.index(marker)
        result[offset:offset+len(marker)] = branch(address+offset,target,mnemonic)
    if len(result)>room:
        raise ValueError(f'Configuration at {address:x} needs {len(result)} bytes; only {room} available')
    return bytes(result).ljust(room,b'\0')


def apply_library(stock, image, project, changes):
    config=project.get('configuration')
    if not config or (not project['features']['hideFavorites'] and all(all(config['menus'][i]['features']) for i in (1,2))):
        return
    flags=[config['menus'][i]['features'] for i in (1,2)]
    if project['features']['hideFavorites'] and any(not any(f) for f in flags):
        raise ValueError('Keep at least one item in each library list so returning from playback remains usable.')
    if flags[0]!=flags[1] and not project['features']['controls']:
        raise ValueError('Independent playback/library lists require the custom control layout.')
    masks=[]
    for selected in flags:
        bits=selected[:2]+[not project['features']['hideFavorites']]+selected[2:]
        masks.append(sum(int(on)<<i for i,on in enumerate(bits)))
    order=[i for i in config.get('order',range(5)) if config['menus'][i]['enabled']]
    playback=order.index(2) if 2 in order else 255
    def patch(kind,mod,addr,blob):
        off=image.patch(mod,addr,blob)
        changes.append(dict(kind=kind,offset=off,length=len(blob)))
    # Reconstruct the original nine rows on every initialization, then compact.
    # Their label/type pairs fit in 18 bytes; no scratch RAM or module growth.
    init=f'''
        push {{r4,r5,r6,r7,lr}}
        mov r7,r0
        ldr r4,=0x0300e6a4
        movs r5,#0
        ldr r0,=0x03004100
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
    rows: .byte 89,0,90,1,97,2,91,3,92,4,93,5,95,10,94,14,98,6
        .ltorg
    '''
    lookup='''
        ldr r1,=0x0300e6a4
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
    '''
    patch('configured_library_lookup',22,0x0307a826,assemble(lookup,0x0307a826,0x26))
    patch('configured_library_init',22,0x0307a84c,assemble(init,0x0307a84c,0x90))
    if project['features']['controls']:
        from build_controls_v8 import branch
        from control_configuration import SLOTS
        patch('configured_library_context',21,0x0307ae76,branch(0x0307ae76,SLOTS['memory'][0]+8,'bl'))


def apply_browser(stock, image, project, changes):
    config=project.get('configuration')
    if not config or all(config['menus'][0]['features']):
        return
    enabled=config['menus'][0]['features']
    if not any(enabled):
        raise ValueError('Keep at least one storage root available for file and folder navigation.')
    drive=2 if enabled[0] else 4
    label=0x50 if enabled[0] else 0x52
    # Root nodes share the same native directory machinery. Their display label
    # and dispatch drive table must change together when TF is the first row.
    source=f'''
        push {{r4,lr}}
        ldr r4,=0x03004e8c
        movs r0,#0
        strh r0,[r4,#0x1ee]
        strh r0,[r4,#0x1f0]
        movs r1,#1
        strh r1,[r4,#8]
        ldr r4,[r4]
        strb r0,[r4,#0x4e]
        add r1,r4,#0x70
        movs r2,#0x80
        movs r0,#{label}
        bl 0x030690f0
        pop {{r4,pc}}
        .ltorg
    '''
    for kind,addr,data in (
        ('configured_browser_root',0x0307ba66,assemble(source,0x0307ba66,0x68)),
        ('configured_browser_drive',0x0300e706,struct.pack('<HH',drive,drive))):
        off=image.patch(31,addr,data)
        changes.append(dict(kind=kind,offset=off,length=len(data)))


def apply_menus(stock, image, project, changes):
    config = project.get('configuration')
    if not config:
        return

    def resource(kind, offset, data):
        before = bytes(image.d[offset:offset+len(data)])
        if before == data:
            return
        image.d[offset:offset+len(data)] = data
        changes.append(dict(kind=kind, offset=offset, length=len(data),
                            before=before.hex(), after=data.hex()))

    def patch(kind, module, address, data):
        resource(kind, image.region(module, address)[0], data)

    for menu, (parent_id, ids) in SETTINGS.items():
        selected = [sid for sid, on in zip(ids, config['menus'][menu]['features']) if on]
        if menu == 3 and len(selected) == len(ids):
            continue
        if not selected and config['menus'][menu]['enabled']:
            raise ValueError('Keep at least one item in an enabled settings menu, or remove that menu.')
        for lang in range(21):
            parent = image.lang_text(lang, parent_id)-58
            count = struct.unpack_from('<H', image.d, parent+14)[0]
            # Original control layout retains its separate Knob Control entry.
            children = list(selected)
            if menu == 4 and not project['features']['controls']:
                children.insert(sum(sid in children for sid in (0x124,0x136)), 0x143)
            resource('configured_settings_first_child', parent+6,
                     struct.pack('<H', children[0] if children else 0xffff))
            resource('configured_settings_count', parent+14, struct.pack('<H', len(children)))
            resource('configured_settings_children', parent+16,
                     struct.pack(f'<{count}H', *(children+[0xffff]*(count-len(children)))))
            for index, sid in enumerate(children):
                header = image.lang_text(lang, sid)-58
                resource('configured_settings_index', header+4, struct.pack('<H', index))
                resource('configured_settings_links', header+8, struct.pack('<HH',
                         children[index-1] if index else 0xffff,
                         children[index+1] if index+1<len(children) else 0xffff))

    order = [i for i in config.get('order', range(5)) if config['menus'][i]['enabled']]
    if not order:
        raise ValueError('Keep at least one main menu enabled.')
    if order == list(range(5)):
        return
    count = len(order)
    off = stock.region(21, 0x0300e6c0)[0]
    rows = [bytes(stock.d[off+i*8:off+(i+1)*8]) for i in range(5)]
    entries = []
    for index, identity in enumerate(order):
        row = bytearray(rows[identity])
        row[1] = index
        entries.append(bytes(row))
    patch('configured_main_rows', 21, 0x0300e6c0, b''.join(entries).ljust(40, b'\0'))
    off = stock.region(21, 0x0307ae84)[0]
    dispatch = bytes(stock.d[off:off+5])
    patch('configured_main_dispatch', 21, 0x0307ae84, bytes(dispatch[i] for i in order))
    # Stable artwork identities remain at their original addresses. Only the
    # carousel pointer order changes; editing an icon never edits its neighbour.
    pointers = [ICON_ADDRESSES[i] for i in order]
    pointers += [pointers[-1]]*(5-count)
    patch('configured_main_icons', 0, 0x03004164, struct.pack('<5I', *pointers))
    patch('configured_main_previous_wrap', 21, 0x0307b100, bytes((count-1, 0x22)))
    patch('configured_main_next_wrap', 21, 0x0307b2c0, bytes((count-1, 0x28)))
    for addr, reg, maximum in ((0x0307b680, 2, count-1), (0x0307b6c2, 2, max(0,count-2)),
                                (0x0307b786, 0, count-1), (0x0307b7a0, 0, max(0,count-2))):
        patch('configured_main_draw_bound', 21, addr, struct.pack('<H', 0x2800+(reg<<8)+maximum))
    initial = order.index(2) if 2 in order else 0
    if project['features']['controls']:
        patch('configured_main_initial_memory', 0, 0x03004100, struct.pack('<I', initial))
    if not project['features']['memory']:
        patch('configured_main_initial_tab', 21, 0x0307a76c, bytes((initial, 0x20, 0x08, 0x80)))
    # Automatic playback entry must use its new carousel index. If removed,
    # skip the auto-entry path instead of dispatching some unrelated menu.
    if 2 in order:
        patch('configured_main_auto_playback', 21, 0x0307b032, bytes((initial, 0x21)))
    else:
        from build_controls_v8 import branch
        patch('configured_main_no_auto_playback', 21, 0x0307b028,
              branch(0x0307b028, 0x0307b046, 'b.n'))
