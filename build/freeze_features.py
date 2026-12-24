"""Build the fixed V3.0.0 code and language objects for the native linker."""
from copy import deepcopy

import configuration
import firmware
import gapless_v3
import library_v3
import menu_layout
import notice_v3
import playback_v3
import saver_settings
import uac_v3


def generate(stock, emit, line):
    def object_for(name, installer, *args, seed=stock):
        image = firmware.Image(seed.d)
        changes = []
        installer(image, changes, *args)
        emit(name, image, changes)

    def project():
        p = deepcopy(firmware.DEFAULT)
        p['configuration'] = dict(order=list(range(6)), menus=[
            dict(enabled=True, features=[True] * n) for n in (2, 10, 10, 7, 9, 0)])
        return p

    # These labels are also referenced by the audio settings overlay.
    _, base, labels = uac_v3.compose({})
    emit('labels', base, labels)
    _, charging, edits = uac_v3.compose({'uacInSettings': True})
    emit('charging', charging, edits[len(labels):])
    for bits in range(1, 4):
        object_for('audio_' + str(bits), gapless_v3.install, bool(bits & 1),
                   bool(bits & 2), seed=base)
    for level in range(1, 6):
        object_for(f'brightness_{level}', saver_settings.install, {'screensaverBrightness': level})
    line('static const SDPatch *const saver_menu[] = {NULL, brightness_1, brightness_2, '
         'brightness_3, brightness_4, brightness_5};')
    object_for('scanner', library_v3.install_scan)
    object_for('resume', playback_v3.install_playback_mode)
    object_for('wide_menus', menu_layout.install)
    for option in firmware.POWER_OPTIONS:
        object_for(option, lambda im, ch: playback_v3.install_power(
            im, {'powerSaving': {x: x == option for x in firmware.POWER_OPTIONS}}, ch))
    for source in ('flash', 'tf'):
        object_for('refresh_' + source, library_v3.install_auto_refresh, source)
        p = project()
        p['configuration']['menus'][0]['features'] = [source == 'flash', source == 'tf']
        object_for('browser_' + source, lambda im, ch: configuration.apply_browser(stock, im, p, ch))
    for context in (0, 1):
        flags = [dict(kind='library_context')] if context else []
        im = firmware.Image(stock.d)
        notice_v3.install(im, flags)
        emit(f'notice_{context}', im, flags[context:])

    # Dynamic operands are relocated in features.c. Assert their positions in
    # the assembled objects here so a change to the assembly cannot drift.
    p = project()
    p['features']['controls'] = False
    p['configuration']['menus'][2]['features'][0] = False
    im, changes = firmware.Image(stock.d), []
    library_v3.install_views(im, p, changes)
    pos = im.region(22, 0x0307a84c)[0]
    assert im.d[pos+12:pos+24].hex() == '40f2fb76022808bf40f2fa76'
    for extra in (False, True):
        emit('library_context' if extra else 'library_views', im,
             [c for c in changes if c['kind'].startswith('library_context') == extra])

    p = project()
    im, changes = firmware.Image(stock.d), []
    playback_v3.install_shuffle(im, p, changes)
    pos = im.region(21, 0x0307a89c)[0]
    assert im.d[pos+6:pos+8].hex() == '052a'
    for extra in (False, True):
        emit('six_slots' if extra else 'shuffle', im, [
            c for c in changes if c['kind'] != 'shuffle_icon'
            and c['kind'].startswith('shuffle_strip') == extra])
