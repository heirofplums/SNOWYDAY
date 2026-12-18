"""Native menu patches for the verified V3 image; no new RAM or code sections."""
import struct
import re

ICON_ADDRESSES = (0x03072f63, 0x03072f13, 0x03072ec3, 0x03072eeb, 0x03072f3b, 0x0307a86c)
SETTINGS = {3: (0xf0, (0xf1, 0xfa, 0x103, 0x109, 0x10a, 0x10b, 0x10e)),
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
        if menu == 3 and tuple(selected) == ids[:-1]:
            continue
        include_saver = menu == 4 and project.get('screensaver')
        if not selected and not include_saver and config['menus'][menu]['enabled']:
            raise ValueError('Keep at least one item in an enabled settings menu, or remove that menu.')
        children = list(selected)
        # Original control layout retains its separate Knob Control entry.
        if menu == 4 and not project['features']['controls']:
            children.insert(sum(sid in children for sid in (0x124,0x136)), 0x143)
        if include_saver:
            import saver_settings
            saver_settings.install(image, changes, project)
            children.insert(int(0x124 in children), saver_settings.TITLE)
        for lang in range(21):
            parent = image.lang_text(lang, parent_id)-58
            count = max(len(ids), len(children), struct.unpack_from('<H', image.d, parent+14)[0])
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
    # Home is a menu identity. Resolve its visible slot even in the stock order.
    initial = order.index(config['home']) if 'home' in config else (order.index(2) if 2 in order else 0)
    if project['features']['controls']:
        patch('configured_main_initial_memory', 0, 0x03004100, struct.pack('<I', initial))
    if not project['features']['memory']:
        patch('configured_main_initial_tab', 21, 0x0307a76c, bytes((initial, 0x20, 0x08, 0x80)))
    if order == list(range(5)):
        return
    count = len(order)
    off = stock.region(21, 0x0300e6c0)[0]
    rows = [bytes(stock.d[off+i*8:off+(i+1)*8]) for i in range(6)]
    entries = []
    for index, identity in enumerate(order):
        row = bytearray(rows[identity])
        if identity==5:
            row[4:]=struct.pack('<HH',0,0x85)
        row[1] = index
        entries.append(bytes(row))
    patch('configured_main_rows', 21, 0x0300e6c0, b''.join(entries).ljust(40, b'\0'))
    off = stock.region(21, 0x0307ae84)[0]
    dispatch = bytes(stock.d[off:off+5])+bytes([0x0b])
    patch('configured_main_dispatch', 21, 0x0307ae84, bytes(dispatch[i] for i in order))
    # Stable artwork identities remain at their original addresses. Only the
    # carousel pointer order changes; editing an icon never edits its neighbour.
    pointers = [ICON_ADDRESSES[i] for i in order]
    if 5 in order:
        patch('configured_main_icons',21,0x0307a854,struct.pack('<6I',*(pointers+[pointers[-1]]*(6-count))))
        patch('configured_icon_pointer',21,0x0307b828,struct.pack('<I',0x0307a854))
    else:
        pointers += [pointers[-1]]*(5-count)
        patch('configured_main_icons', 0, 0x03004164, struct.pack('<5I', *pointers))
    patch('configured_main_previous_wrap', 21, 0x0307b100, bytes((count-1, 0x22)))
    patch('configured_main_next_wrap', 21, 0x0307b2c0, bytes((count-1, 0x28)))
    for addr, reg, maximum in ((0x0307b680, 2, count-1), (0x0307b6c2, 2, max(0,count-2)),
                                (0x0307b786, 0, count-1), (0x0307b7a0, 0, max(0,count-2))):
        patch('configured_main_draw_bound', 21, addr, struct.pack('<H', 0x2800+(reg<<8)+maximum))
    # Automatic playback entry must use its new carousel index. If removed,
    # skip the auto-entry path instead of dispatching some unrelated menu.
    if 2 in order:
        patch('configured_main_auto_playback', 21, 0x0307b032, bytes((order.index(2), 0x21)))
    else:
        from build_controls_v8 import branch
        patch('configured_main_no_auto_playback', 21, 0x0307b028,
              branch(0x0307b028, 0x0307b046, 'b.n'))
