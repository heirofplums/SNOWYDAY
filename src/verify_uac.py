"""Exercise the generated V3 menu paths with the player's Thumb instructions."""
import struct
from player_text import LANGUAGES, shared_labels
from uac_v3 import (HEADER, MODES, ORIGINAL, SYSTEM, TITLE, WITH_UAC, NONE,
                    languages, require, location)


def check_resources(image, project):
    from configuration import SETTINGS
    settings = project.get('uacInSettings',False)
    selected = project.get('configuration',{}).get('menus')
    rows = [sid for i,sid in enumerate(SETTINGS[4][1]) if
            (settings if sid == TITLE else not selected or selected[4]['features'][i])]
    if not project['features']['controls']:
        rows.insert(sum(sid in rows for sid in (0x124,0x136)),0x143)
    if project.get('screensaver'):
        import saver_settings as saver
        from player_text import SWITCHES
        rows.insert(int(0x124 in rows), saver.TITLE)
    for lang, base in enumerate(languages(image)):
        for sid, label in shared_labels(lang).items():
            off = image.lang_text(lang, sid)
            require(image.d[off:off+200] == label.encode('utf-16-le').ljust(200, b'\0'),
                    f'Incorrect {LANGUAGES[lang]} label at {sid:#x}')
        def header(sid):
            return HEADER.unpack_from(image.d, base + 258 * sid)
        def check_list(parent, ids):
            h = header(parent)
            require(h[0] == parent and h[3] == (ids[0] if ids else NONE) and h[7] == len(ids)
                    and h[8:8 + len(ids)] == tuple(ids), 'Invalid settings child list')
            for i, sid in enumerate(ids):
                h = header(sid)
                require(h[:3] == (sid, parent, i) and
                        h[4:6] == (ids[i-1] if i else NONE, ids[i+1] if i+1 < len(ids) else NONE),
                        'Broken settings links')
                off = base + 258 * sid + HEADER.size
                require(any(image.d[off:off + 200]), 'Missing settings label')
        check_list(SYSTEM, rows)
        if settings:
            check_list(TITLE, MODES)
        if project.get('screensaver'):
            check_list(saver.TITLE, (saver.MODE, saver.BRIGHTNESS))
            check_list(saver.MODE, saver.SWITCH)
            check_list(saver.BRIGHTNESS, saver.LEVELS)
            ids = (saver.TITLE, saver.MODE, saver.BRIGHTNESS, *saver.SWITCH, *saver.LEVELS)
            labels = (*saver.LABELS[lang], *SWITCHES[LANGUAGES[lang]], '1', '2', '3', '4', '5')
            for sid, label in zip(ids, labels, strict=True):
                off = image.lang_text(lang, sid)
                require(image.d[off:off+200] == label.encode('utf-16-le').ljust(200, b'\0'),
                        f'Incorrect {LANGUAGES[lang]} screen saver label at {sid:#x}')


def native(image, settings):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                   UC_ARM_REG_R0, UC_ARM_REG_R1)

    def machine(module):
        cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(0x03000000, 0x100000)
        for index in (0, module):
            desc = image.modules[index]
            for part in ('code', 'data'):
                off = image.l2f(desc[part + '_load'])
                cpu.mem_write(desc[part + '_exec'], bytes(image.d[off:off + desc[part + '_len']]))
        cpu.reg_write(UC_ARM_REG_SP, 0x030ff000)
        cpu.reg_write(UC_ARM_REG_LR, 0x030f0001)
        return cpu

    def run(cpu, start, stops, stubs=()):
        def dispatch(uc, address, size, data):
            if address in stops:
                uc.emu_stop()
            elif address in stubs:
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        hook = cpu.hook_add(UC_HOOK_CODE, dispatch)
        try:
            cpu.emu_start(start | 1, 0, count=600)
            pc = cpu.reg_read(UC_ARM_REG_PC)
            require(pc in stops, f'Unexpected V3 firmware path at {pc:#x}')
        finally:
            cpu.hook_del(hook)

    config = 0x0300c190
    # Real USB event flag and picker state. Stop before the power driver.
    for usb, double, row in [(0, True, 0), (1, False, 0), (1, True, 0),
                             (1, True, 1), (1, True, 2)]:
        cpu = machine(9)
        cpu.mem_write(config + 0x247, bytes([usb]))
        cpu.mem_write(config + 0x256, bytes([row]))
        cpu.mem_write(0x0300c167, b'\x00')
        cpu.mem_write(0x0300c05c, bytes(5))
        cpu.mem_write(0x03004ce4, struct.pack('<I', int(double) << 9))
        run(cpu, 0x0307d998, {0x0307da22, 0x0307da10, 0x0307d9e6})
        opened, selected = cpu.mem_read(0x0300c05d, 2)
        require(opened == int(bool(usb and double and not settings)), 'Unexpected USB DAC shortcut')
        if opened:
            require(selected == row, 'Incorrect DAC mode selection')

    # Read actual generated resources. Simulate the storage read at the
    # resource boundary and stop before drawing, saving to flash or driving USB.
    for sid, preference, row in [(0x103, 0x244, 2), (0x143, 0x255, 1),
                                 (0x10b, 0x245, 1), (0x128, 0x18, 4)] + (
                                     [(TITLE, 0x256, i) for i in range(3)] if settings else []):
        cpu = machine(32)
        base = languages(image)[2]
        stack, data, state = 0x03005150, 0x030e0000, 0x0300e8fc
        cpu.mem_write(state, bytes(32))
        cpu.mem_write(stack, bytes(72))
        cpu.mem_write(config + preference, bytes([row]))
        cpu.mem_write(stack + 0x14, struct.pack('<I', data))
        cpu.mem_write(data + 16, struct.pack('<H', sid))
        cpu.reg_write(UC_ARM_REG_R0, sid)

        def read_resource(uc, address, size, data):
            start = base + 258 * uc.reg_read(UC_ARM_REG_R0)
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), bytes(image.d[start:start + 58]))
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        cpu.hook_add(UC_HOOK_CODE, read_resource, begin=0x03069218, end=0x03069218)
        run(cpu, 0x0307b308, {0x0307b51a}, {0x0306b9e2})
        require(cpu.mem_read(stack + 24 + 10, 2) == struct.pack('<H', row),
                f'Wrong saved row in settings menu {sid:#x}')
        if sid == TITLE:
            choice = (row + 1) % 3
            cpu.mem_write(stack + 24 + 10, struct.pack('<H', choice))
            cpu.reg_write(UC_ARM_REG_R0, MODES[choice])
            run(cpu, 0x0307b308, {0x0307c27c})
            require(cpu.mem_read(config + 0x256, 1)[0] == choice,
                    'Native settings selection did not update charging mode')
            text, detail = struct.unpack('<HH', cpu.mem_read(cpu.reg_read(UC_ARM_REG_SP), 4))
            require((text, detail) == (MODES[choice], 0x76 + choice), 'Incorrect charging feedback')


def verify(image, project):
    settings = project.get('uacInSettings', False)
    check_resources(image, project)
    native(image, settings)
    return ('V3.0.0 / UAC charging / ' + location(project) +
            '\nPASS  Settings hierarchy, charging, music and switch labels in all 21 languages'
            '\nPASS  ARM USB DATA, DAC and double-press routing'
            '\nPASS  ARM settings selection and adjacent menus'
            '\nStorage, display and USB hardware have not been tested on a physical player.\n')
