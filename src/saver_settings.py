"""Native V3 Screen Saver submenu and independent, persistent brightness."""
from build_controls_v8 import branch
from configuration import assemble
from player_text import LANGUAGES, SWITCHES
from uac_v3 import HEADER, NONE, SYSTEM, languages, require


TITLE, MODE, BRIGHTNESS = 0x113, 0x114, 0x117
SWITCH = (0x115, 0x116)
LEVELS = tuple(range(0x118, 0x11d))
CONFIG = 0x0300c190
PREFERENCE = CONFIG + 0x25c
RESTORE = 0x0307ab54
PREVIEW = 0x0307adfc
BRIGHTNESS_LIST = 0x0307d374
DISPLAY_LEVEL = 0x0306aa0c

# The stock brightness label reads "Always On" in several languages.
# Keep this separate from the player's normal screen setting.
LABELS = (
    ('屏幕保护', '开关', '亮度'), ('螢幕保護', '開關', '亮度'),
    ('Screen Saver', 'Mode', 'Brightness'), ('スクリーンセーバー', 'モード', '明るさ'),
    ('화면 보호기', '모드', '밝기'), ('Écran de veille', 'Mode', 'Luminosité'),
    ('Bildschirmschoner', 'Modus', 'Helligkeit'), ('Salvaschermo', 'Modalità', 'Luminosità'),
    ('Salvapantallas', 'Modo', 'Brillo'), ('Protetor de tela', 'Modo', 'Brilho'),
    ('Заставка', 'Режим', 'Яркость'), ('Skärmsläckare', 'Läge', 'Ljusstyrka'),
    ('โปรแกรมรักษาหน้าจอ', 'โหมด', 'ความสว่าง'), ('Wygaszacz ekranu', 'Tryb', 'Jasność'),
    ('Pauseskærm', 'Tilstand', 'Lysstyrke'), ('Schermbeveiliging', 'Modus', 'Helderheid'),
    ('Προφύλαξη οθόνης', 'Λειτουργία', 'Φωτεινότητα'), ('Spořič obrazovky', 'Režim', 'Jas'),
    ('Ekran koruyucu', 'Mod', 'Parlaklık'), ('שומר מסך', 'מצב', 'בהירות'),
    ('شاشة التوقف', 'الوضع', 'السطوع'),
)


def install(image, changes, project):
    level = project['screensaverBrightness']
    require(type(level) is int and 1 <= level <= len(LEVELS), 'Invalid screen saver brightness')

    def write(kind, off, data):
        require(0 <= off < off+len(data) <= image.fw_len, 'Invalid screen saver patch bounds')
        image.d[off:off+len(data)] = data
        changes.append(dict(kind='saver_settings_'+kind, offset=off, length=len(data)))

    def patch(kind, module, address, original, data):
        off, room = image.region(module, address)
        require(len(original) == len(data) <= room and image.d[off:off+len(data)] == original,
                f'Unexpected V3 screen saver {kind} bytes at {address:#x}')
        write(kind, off, data)

    # Reuse ten dormant recording descriptors. The enclosing System Settings
    # list and its links are finalized with the project's other visible rows.
    for base, locale, (title, mode, brightness) in zip(languages(image), LANGUAGES, LABELS, strict=True):
        def row(sid, parent, label, siblings, children=()):
            pos = siblings.index(sid)
            off = base + sid*258
            old_parent = 0xef if sid == TITLE else 0x116 if 0x117 <= sid <= 0x11b else TITLE
            require(HEADER.unpack_from(image.d, off)[:2] == (sid,old_parent),
                    f'Unexpected V3 recording resource at {sid:#x}')
            label = label.encode('utf-16-le').ljust(200, b'\0')
            header = HEADER.pack(sid, parent, pos, children[0] if children else NONE,
                                 siblings[pos-1] if pos else NONE,
                                 siblings[pos+1] if pos+1 < len(siblings) else NONE,
                                 NONE if children else 0x17 + pos, len(children),
                                 *children, *([NONE]*(21-len(children))))
            write('menu', off, header+label)

        groups = (MODE, BRIGHTNESS)
        row(TITLE, SYSTEM, title, (TITLE,), groups)
        row(MODE, TITLE, mode, groups, SWITCH)
        row(BRIGHTNESS, TITLE, brightness, groups, LEVELS)
        for sid, text in zip(SWITCH, SWITCHES[locale], strict=True):
            row(sid, MODE, text, SWITCH)
        for i, sid in enumerate(LEVELS):
            row(sid, BRIGHTNESS, str(i+1), LEVELS)

    # The regular V3 save writes the whole block. Pack the existing restores
    # for +252..259 into aligned loads, keeping the +253 clamp. Leave +25a
    # and the optional gapless byte +25b to their adjacent restore. The raw
    # block starts at sp+2c8. An update marker (+2d2), absent signature or
    # out-of-range preference initializes the enabled project default.
    original = bytes.fromhex(
        '9df81a358cf852329df81b358cf85332012b88bf8cf85302'
        '9df81c358cf854329df81d358cf855329df81e358cf85632'
        '9df81f358cf857329df820358cf858329df821358cf85932')
    restore = assemble(f"""
        ldrh.w r3,[sp,#0x51a]
        strh.w r3,[ip,#0x252]
        lsrs r3,r3,#8
        cmp r3,#1
        it hi
        strbhi.w r0,[ip,#0x253]
        ldr.w r3,[sp,#0x51c]
        str.w r3,[ip,#0x254]
        ldrh.w r3,[sp,#0x520]
        strh.w r3,[ip,#0x258]
        ldrh.w r3,[sp,#0x59a]
        cbnz r3,defaults
        ldr.w r3,[sp,#0x524]
        sub.w r3,r3,#0x530000
        cmp.w r3,#0x500
        bhs defaults
        tst.w r3,#0xfe
        beq store
    defaults:
        movw r3,#{(level-1)<<8}
    store:
        add.w r3,r3,#0x530000
        str.w r3,[ip,#0x25c]
    """, RESTORE, len(original))
    patch('restore', 1, RESTORE, original, restore)

    # Reclaim two diagnostic strings in the settings overlay and retire
    # their log calls. The dispatcher uses SID minus 0x103 for the current
    # option, SID minus 0x100 for committing the chosen leaf.
    get, put = 0x0307b220, 0x0307c5fc
    read = assemble("""
        cmp r0,#6
        beq.w 0x0307b404
        cmp r0,#0x11
        beq mode
        cmp r0,#0x14
        bne.w 0x0307b3ae
        ldrb.w r0,[r7,#0x25d]
        b.n 0x0307b3f4
    mode:
        ldrb.w r0,[r7,#0x25c]
        b.n 0x0307b3f4
    """, get, 28)
    save = assemble("""
        cmp r0,#0xe
        blo.w 0x0307d0fa
        subs r0,#0x15
        cmp r0,#1
        bls mode
        subs r0,#3
        cmp r0,#4
        bhi.w 0x0307d14a
        strb.w r7,[r5,#0x25d]
        b.w 0x0307d30e
    mode:
        strb.w r7,[r5,#0x25c]
        b.w 0x0307d30e
    """, put, 36)
    patch('display_trace', 32, 0x0307ae24, bytes.fromhex('fea0f7f78df8'), b'\x00\xbf'*3)
    patch('scroll_trace', 32, 0x0307c29e, bytes.fromhex('d7a0f5f750fe'), b'\x00\xbf'*3)
    patch('row_code', 32, get, b'MSG_SCREN_UP SetMenuService\n', read)
    patch('choice_code', 32, put, b'SetScrollingPlaylist,itemNum is %d\n\0', save)
    patch('row', 32, 0x0307b3aa, bytes.fromhex('06282ad0'), branch(0x0307b3aa, get))
    patch('choice', 32, 0x0307d0f6, bytes.fromhex('0e2827d2'), branch(0x0307d0f6, put))

    # The settings overlay posts 0xcc after initializing or moving the cursor.
    # Drive the panel from the highlighted row without touching either saved
    # level. Preserve the message for the normal redraw, including the other
    # event that shares the scroll-up call site.
    preview = assemble(f"""
        cmp r0,#0xcc
        bne redraw
        ldr r1,[r4,#0x14]
        ldrh r1,[r1]
        subw r1,r1,#{BRIGHTNESS}
        cbnz r1,redraw
        push {{r0,lr}}
        ldrb r0,[r4,#0xa]
        bl {DISPLAY_LEVEL:#x}
        pop.w {{r0,lr}}
    redraw:
        b.w 0x0306b9a0
    """, PREVIEW, 32)
    patch('preview_trace', 32, 0x0307aa80, bytes.fromhex('dea0f7f75ffa'), b'\x00\xbf'*3)
    patch('preview_code', 32, PREVIEW, b'======MSG_SYS_SET_DISPLAY_ALL\n\0\0', preview)
    for site in (0x0307b51c, 0x0307b852, 0x0307b8cc):
        patch('preview', 32, site, branch(site, 0x0306b9a0, 'bl'), branch(site, PREVIEW, 'bl'))

    # V3 snapshots the system level at entry and reapplies it on Back or
    # after a selection. Use these same paths for the saver. Its own level
    # is committed separately at +0x25d, only when the user confirms.
    brightness_list = assemble(f"""
        movw ip,#{BRIGHTNESS}
        cmp r0,ip
        it ne
        cmpne.w r0,#0x130
        bx lr
    """, BRIGHTNESS_LIST, 16)
    patch('brightness_trace', 32, 0x0307d2ac, bytes.fromhex('31a0f4f749fe'), b'\x00\xbf'*3)
    patch('brightness_code', 32, BRIGHTNESS_LIST, b'SID_SYS_ABOUT\n\0\0', brightness_list)
    for site in (0x0307b4a2, 0x0307b56c, 0x0307b5ba, 0x0307b942):
        patch('brightness_list', 32, site, bytes.fromhex('b0f5987f'),
              branch(site, BRIGHTNESS_LIST, 'bl'))
