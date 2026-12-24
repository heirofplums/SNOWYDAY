"""Wide list rows on the ECHO NANO V3.0.0. Keep carousel and player art intact."""
from configuration import assemble
from build_controls_v8 import branch

# Width of the left category panel. The right edge and the scrollbar stay put.
PANEL_WIDTH = 30
BITMAP, USB_BITMAP = 0x0305228C, 0x030699D2
ROW, USB_ROW = 0x03073618, 0x03073628
# The sole reference to this resident diagnostic string is the logging call
# in module 1 at 0307b61c. Keep the address pointing to an empty string.
DEBUG_LABEL = b'---1---gSysConfig.SafePoweroff=%d\n\0\0'


def _row_draw(address, target):
    # The player's 92x16 selected/normal backgrounds are themselves editable.
    # Paint their first 30 columns in the reclaimed strip, then blit the
    # original row over the overlap. No change to the bitmap directory or the
    # shared renderer. Keep both calls aligned and retain the original y.
    return assemble(f"""
        push {{r0,r1,r2,lr}}
        movs r1,#1
        bl {target:#x}
        pop.w {{r0,r1,r2,lr}}
        b.w {target:#x}
    """, address, 16)


def _edits():
    yield (0, ROW-4, DEBUG_LABEL, bytes(4) + _row_draw(ROW, BITMAP)
           + _row_draw(USB_ROW, USB_BITMAP))

    # Top-level library, library sublists, file browser, and both settings
    # menus clear the framebuffer before drawing the category panel.
    for module, sites in (
        (22, (0x0307B0B4,)),
        (23, (0x0307C8F0,)),
        (31, (0x0307CA14, 0x0307CB90)),
        (32, (0x0307AA9E,)),
    ):
        for pc in sites:
            yield module, pc, branch(pc, BITMAP, 'bl'), b'\x00\xbf' * 2

    # The USB pickers and File Browser's initial empty view use full-screen
    # backgrounds rather than a separate panel. Use the native blank screen
    # (71) already used when entering menus, including partial row clears.
    yield 31, 0x0307C9B2, b'\x06\x20', b'\x47\x20'
    for pc in (0x0307D4F0, 0x0307D630, 0x0307DF72):
        yield 9, pc, b'\x05\x20', b'\x47\x20'

    # Cover initial and cursor-only redraws. Restrict the new drawing paths
    # to the calls that actually paint a selection bar or clear its old row.
    for module, sites in (
        (9, (0x0307D4FC, 0x0307D622, 0x0307DF84)),
        (22, (0x0307B0F6, 0x0307B1D8)),
        (23, (0x0307C942, 0x0307C956, 0x0307CA96, 0x0307CAAA)),
        (31, (0x0307CA98, 0x0307CC7E)),
        (32, (0x0307AAAA, 0x0307ABE4, 0x0307ABF0)),
    ):
        original, wide = (USB_BITMAP, USB_ROW) if module == 9 else (BITMAP, ROW)
        for pc in sites:
            yield module, pc, branch(pc, original, 'bl'), branch(pc, wide, 'bl')

    # The scrolling text renderer stores left and right coordinates, not
    # x and width. Keep the original right edge for clipping and marquee
    # thresholds, including settings with a check mark on the right.
    for module, sites, old, new in (
        (22, (0x0307B094,), '4ff02308', '4ff00508'),  # Library x=35 -> 5
        (32, (0x0307AAB6,), '2320', '0520'),
        (32, (0x0307ABFA,), '2325', '0525'),
        (23, (0x0307C910,), '2c20', '0e20'),          # Titles x=44 -> 14
        (23, (0x0307CA52,), '4ff02c08', '4ff00e08'),
        (31, (0x0307CC0C,), '2c20', '0e20'),
        (31, (0x0307CA58,), '4ff02d0b', '4ff00e0b'),  # Align with full repaint
        (31, (0x0307CBD8,), '3220', '2320'),          # Recenter empty folder
        # Retain the small per-item folder / track / playlist indicators.
        (23, (0x0307C990, 0x0307C99A, 0x0307C9F2, 0x0307C9FA,
              0x0307CAE4, 0x0307CAEE, 0x0307CB46, 0x0307CB4E), '2021', '0221'),
        (31, (0x0307CAB8, 0x0307CB12, 0x0307CB2C, 0x0307CC9E,
              0x0307CCFA, 0x0307CD12), '4ff02001', '4ff00201'),
        # The USB renderer takes width and x instead. 88+35 = 118+5.
        (9, (0x0307D51C, 0x0307D53A, 0x0307D652, 0x0307D670,
             0x0307DFB6), '58222320', '76220520'),
    ):
        for pc in sites:
            yield module, pc, bytes.fromhex(old), bytes.fromhex(new)


def _checked(image, installed):
    edits = []
    for module, pc, before, after in _edits():
        offset, room = image.region(module, pc)
        expected = after if installed else before
        if (len(before) != len(after) or len(after) > room or
                image.d[offset:offset+len(expected)] != expected):
            raise ValueError(f'Unexpected wide menu layout in module {module} at {pc:#x}')
        edits.append((offset, after))
    return edits


def install(image, changes):
    for offset, data in _checked(image, False):
        image.d[offset:offset+len(data)] = data
        changes.append(dict(kind='wide_menu_layout', offset=offset, length=len(data)))


def verify(image):
    _checked(image, True)
    return 'PASS: wide menu labels, selection bars and category panels'
