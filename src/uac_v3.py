"""ECHO NANO V3.0.0 charging picker. No V2 code or address tables are reused."""
import struct

from firmware import Image, stock_image

FILENAME = 'NANOV300.IMG'
SYSTEM, TITLE = 0x123, 0x75
MODES = (0x79, 0x7a, 0x7b)
ORIGINAL = (0x124, 0x136, 0x143, 0x146, 0x15c, 0x15d, 0x15e, 0x15f, 0x160)
WITH_UAC = ORIGINAL[:3] + (TITLE,) + ORIGINAL[3:]
NONE = 0xffff
HEADER = struct.Struct('<29H')
# Existing localized title strings in the player's language-table order.
TITLES = (
    'UAC充电模式',
    'UAC充電模式',
    'UAC charging mode',
    'UAC充電モード',
    'UAC 충전 모드',
    'Mode de charge UAC',
    'UAC Lademodus',
    'Modalità di ricarica UAC',
    'Modo de carga UAC',
    'Modo de carregamento UAC',
    'Режим зарядки UAC',
    'UAC laddningsläge',
    'โหมดการชาร์จ UAC',
    'Tryb ładowania UAC',
    'UAC opladningstilstand',
    'UAC oplaadmodus',
    'UAC charging mode',
    'UAC nabíjecí režim',
    'UAC şarj modu',
    'מצב טעינה UAC',
    'وضع الشحن UAC',
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def languages(image, slots=430):
    section = next(s for s in image.sections if s['name'] == 'lang')
    base = section['offset']
    count, *starts = struct.unpack_from('<H21I', image.d, base)
    ends = starts[1:] + [section['length']]
    require(count == 21 and starts[0] == 86 and
            all(end - start == slots * 258 for start, end in zip(starts, ends)),
            'Unexpected language table')
    return [base + start for start in starts]


def location(project):
    return 'System Settings' if project.get('uacInSettings', False) else 'USB DAC'


def compose(project):
    stock = stock_image()
    image = Image(stock.d)
    changes = []
    if not project.get('uacInSettings', False):
        return stock, image, changes

    def replace(offset, data, kind):
        if image.d[offset:offset + len(data)] != data:
            image.d[offset:offset + len(data)] = data
            changes.append(dict(kind=kind, offset=offset, length=len(data)))

    for base, title in zip(languages(image), TITLES, strict=True):
        def node(ident, **values):
            off = base + ident * 258
            fields = list(HEADER.unpack_from(image.d, off))
            require(fields[0] == ident, 'Unexpected UAC menu ID')
            for key, index in [('parent', 1), ('position', 2), ('prev', 4), ('next', 5)]:
                if key in values:
                    fields[index] = values[key]
            if 'children' in values:
                ids = values['children']
                fields[3] = ids[0]
                fields[7:] = [len(ids), *ids] + [NONE] * (21 - len(ids))
            replace(off, HEADER.pack(*fields), 'uac_menu')

        node(SYSTEM, children=WITH_UAC)
        for pos, ident in enumerate(WITH_UAC):
            node(ident, parent=SYSTEM, position=pos,
                 prev=WITH_UAC[pos - 1] if pos else NONE,
                 next=WITH_UAC[pos + 1] if pos + 1 < len(WITH_UAC) else NONE)
        # Reuse the generic UAC title slot. Keep the V3 mode names themselves.
        node(TITLE, children=MODES)
        text = title.encode('utf-16-le').ljust(200,b'\0')
        replace(base + TITLE * 258 + HEADER.size, text, 'uac_title')
        for pos, ident in enumerate(MODES):
            node(ident, parent=TITLE, position=pos, prev=ident - 1 if pos else NONE,
                 next=ident + 1 if pos < 2 else NONE)

    def code(module, address, before, after, kind):
        off, room = image.region(module, address)
        expected, data = bytes.fromhex(before), bytes.fromhex(after)
        require(len(data) == len(expected) <= room and image.d[off:off + len(data)] == expected,
                'Unexpected charging menu instructions')
        replace(off, data, kind)

    # The stock picker entry reads the saved row from config + 0x256.
    # At entry r0 = r5 - 0x125. Adding 0x22 restores r5 - 0x103 and flags.
    # Preserve the filter case and both original fallbacks. Both loads use
    # the existing selected-row stores at 0307b3f4, including the Back state.
    code(32, 0x0307b380, '40f20313 a5f20310 9d42 02bf 97f84402 a081 b180 7cd0 08dc',
         '2230 12dc 04d0 752d 06d1 97f85602 31e0 97f84402 2ee0 00bf', 'uac_saved_row')
    # Consume the DAC double click, then follow the normal power update path.
    # USB DATA, audio routing and the actual charging policy stay untouched.
    code(9, 0x0307d9c0, 'de49', '26e0', 'uac_dac_picker_off')
    return stock, image, changes
