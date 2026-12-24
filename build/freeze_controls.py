"""Assemble the finite V3 input routines at build time.

The native compiler chooses the required entry points and builds the gesture
tables for the actual project. No user bindings are needed here.
"""
from copy import deepcopy

import firmware
import control_configuration as controls
import power_press
import shutdown_scanner
import softlock_volume


def generate(stock, emit, line):
    def sample(*, alternate=False, remap=False, moved=False, double=False,
               saver=False, lock='standard', mask=0, menu=False):
        project = deepcopy(firmware.DEFAULT)
        keys = deepcopy(firmware.DEFAULT_BINDINGS)
        project['configuration'] = {
            'bindings': keys,
            'menus': [{'enabled': i < 5 or menu} for i in range(6)],
        }
        project['features']['memory'] = menu
        project['screensaver'] = saver
        project['screenSoftlock'].update(mode=lock, volume=bool(mask & 1),
                                         playPause=bool(mask & 2), tracks=bool(mask & 4))
        if alternate:
            keys['select']['playback']['press'] = power_press.SCREEN
        if remap:
            project['powerPress']['playback'] = 'PLAY / PAUSE'
        if moved:
            project['shutdownControl']['key'] = 'select'
        if double:
            project['powerDouble']['playback'] = 'REPEAT MODE'
        image, changes = firmware.Image(stock.d), []
        controls.apply_controls(stock, image, project, changes, calls, press=project['powerPress'])
        return image, changes

    def group(name, sample_data, *kinds):
        image, changes = sample_data
        chosen = [c for c in changes if c['kind'] in kinds]
        if not chosen:
            raise ValueError(f'No control code for {name}')
        emit(name, image, chosen)

    def pointers(name, symbols):
        line(f'static const SDPatch *const {name}[] = {{' + ', '.join(symbols) + '};')

    # The menu compiler writes the initial visible tab from the chosen home ID.
    initial, changes = firmware.Image(stock.d), []
    calls, _ = controls.install_controls(stock, initial, {}, changes)
    emit('ctl_init', initial, [c for c in changes if c['kind'] != 'initial_menu'])
    base, changes = sample()
    if controls.SLOTS['table'][1] != 64 or len(controls.binding_table(firmware.DEFAULT_BINDINGS)) != 64:
        raise ValueError('Expected four 16-byte gesture rows')
    emit('ctl_base', base, [c for c in changes if c['kind'] != 'configured_input_table'])
    line(f'#define CTL_BINDINGS {controls.SLOTS["table"][0]:#x}u')
    line(f'#define CTL_POWER {power_press.TABLE:#x}u')
    menu = sample(menu=True)
    group('ctl_memory', menu, 'configured_input_memory_restore')
    group('ctl_shuffle', menu, 'configured_input_cycle')

    # The screen handler and double-click dispatch live separately from the
    # basic key reader, so they do not multiply the number of reader variants.
    # Check the variable-sized power table at its actual relocation site.
    # The bytes after each field can be executable code, including in HOLD.
    table = stock.region(0, power_press.TABLE)[0]
    double_table = '0f000001 0f060001 0f000001 0f000001'
    for name, options, expected in (
        ('alias', dict(alternate=True), ''),
        ('tap', dict(remap=True), '0f050f0f'),
        ('tap_alias', dict(remap=True, alternate=True), '0f850f0f'),
        ('hold', dict(moved=True), '0f0f0f0f 80808080 1720'),
        ('double', dict(double=True), double_table),
        ('double_hold', dict(double=True, moved=True), double_table),
    ):
        image, changes = sample(**options)
        probe = bytes.fromhex(expected)
        if image.d[table:table+len(probe)] != probe:
            raise ValueError(f'Unexpected power table layout in {name}')
        selected = []
        for change in changes:
            if change['kind'] in ('power_press', 'power_press_reader'):
                selected.append(change)
            if change['kind'] in ('configured_input_input', 'configured_input_buttons',
                                  'configured_input_action'):
                start = change['offset']
                end = start + change['length']
                if image.d[start:end] != base.d[start:end]:
                    selected.append(change)
        emit('ctl_' + name, image, selected)

    group('ctl_wake', sample(double=True, lock='wake'), 'configured_input_input')
    for saver in (0, 1):
        screen, press = [], []
        for lock in ('standard', 'selected', 'wake'):
            for mask in range(8 if lock == 'selected' else 1):
                data = sample(double=True, saver=bool(saver), lock=lock, mask=mask)
                if not mask:
                    name = f'ctl_screen_{saver}_{lock}'
                    group(name, data, 'screen_action', 'screen_hold_repeat', 'softlock_wheel')
                    screen.append(name)
                name = f'ctl_dark_{saver}_{lock}_{mask}'
                group(name, data, 'power_double')
                press.append(name)
        pointers(f'ctl_screen_{saver}', screen)
        pointers(f'ctl_dark_{saver}', press)
        image, changes = sample(double=True, saver=bool(saver), lock='selected', mask=1)
        softlock_volume.install(image, changes, saver=bool(saver))
        group(f'ctl_popup_{saver}', (image, changes), 'softlock_volume')

    image, changes = firmware.Image(stock.d), []
    shutdown_scanner.match_knob_hold(image, changes)
    emit('ctl_knob', image, changes)
    scanners = []
    for key in ('select', 'left', 'right'):
        for safeguard in (False, True):
            for early in (False, True):
                image, changes = firmware.Image(stock.d), []
                shutdown_scanner.install(image, changes, firmware.SHUTDOWN_KEYS[key],
                                         safeguard, playback_back=early)
                name = f'ctl_scan_{key}_{int(safeguard)}_{int(early)}'
                emit(name, image, changes)
                scanners.append(name)
    pointers('ctl_scanners', scanners)
