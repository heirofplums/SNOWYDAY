"""Exercise the packaged native service, offline, through the editor HTTP API.

python -B tests/native_packages.py RUNTIME [--projects DIR] [--require-projects] [--edge-cases]
RUNTIME is an extracted application directory. The development tree also works.
Only the service and its own compiler are started. No USB scan or transfer.
All builds, downloads, previous version data and autosaves use a temporary profile.
"""
import argparse
from contextlib import contextmanager
import datetime
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
SAVED = (('Boot-6528-previous', 6528, 60), ('Boot-6702', 6702, 30))
IMAGE = 'NANOV300.IMG'
BOOT = 'SNOWBOOT.BIN'
STOCK_HASH = '5970e2653fc098c6e85601f1a5701140fe9c23c2e58a2d022af749c86e342780'
PLANES = [bytes(48 if b & (1 << k) else 49 for b in range(256)) for k in range(8)]


def require(value, message):
    if not value:
        raise AssertionError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Client:
    """Direct loopback connection, with no proxy and no redirect handling."""

    def __init__(self, port):
        self.port = port
        self.token = self.api('/api/session')['token']

    def request(self, path, payload=None, expected=200):
        headers = {'Origin': f'http://127.0.0.1:{self.port}'}
        body = None
        if payload is not None:
            headers['X-Snowyday-Token'] = self.token
            headers['Content-Type'] = 'application/json'
            body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=45)
        try:
            connection.request('GET' if body is None else 'POST', path, body, headers)
            response = connection.getresponse()
            data = response.read()
            require(response.status == expected,
                    f'{path} returned {response.status}, expected {expected}: {data[:240]!r}')
            require(int(response.getheader('Content-Length')) == len(data), f'{path} truncated')
            return data
        finally:
            connection.close()

    def api(self, path, payload=None, expected=200):
        return json.loads(self.request(path, payload, expected))

    def build(self, project, output):
        ticket = self.api('/api/build', project, 202)['id']
        require(re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{6}', ticket), 'Unexpected build ID')
        deadline = time.monotonic() + 200
        progress = 0
        while time.monotonic() < deadline:
            job = self.api('/api/jobs/' + ticket)
            if job['status'] == 'failed':
                log = output / ticket / 'TEST-RESULTS.txt'
                tail = log.read_text(encoding='utf-8')[-1600:] if log.is_file() else ''
                raise RuntimeError(f"{job['message']}\n{tail}")
            require(job['id'] == ticket and progress <= job['progress'] <= 100,
                    'Invalid build progress')
            if job['status'] == 'ready':
                require(job['progress'] == 100, 'Incomplete build')
                return ticket, job['manifest']
            progress = job['progress']
            time.sleep(0.1)
        raise TimeoutError('Local certification exceeded its time limit')


@contextmanager
def session(runtime, profile):
    exe = runtime / 'core/snowyday-core.exe'
    stock = runtime / 'firmware/ECHO NANO V3.0.0' / IMAGE
    web = next((runtime / sub for sub in ('editor/web', '.build/editor/web', 'web', 'src/web')
                if (runtime / sub / 'index.html').is_file()), None)
    require(exe.is_file() and web and stock.is_file(), f'Incomplete runtime at {runtime}')
    require(digest(stock.read_bytes()) == STOCK_HASH, 'Incorrect V3 firmware base')
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('SNOWYDAY_', 'PYTHON'))}
    env.update(SNOWYDAY_V3_IMAGE=str(stock), SNOWYDAY_WEB=str(web), SNOWYDAY_DESKTOP='1',
               SNOWYDAY_DATA_DIR=str(profile / 'data'), SNOWYDAY_OUTPUT_DIR=str(profile / 'output'),
               SNOWYDAY_PREVIOUS_DATA_DIR=str(profile / 'previous'))
    # Keep any installed Python, ARM tools and developer DLLs off the binary search path.
    env['PATH'] = os.path.join(os.environ['SystemRoot'], 'System32')
    with (profile / 'service-errors.txt').open('wb') as errors:
        proc = subprocess.Popen([exe, 'serve'], cwd=runtime, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=errors,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        client = None
        try:
            lines = []
            waiter = threading.Thread(target=lambda: lines.append(proc.stdout.readline()), daemon=True)
            waiter.start()
            waiter.join(timeout=25)
            match = re.fullmatch(rb'SNOWYDAY http://127\.0\.0\.1:(\d+)', lines[0].strip()) if lines else None
            if not match:
                errors.flush()
                raise RuntimeError('Native service did not start: ' +
                                   (profile / 'service-errors.txt').read_text(errors='replace'))
            client = Client(int(match.group(1)))
            yield client
            client.api('/api/shutdown', {})
            require(proc.wait(timeout=10) == 0, 'Native service shutdown failed')
        finally:
            if proc.poll() is None:
                try:
                    if client:
                        client.api('/api/shutdown', {})
                    proc.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired, AssertionError, http.client.HTTPException):
                    proc.terminate()
                    proc.wait(timeout=10)
            proc.stdout.close()


def check_pixels(data, frame, label):
    # Each group of four bytes is one LCD column. Rebuild rows independently
    # from the editor's encoder. Lit pixels use ASCII zero in the project.
    actual = b''.join(data[y // 8::4].translate(PLANES[y % 8]) for y in range(32))
    require(len(actual) == 4096 and actual == frame.encode('ascii'), f'{label} pixels changed')


def check_stream(data, intro, fps, details, prefix=None):
    frames = (prefix or []) + intro['frames']
    require(len(data) == (1 + len(frames)) * 512 == details['bytes'], 'Wrong sidecar size')
    require(details['file'] == BOOT and details['frames'] == len(frames), 'Wrong sidecar metadata')
    require(details['sha256'] == digest(data), 'Wrong sidecar digest')
    key = (12 if intro.get('key') == 'VOLUME' else 64) if intro.get('skip') else 0
    knob = bool(key and intro.get('knob'))
    expected = struct.pack('<4sIIBB', b'SDB1', len(frames), round(1000 / fps), key, knob)
    require(data[:512] == expected.ljust(512, b'\0'), 'Wrong sidecar timing or skip controls')
    for i, frame in enumerate(frames, 1):
        check_pixels(data[i*512:(i+1)*512], frame, f'boot {i}')


def immediate(image, address):
    # Read a split Thumb-2 MOVW value from the original module 0 code map.
    load, start, size = struct.unpack_from('<III', image, 0x208)
    require(start <= address <= start + size - 4, 'Instruction outside module 0')
    off = 512 + load - struct.unpack_from('<I', image, 0x200)[0] + address - start
    lo, hi = struct.unpack_from('<HH', image, off)
    require(lo & 0xfbf0 == 0xf240 and not hi & 0x8000, 'Expected MOVW setting')
    return ((lo & 15) << 12) | ((lo & 0x400) << 1) | ((hi & 0x7000) >> 4) | (hi & 255)


def check_image(image, manifest, project, saver_default, streaming):
    require(len(image) == manifest['size'] == 11534340, 'Unexpected V3 image size')
    require(image[16:24] == b'Rockchip' and image[504:512] == b'RKnanoFW', 'Wrong header')
    require(image[:512] == image[10862592:10862592 + 512], 'Mismatched header copy')
    year, month_day = struct.unpack_from('<HH', image)
    require(f'{year:04x}{month_day:04x}' == manifest['updaterDate'], 'Firmware date mismatch')
    require(digest(image) == manifest['sha256'] and manifest['sourceSha256'] == STOCK_HASH,
            'Image digest mismatch')
    require(image[-4:][::-1].hex() == manifest['crc'], 'Image CRC mismatch')
    area = struct.unpack_from('<I', image, 0x14c)[0]
    require(image[area:area+16] == b'ROCK26IMAGERES  ', 'Missing picture resources')
    intro = project.get('intro', {})
    rates = project.get('animationFps', {})
    boot = [] if streaming else intro.get('frames', [])
    shutdown = project.get('shutdownFrames', [])
    saver = project.get('screensaverFrames', saver_default) if project.get('screensaver') else []
    require(len(saver) == manifest['screensaverFrameCount'], 'Unexpected screensaver length')
    count = struct.unpack_from('<I', image, area + 16)[0]
    if 'shutdownFrames' in project and len(shutdown) <= 1:
        # Still or deliberately cleared shutdown art occupies the factory
        # 16-bit bitmap at index 1. It must not extend the animation table.
        w, h, _, n, offset = struct.unpack_from('<HHIII', image, area + 32 + 16)
        require((w, h, n) == (128, 32, 8192), 'Invalid shutdown still dimensions')
        wanted = shutdown[0] if shutdown else '1' * 4096
        words = image[area+offset:area+offset+n]
        require(words == b''.join(b'\xff\xff' if bit == '1' else b'\0\0' for bit in wanted),
                'Wrong shutdown still or cleared art')
        shutdown = []
    require(count == 240 + len(boot) + len(shutdown) + len(saver), 'Unexpected embedded frames')
    index = 240
    for kind, frames in [('boot', boot), ('shutdown', shutdown), ('screensaver', saver)]:
        for i, bits in enumerate(frames, 1):
            w, h, flags, size, pos = struct.unpack_from('<HHIII', image, area + 32 + index*16)
            require((w, h, flags, size) == (128, 32, 0, 512), 'Invalid frame dimensions')
            require(32 + count*16 <= pos <= 963226-size, 'Frame outside picture storage')
            check_pixels(image[area+pos:area+pos+size], bits, f'{kind} {i}')
            index += 1
    if shutdown:
        period = round(1000 / rates.get('shutdown', 40))
        actual = [immediate(image, addr) for addr in (0x0306508a, 0x0306508e, 0x03065092)]
        require(actual == [240 + len(boot), len(shutdown), period], 'Wrong shutdown playback range')
    if boot:
        address = 0x0305062a if intro.get('skip') else 0x03050638
        require(immediate(image, address) == round(1000 / rates.get('boot', 40)), 'Wrong embedded FPS')


def exercise(client, profile, state, label, project, streaming):
    start = time.monotonic()
    output = profile / 'output'
    normalized = client.api('/api/validate', project)
    for key in ('intro', 'shutdownFrames', 'animationFps', 'screensaverFrames'):
        if key in project:
            require(project[key] == normalized[key], f'{key} changed during import')
    ticket, manifest = client.build(project, output)
    folder = output / ticket
    require(json.loads((folder / 'project.json').read_bytes()) == normalized, 'Project snapshot changed')
    require(not (folder / 'request.sdc').exists() and not (folder / 'candidate.bin').exists(),
            'Build left unverified staging files')

    def download(name):
        data = client.request(f'/download/{ticket}/{name}')
        require(data == (folder / name).read_bytes(), f'{name} changed in transit')
        return data

    require(manifest == json.loads(download('manifest.json')), 'Manifest does not match the build')
    require(manifest['id'] == ticket and manifest['filename'] == IMAGE and
            manifest['engine'] == 'snowyday-core ' + json.loads((ROOT/'package.json').read_bytes())['version'],
            'Unexpected build identity')
    require(manifest['name'] == normalized['name'] and manifest['features'] == normalized['features'],
            'Incorrect project in manifest')
    for key in ('gaplessPlayback', 'trimSilence', 'screensaver', 'wideMenus', 'autoRefresh'):
        require(manifest[key] == normalized[key], f'Wrong {key} in manifest')
    date = manifest['updaterDate']
    require(date == (profile / 'data/updater-date.txt').read_text(), 'Update date was not committed')
    log = download('TEST-RESULTS.txt').decode('utf-8')
    for marker in ('PASS: selected V3 objects', 'PASS: native checks completed'):
        require(marker in log, f'Missing validation result: {marker}')
    require('FAIL:' not in log, 'Build reported an unsuccessful verification')
    if 'shutdownFrames' in normalized:
        require('test_shutdown_frames_on_each_poweroff_path ... ok' in log, 'Shutdown check missing')
    if normalized.get('screensaver'):
        require('test_screen_saver_preferences ... ok' in log, 'Screensaver check missing')
    image = download(IMAGE)
    check_image(image, manifest, normalized, state['screensaverDefault'], streaming)
    if streaming:
        for marker in ('test_sidecar_matches_every_project_pixel',
                       'test_full_animation_from_internal_storage_to_display',
                       'test_early_startup_does_not_draw_before_the_sidecar',
                       'test_read_only_fragmented_file_and_fallbacks'):
            require(marker + ' ... ok' in log, f'Missing playback validation: {marker}')
        sidecar = download(BOOT)
        intro = normalized['intro']
        prefix = []
        if not intro['replace']:
            for i in range(204, 240):
                pixels = normalized['assets'].get(str(i)) or client.api(f'/api/assets/{i}')['pixels']
                prefix.append(pixels)
        check_stream(sidecar, intro, normalized.get('animationFps', {}).get('boot', 40),
                     manifest['externalBoot'], prefix)
        protected = BOOT
    else:
        require('externalBoot' not in manifest and not (folder / BOOT).exists(), 'Unexpected sidecar')
        client.request(f'/download/{ticket}/{BOOT}', expected=404)
        protected = IMAGE
    # The renderer must never be able to download a previously verified image
    # or boot file after its contents change. Alter only a scratch copy here.
    with (folder / protected).open('r+b') as f:
        last = f.seek(-1, os.SEEK_END)
        old = f.read(1)
        f.seek(last)
        f.write(bytes([old[0] ^ 1]))
    try:
        client.request(f'/download/{ticket}/{protected}', expected=400)
    finally:
        with (folder / protected).open('r+b') as f:
            f.seek(last)
            f.write(old)
    download(protected)
    client.request(f'/download/{ticket}/project.json', expected=404)
    frames = len(normalized.get('intro', {}).get('frames', []))
    shutdown = len(normalized.get('shutdownFrames', []))
    saver = manifest['screensaverFrameCount']
    print(f'PASS {label}: {frames} boot, {shutdown} shutdown, {saver} screensaver, '
          f'{"two files" if streaming else "one image"} ({time.monotonic()-start:.1f}s)', flush=True)
    return ticket, datetime.datetime.strptime(date, '%Y%m%d').date()


def projects(state, sources):
    default = state['project']
    yield 'default', default, False
    frames = [('0' * (i + 1) + '1' * (127 - i)) * 32 for i in range(4)]
    # Legacy assignment shape also exercises migration into the four current
    # environments before certification. Home points to a reordered Shuffle.
    config = dict(order=[4, 5, 0, 2, 1, 3], home=5,
                  menus=[dict(enabled=True, features=[True] * n) for n in (2, 10, 10, 6, 9, 0)],
                  bindings=dict(menu=dict(press='SELECT', double='NONE', hold='BACK'),
                                playback=dict(press='PLAY / PAUSE', double='REPEAT MODE', hold='BACK')))
    configured = dict(default, name='SNOWYDAY \u2603', wideMenus=True,
                      configuration=config, uacInSettings=True,
                      screenSoftlock=dict(mode='selected', volume=True, playPause=True, tracks=False),
                      autoRefresh=True, gaplessPlayback=True, trimSilence=True, screensaver=True,
                      powerSaving=dict(decoderClocks=True, idleSleep=True, wheelPolling=True),
                      intro=dict(replace=True, skip=True, key='VOLUME', knob=True, frames=frames),
                      animationFps=dict(boot=25, shutdown=20, screensaver=20),
                      shutdownFrames=frames[::-1])
    yield 'short', configured, False
    for name, boot, shutdown in SAVED:
        source = sources / (name + '.snowyday')
        if source.is_file():
            project = json.loads(source.read_bytes())
            require(len(project['intro']['frames']) == boot and project['intro']['replace'] and
                    len(project['shutdownFrames']) == shutdown, f'Unexpected frames in {name}')
            yield name, project, True
        elif boot == 6702:
            # A public checkout does not contain the author's private projects.
            # Exercise automatic streaming with unique, ordered frames anyway.
            unique = [f'{i:016b}' * 256 for i in range(boot)]
            yield 'synthetic 6702', dict(configured, intro=dict(configured['intro'], frames=unique)), True


def edge_projects(client, default):
    # Original ignores stored custom gestures. No configuration means the
    # stock library and physical power scanner should both remain in place.
    original = dict(default, features={k: False for k in default['features']},
                    powerPress=dict(default['powerPress'], playback='PLAY / PAUSE'),
                    shutdownControl=dict(default['shutdownControl'], key='left', safeguard=False))
    yield 'original controls', original, False
    only_shuffle = dict(order=[5, 0, 4, 1, 3, 2], home=5,
                        menus=[dict(enabled=i == 5, features=[i < 3] * n)
                               for i, n in enumerate((2, 10, 10, 6, 9, 0))],
                        bindings=dict(menu=dict(press='SELECT', double='NONE', hold='BACK'),
                                      playback=dict(press='PLAY / PAUSE', double='REPEAT MODE', hold='BACK')))
    yield 'only Shuffle', dict(original, configuration=only_shuffle), False
    migrated = client.api('/api/validate', dict(default, configuration=only_shuffle))
    buttons = migrated['configuration']['bindings']
    buttons['rocker']['scroll'].update(up_press='NEXT ITEM', down_press='PREVIOUS ITEM',
                                       down_hold='NONE', up_hold='DEFAULT')
    buttons['select']['playback'].update(press='SCREEN ON / OFF', double='ADD TO FAVORITE')
    migrated['powerPress']['playback'] = 'PLAY / PAUSE'
    migrated['powerDouble']['playback'] = 'REPEAT MODE'
    migrated['shutdownControl']['key'] = 'right'
    migrated['shutdownControl']['hold']['playback'] = 'BACK'
    migrated['screenSoftlock']['mode'] = 'selected'
    yield 'reserved rocker and knob hold', migrated, False

    # These thresholds are specific to V3.0.0 with stock bitmaps. One extra
    # distinct frame must stream the entire timeline. Aliases still fit.
    frames = [f'{i:016b}' * 256 for i in range(1500, 1833)]
    intro = dict(key='SELECT', skip=True, replace=True, knob=True, frames=frames)
    yield 'last embedded', dict(default, intro=dict(intro, frames=frames[:-1]),
                                animationFps={'boot': 1}), False
    yield 'first streamed', dict(default, intro=intro, animationFps={'boot': 60}), True
    yield 'duplicate frame', dict(default, intro=dict(intro, frames=frames[:-1] + frames[:1])), False
    yield 'append stock prefix', dict(default, intro=dict(intro, replace=False),
                                      assets={'204': frames[-1], '239': frames[0]}), True
    yield 'cleared boot and shutdown', dict(default, intro=dict(intro, frames=[]),
                                             shutdownFrames=[]), False
    yield 'shutdown still and saver', dict(default, shutdownFrames=frames[:1],
                                            screensaver=True, screensaverBrightness=1,
                                            screensaverFrames=frames[2:3]), False
    yield 'swapped artwork', dict(default, intro=dict(intro, frames=frames[:12]),
                                  shutdownFrames=frames[:12][::-1], screensaver=True,
                                  screensaverBrightness=5, screensaverFrames=frames[8:14],
                                  animationFps=dict(boot=23.976, shutdown=60, screensaver=59.94)), False


def run(runtime, sources, require_projects, edge_cases=False):
    if require_projects:
        for name, *_ in SAVED:
            require((sources / (name + '.snowyday')).is_file(), f'Missing project: {name}')
    with tempfile.TemporaryDirectory(prefix='snowyday-native-') as temp:
        profile = Path(temp)
        previous = profile / 'previous'
        previous.mkdir()
        (previous / 'updater-date.txt').write_text('20261230')
        with session(runtime, profile) as client:
            state = client.api('/api/state')
            require(state['desktop'] and state['token'] == client.token, 'Wrong desktop session')
            require(len(state['assets']) == 245 and len(state['screensaverDefault']) == 84,
                    'Incomplete artwork inventory')
            for name in ('', 'app.js', 'frame-import.js', 'style.css', 'mark.svg', 'project_icon.png',
                         'upload_icon.png', 'device-buttons.svg', 'device-screen.svg', 'brand-glyphs.json'):
                require(client.request('/' + name), f'Missing resource {name}')
            for index in (0, 1, 167, 204, 239, 240, 244):
                asset = client.api(f'/api/assets/{index}')
                require(len(asset['pixels']) == asset['width'] * asset['height'] and
                        set(asset['pixels']) <= {'0', '1'}, f'Invalid pixels in asset {index}')
            client.api('/api/assets/245', expected=400)
            default = state['project']
            for invalid in (dict(schema=2), dict(assets={'1': 'x' * 4096}),
                            dict(animationFps={'boot': 0}), dict(shutdownFrames=['0'])):
                client.api('/api/validate', dict(default, **invalid), 400)
            client.api('/api/build', dict(default, screensaver=True, screensaverFrames=[]), 400)
            shutdown = dict(default['shutdownControl'], key='none')
            client.api('/api/build', dict(default, shutdownControl=shutdown), 400)
            require(not list((profile / 'output').iterdir()), 'Invalid project reached compiler')
            last = datetime.date(2026, 12, 30)
            for label, project, streaming in projects(state, sources):
                if label == 'short':
                    client.api('/api/project', project)
                    saved = client.api('/api/validate', project)
                ticket, date = exercise(client, profile, state, label, project, streaming)
                require(date == last + datetime.timedelta(days=1), 'Updater date did not advance')
                last = date
                if label == 'default':
                    first = ticket
            if edge_cases:
                for label, project, streaming in edge_projects(client, default):
                    exercise(client, profile, state, label, project, streaming)
            # The first successful build is still readable in this session.
            client.request(f'/download/{first}/{IMAGE}')
        with session(runtime, profile) as fresh:
            require(fresh.api('/api/state')['project'] == saved, 'Project autosave failed')
            fresh.request(f'/download/{ticket}/{IMAGE}', expected=404)
            fresh.api(f'/api/jobs/{ticket}', expected=404)
        # The window flushes on close, even after an unreadable autosave.
        damaged = b'{"schema":1,"name":"Incomplete project"'
        (profile / 'data/project.json').write_bytes(damaged)
        with session(runtime, profile) as recovery:
            fallback = recovery.api('/api/state')['project']
            recovery.api('/api/project', fallback)
            backups = list((profile / 'data').glob('recovered-*.snowyday'))
            require(len(backups) == 1 and backups[0].read_bytes() == damaged,
                    'Recovery copy of the previous project was lost')
        require((previous / 'updater-date.txt').read_text() == '20261230', 'Prior profile changed')
        print('PASS native service validation, downloads, autosave and session isolation.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runtime', type=Path, nargs='?', default=ROOT)
    default_projects = ROOT / 'projects'
    parser.add_argument('--projects', type=Path,
                        default=Path(os.environ.get('SNOWYDAY_TEST_PROJECTS', default_projects)))
    parser.add_argument('--require-projects', action='store_true')
    parser.add_argument('--edge-cases', action='store_true',
                        help='Also test stream capacity, animation swaps, and control combinations')
    args = parser.parse_args()
    run(args.runtime.resolve(), args.projects.resolve(), args.require_projects, args.edge_cases)
