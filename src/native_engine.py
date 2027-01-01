"""Translate normalized editor settings to the native compiler's SDC2 format.

This interface deliberately has no offsets, ARM instructions or patch records.
Only the native compiler decides what to change in the supplied base image.
"""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile

import firmware
import screensaver
from control_configuration import ACTION

CORE = firmware.ROOT / 'core' / 'snowyday-core.exe'
ENVIRONMENTS = ('menu', 'playback', 'scroll', 'confirm')
GESTURES = (('select', ('press', 'double', 'hold')),
            ('rocker', ('up_press', 'up_double', 'up_hold', 'down_press', 'down_double', 'down_hold')),
            ('knob', ('counterclockwise', 'clockwise')))
WIRE = {**ACTION, 'DEFAULT': 255, 'PREVIOUS ITEM': 16, 'NEXT ITEM': 17, 'DECREASE': 18, 'INCREASE': 19}


def write_request(p, stream):
    firmware.require_shutdown(p)
    feat, power = p['features'], p['powerSaving']
    lock, shutdown = p['screenSoftlock'], p['shutdownControl']
    config = p.get('configuration', {})
    menus = config.get('menus') or [dict(enabled=bool(n), features=[True]*n)
                                    for n in (2, 10, 10, 6, 9, 0)]
    bindings = config.get('bindings', firmware.DEFAULT_BINDINGS)
    rates = p.get('animationFps', {})
    fields = bytearray(b'SDC2')
    fields.extend((
        feat['controls'], feat['memory'], feat['volumeDirection'], feat['hideFavorites'], feat['shortLabel'],
        p['uacInSettings'], p['gaplessPlayback'], p['trimSilence'], p['autoRefresh'],
        p['refreshSource'] == 'flash', p.get('wideMenus', False), p['screensaver'],
        not config and not feat['controls'], power['decoderClocks'], power['idleSleep'], power['wheelPolling'],
        shutdown['safeguard'], lock['volume'], lock['playPause'], lock['tracks'], 'boot' in rates,
        ('knob','select','left','right').index(shutdown['key']) if feat['controls'] else 0,
        ('standard','selected','wake').index(lock['mode']), p['screensaverBrightness'],
        config.get('home', 255), menus[5]['enabled']))
    fields.extend(struct.pack('<HH', round(1000/rates.get('shutdown', 40)),
                              round(rates.get('screensaver', screensaver.DEFAULT_FPS)*100)))
    fields.extend(config.get('order', range(6)))
    fields.extend(m['enabled'] for m in menus)
    for index, menu in enumerate(menus):
        row = bytearray(menu['features']).ljust(10, b'\0')
        if index == 3:
            row[6] = p['gaplessPlayback']
        elif index == 4:
            row[2] = p['uacInSettings']
        fields.extend(row)
    for actions in (p['powerPress'], p['powerDouble'], shutdown['hold']):
        fields.extend(WIRE[actions[env]] for env in ENVIRONMENTS)
    for env in ENVIRONMENTS:
        for key, gestures in GESTURES:
            fields.extend(WIRE[bindings[key][env][g]] for g in gestures)
    fields.extend(p['shuffleIcon'].encode('ascii'))
    if len(fields) != 482:
        raise ValueError('Incorrect native settings length.')
    stream.write(fields)
    intro = p.get('intro', {})
    flags = (int(intro.get('replace', False)) | (int(intro.get('skip', False)) << 1)
             | ((intro.get('key') == 'VOLUME') << 2) | (int(intro.get('knob', False)) << 3))
    frames = intro.get('frames', ())
    outro = p.get('shutdownFrames', ())
    saver = screensaver.frames_for(p)
    stream.write(struct.pack('<4s6I', b'ART1', len(p['assets']), len(frames),
                             len(outro) if 'shutdownFrames' in p else 0xffffffff,
                             len(saver), round(1000 / rates.get('boot', 40)), flags))
    for key, data in p['assets'].items():
        stream.write(struct.pack('<II', int(key), len(data)))
        stream.write(data.encode('ascii'))
    for sequence in (frames, outro, saver):
        for bits in sequence:
            stream.write(bits.encode('ascii'))


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(*args, cwd=None, data=None):
    if not CORE.is_file():
        raise ValueError('SNOWYDAY native compiler is missing. Build or reinstall this version.')
    proc = subprocess.run([str(CORE), *map(str, args)], cwd=cwd,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                          capture_output=True, input=data, timeout=180)
    if proc.returncode == 17:
        raise FileExistsError('Staging file already exists.')
    if (proc.returncode & 0xffffffff) == 0xc000001d:
        raise ValueError('The compiler encountered an unsupported CPU instruction. '
                         'Install the latest Windows x64 build of SNOWYDAY.')
    if proc.returncode:
        raise ValueError(proc.stderr.decode('utf-8', 'replace').strip() or f'Native compiler stopped ({proc.returncode}).')
    return proc.stdout.decode('utf-8')


def compile_project(project, directory, date):
    root = Path(directory).resolve()
    image, boot = root / 'candidate.bin', root / 'SNOWBOOT.BIN'
    if image.exists() or boot.exists():
        raise ValueError('Build directory already contains firmware output.')
    with tempfile.NamedTemporaryFile(dir=root, suffix='.sdc', delete_on_close=False) as request:
        write_request(project, request)
        request.close()
        report = json.loads(run('compile', firmware.STOCK.resolve(), request.name, date, cwd=root))
    if file_hash(image) != report['sha256']:
        raise ValueError('Native firmware readback failed.')
    if bool(report['frames']) != boot.exists() or (report['frames'] and (
            boot.stat().st_size != (1 + report['frames']) * 512 or file_hash(boot) != report['bootSha256'])):
        raise ValueError('Native animation readback failed.')
    return report
