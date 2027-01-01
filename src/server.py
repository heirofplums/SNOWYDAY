"""SNOWYDAY local desktop companion. Python standard library only for the host."""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timedelta
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import secrets
import shutil
import struct
import subprocess
import sys
import threading
from xml.etree import ElementTree
from urllib.parse import urlparse
import webbrowser

from firmware import ROOT, REPO, STOCK, DEFAULT, SHUFFLE_ICON, Image, stock_image, asset_table, pixels, validate_project, require_shutdown, project_hash
import native_engine
import uac_v3
import screensaver
from build_variant import DUAL_POWER_TEST, POWER_CONTROLS

HERE = Path(__file__).resolve().parent
VERSION = json.loads((ROOT / 'package.json').read_text(encoding='utf-8'))['version']
WEB = HERE / 'web'
DATA = Path(os.environ.get('SNOWYDAY_DATA_DIR', str(HERE / '.state')))
OUTPUT = Path(os.environ.get('SNOWYDAY_OUTPUT_DIR', str(ROOT / 'firmware/generated')))
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.Lock()
JOBS = {}
UPLOAD_LOCK = threading.Lock()
IMAGE = None
ASSETS = None
# A streamed boot and a separately edited saver can coexist in one project.
MAX_BODY = 3_000_000 + 2 * (65535 - 240) * 4112
PROJECT_LOCK = threading.Lock()
UPDATE_FILENAME = 'NANOV300.IMG'


def studio_page():
    html = (WEB / 'index.html').read_text(encoding='utf-8')
    for side in ('buttons', 'screen'):
        # Render the manual paths within the same SVG as the control markers.
        art = (WEB / f'device-{side}.svg').read_text(encoding='utf-8')
        view_box = ElementTree.fromstring(art).attrib['viewBox']
        paths = art.split('>', 1)[1].rsplit('</svg>', 1)[0]
        html = html.replace(f'><!-- device-{side} -->', f' viewBox="{view_box}">{paths}')
    return html.encode('utf-8')


def saved_project():
    try:
        return validate_project(json.loads((DATA/'project.json').read_text(encoding='utf-8')))
    except (OSError, ValueError, TypeError):
        return validate_project(copy.deepcopy(DEFAULT)) if POWER_CONTROLS else copy.deepcopy(DEFAULT)


def save_project(value):
    project=validate_project(value)
    with PROJECT_LOCK:
        DATA.mkdir(parents=True,exist_ok=True)
        temporary=DATA/'project.tmp'
        temporary.write_text(json.dumps(project,indent=2),encoding='utf-8')
        temporary.replace(DATA/'project.json')
    return {'saved':True}


def usb_volumes():
    """Resolve mounted volumes through their physical USB disk, never drive-letter guesses."""
    if os.name != 'nt':
        return []
    script = r'''
    $ErrorActionPreference = 'Stop'
    $result = @(Get-CimInstance Win32_DiskDrive | Where-Object { $_.InterfaceType -eq 'USB' -or $_.PNPDeviceID -like 'USBSTOR*' } | ForEach-Object {
      $disk = $_
      Get-CimAssociatedInstance -InputObject $disk -Association Win32_DiskDriveToDiskPartition | ForEach-Object {
        Get-CimAssociatedInstance -InputObject $_ -Association Win32_LogicalDiskToPartition | ForEach-Object {
          [PSCustomObject]@{ drive=$_.DeviceID; label=$_.VolumeName; free=[string]$_.FreeSpace; size=[string]$_.Size; model=$disk.Model; serial=$disk.SerialNumber; pnp=$disk.PNPDeviceID }
        }
      }
    })
    ConvertTo-Json -InputObject $result -Compress
    '''
    run = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                         capture_output=True, text=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    if run.returncode:
        raise ValueError('Windows could not enumerate USB storage. Reconnect in data mode and retry.')
    rows = json.loads(run.stdout or '[]')
    if isinstance(rows, dict):
        rows = [rows]
    result = []
    for row in rows:
        import re
        if not re.fullmatch(r'[A-Z]:', row.get('drive', '')):
            continue
        identity = '|'.join(str(row.get(k, '')) for k in ('pnp', 'serial', 'drive', 'size'))
        # Use the mounted volume capacity (the same units shown by the picker).
        # The TF slot can share the internal drive's USB model and PNP identity.
        size=int(row['size'] or 0)
        names=(row.get('label') or '',row.get('model') or '',row.get('pnp') or '')
        echo_nano=any(re.search(r'echo[\s_-]*nano|nano[\s_-]*echo',name,re.I) for name in names)
        nano_internal=echo_nano and 244*1024**2 <= size < 248*1024**2
        result.append(dict(id=hashlib.sha256(identity.encode()).hexdigest(), drive=row['drive'],
                           label=row.get('label') or 'USB storage', model=row.get('model') or '',
                           free=int(row['free'] or 0), size=size, nanoInternal=nano_internal,
                           likelyNano=bool(re.search(r'echo.?nano|snowsky|fiio', f"{row.get('model')} {row.get('label')}", re.I))))
    return sorted(result,key=lambda d:(not d['nanoInternal'],d['drive']))


def update_job(job_id, **values):
    with LOCK:
        JOBS[job_id].update(values)


def build_job(job_id, project):
    output = OUTPUT / job_id
    try:
        output.mkdir(parents=True, exist_ok=False)
        (output / 'project.json').write_text(json.dumps(project, indent=2), encoding='utf-8')
        filename = UPDATE_FILENAME
        update_job(job_id, message='Assembling selected functions and artwork', progress=15)
        stock = stock_image()
        # An updater ordering field, deliberately separate from the actual calendar date.
        # Order new updates after the last local release, even in a new profile.
        dates = [stock.date,'20261210']
        # Keep only the updater sequence across sessions, not the compiled
        # image. Clearing the session cache must not make the next update older.
        counter = Path(os.environ.get('SNOWYDAY_BASE_DATA_DIR', DATA)) / 'updater-date.txt'
        # Read the last v1 update sequence without migrating or writing its profile.
        counters = [counter]
        if counter.parent.parent.name == 'SNOWYDAY 2':
            counters.append(counter.parent.parent.with_name('SNOWYDAY')/'data'/'updater-date.txt')
        for source in counters:
            try:
                previous_date=source.read_text().strip()
                if len(previous_date)==8 and datetime.strptime(previous_date,'%Y%m%d').strftime('%Y%m%d')==previous_date:
                    dates.append(previous_date)
            except (ValueError,OSError):
                pass
        for p in (ROOT / 'firmware').glob('*/NANOV[23]00.IMG'):
            try:
                dates.append(Image(p.read_bytes()).date)
            except (ValueError, OSError):
                pass
        for p in list(OUTPUT.glob('*/manifest.json'))+list((DATA.parent/'Builds').glob('*/manifest.json')):
            try:
                previous=json.loads(p.read_text())
                dates.extend([previous['updaterDate'],previous.get('rollbackDate',previous['updaterDate'])])
            except (ValueError, KeyError, OSError):
                pass
        date = (datetime.strptime(max(dates), '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
        update_job(job_id, message='Compiling firmware and artwork in SNOWYDAY Core', progress=30)
        report = native_engine.compile_project(project, output, date)
        digest = report['sha256']
        external = None
        if report['frames']:
            external = dict(file='SNOWBOOT.BIN', frames=report['frames'],
                            bytes=(report['frames']+1)*512, sha256=report['bootSha256'])
        candidate_path = output / 'candidate.bin'
        update_job(job_id, message='Testing playback modes, controls, menus, UAC and artwork', progress=45)
        env = dict(os.environ)
        env['PYTHONPATH'] = os.pathsep.join([str(ROOT / 'firmware/analysis/python-deps'), str(REPO)])
        run = subprocess.run([sys.executable, str(HERE / 'verify_candidate.py'), str(candidate_path), str(output / 'project.json')],
                             cwd=REPO, env=env, capture_output=True, text=True, timeout=180)
        log = f'SNOWYDAY CORE {VERSION} / C COMPILER\n' + run.stdout + run.stderr
        (output / 'TEST-RESULTS.txt').write_text(log, encoding='utf-8')
        if run.returncode:
            raise ValueError('Generated-image tests failed. No uploadable image was published.\n' + log[-3500:])
        update_job(job_id, message='Verifying readback, checksum and resource boundaries', progress=90)
        # verify_candidate independently reconstructed every byte and executed
        # the ARM behavior checks. Revalidate the exact files before promotion.
        native_engine.run('verify', candidate_path.resolve())
        candidate = Image(candidate_path.read_bytes())
        if (hashlib.sha256(candidate.d).hexdigest() != digest or candidate.date != date
                or (external and native_engine.file_hash(output/external['file']) != external['sha256'])):
            raise ValueError('Written-image verification failed')
        final = output / filename
        candidate_path.rename(final)
        manifest = dict(id=job_id, name=project['name'], sha256=digest, size=len(candidate.d),
                        projectHash=project_hash(project), updaterDate=date, created=datetime.now().astimezone().isoformat(),
                        crc=f'{candidate.crc_stored():08x}', features=project['features'], configuration=project.get('configuration'), assets=list(project['assets']),
                        validation='Generated-image structural checks and selected native ARM behavior tests passed; hardware unverified.')
        from firmware import STOCK_HASH
        manifest.update(filename=filename, sourceSha256=STOCK_HASH, uacLocation=uac_v3.location(project),
                        engine=f'snowyday-core {VERSION}', wideMenus=project.get('wideMenus', False),
                        gaplessPlayback=project['gaplessPlayback'], trimSilence=project['trimSilence'],
                        screensaver=project['screensaver'],
                        screensaverBrightness=project['screensaverBrightness'],
                        screensaverFrameCount=len(screensaver.frames_for(project)),
                        screensaverFps=project.get('animationFps',{}).get('screensaver',screensaver.DEFAULT_FPS),
                        powerSaving=project['powerSaving'],
                        autoRefresh=project['autoRefresh'],refreshSource=project['refreshSource'],
                        libraryScan='Buffered' if 'configuration' in project or project['features']['controls'] else 'Original', shuffle=bool(project.get('configuration') and project['configuration']['menus'][5]['enabled']))
        if DUAL_POWER_TEST:
            manifest['dualPowerTest'] = True
        else:
            manifest['powerPress'] = project.get('powerPress', DEFAULT['powerPress']) if project['features']['controls'] else 'ORIGINAL'
            manifest['powerDouble'] = project.get('powerDouble', DEFAULT['powerDouble']) if project['features']['controls'] else 'ORIGINAL'
            manifest['screenSoftlock'] = project.get('screenSoftlock', DEFAULT['screenSoftlock']) if project['features']['controls'] else 'ORIGINAL'
            manifest['shutdownControl'] = project.get('shutdownControl', DEFAULT['shutdownControl']) if project['features']['controls'] else 'ORIGINAL'
            if project['features']['controls'] and manifest['configuration']:
                from power_press import effective_bindings
                config = manifest['configuration']
                manifest['configuration'] = dict(config, bindings=effective_bindings(
                    config['bindings'], manifest['shutdownControl']['key'], 'SHUTDOWN'))
        if POWER_CONTROLS:
            manifest['powerControls'] = project['powerControls'] if project['features']['controls'] else 'ORIGINAL'
            if project['features']['controls'] and manifest['configuration']:
                from power_controls import effective
                config=manifest['configuration']
                manifest['configuration']=dict(config, bindings=effective(config['bindings'],project['powerControls']))
        if external:
            manifest['externalBoot'] = external
        (output / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        DATA.mkdir(parents=True,exist_ok=True)
        counter.parent.mkdir(parents=True,exist_ok=True)
        temporary_counter=counter.with_suffix(f'.{job_id}.tmp')
        temporary_counter.write_text(date,encoding='ascii')
        temporary_counter.replace(counter)
        message = 'DUAL POWER TEST · HOLD SELECT FOR 3 S' if DUAL_POWER_TEST else 'Firmware generated · tests passed'
        if POWER_CONTROLS:
            message = 'POWER CONTROLS · TESTS PASSED' if project['features']['controls'] else 'ORIGINAL CONTROLS · TESTS PASSED'
        update_job(job_id, status='ready', message=message, progress=100, manifest=manifest)
    except Exception as exc:
        update_job(job_id, status='failed', message=str(exc), progress=0)


def copy_verified(blob, target, backup_dir, digest, tag, filename=UPDATE_FILENAME):
    """Copy only a previously validated image; stage, flush, verify, then rename."""
    final = target / filename
    temporary = target / f'.snowyday-{tag}.tmp'
    if final.exists():
        if final.stat().st_size > (64 if filename == 'SNOWBOOT.BIN' else 32)*1024*1024:
            raise ValueError(f'The existing {filename} is unexpectedly large; inspect it before replacing.')
        backup = backup_dir / f'previous-device-image-{secrets.token_hex(4)}.IMG'
        if filename != UPDATE_FILENAME:
            backup = backup.with_name(f'previous-{secrets.token_hex(4)}-{filename}')
        shutil.copyfile(final, backup)
    native_engine.run('stage', temporary.absolute(), digest, len(blob), data=blob)
    try:
        os.replace(temporary, final)
    finally:
        temporary.unlink(missing_ok=True)


def verified_output(job_id, manifest, filename):
    """Only deliver the exact firmware and animation that passed this session's checks."""
    blob = (OUTPUT / job_id / filename).read_bytes()
    if filename == UPDATE_FILENAME:
        if hashlib.sha256(blob).hexdigest() != manifest['sha256']:
            raise ValueError('Generated image changed after validation. Generate again.')
        image = Image(blob)
        if image.crc_calc() != image.crc_stored() or not image.header_copy_ok():
            raise ValueError('Generated image changed after validation. Generate again.')
    elif filename == 'SNOWBOOT.BIN':
        external = manifest.get('externalBoot')
        if not external or hashlib.sha256(blob).hexdigest() != external['sha256']:
            raise ValueError('Animation changed after validation. Generate again.')
    return blob


def upload(job_id, volume_id, acknowledged, project):
    if acknowledged is not True:
        raise ValueError('Identify the ECHO NANO internal storage and remove its TF card before upload.')
    with UPLOAD_LOCK:
        with LOCK:
            job = copy.deepcopy(JOBS.get(job_id, {}))
        if job.get('status') != 'ready':
            raise ValueError('Generate and test the current project before uploading.')
        project = validate_project(project)
        require_shutdown(project)
        if job['manifest']['projectHash'] != project_hash(project):
            raise ValueError('Generate and test the current project before uploading.')
        volumes = usb_volumes()
        volume = next((v for v in volumes if v['id'] == volume_id), None)
        if not volume:
            raise ValueError('The selected USB storage disconnected or changed. Scan again.')
        filename = UPDATE_FILENAME
        blob = verified_output(job_id, job['manifest'], filename)
        external = job['manifest'].get('externalBoot')
        animation = verified_output(job_id, job['manifest'], 'SNOWBOOT.BIN') if external else b''
        if volume['free'] < len(blob) + len(animation) + 1024*1024:
            raise ValueError('Not enough free space on the selected player storage.')
        target = Path(volume['drive'] + '\\')
        if external:
            copy_verified(animation, target, OUTPUT/job_id, external['sha256'], job_id, 'SNOWBOOT.BIN')
        copy_verified(blob,target,OUTPUT/job_id,job['manifest']['sha256'],job_id,filename)
        if external:
            return dict(message='SNOWBOOT.BIN and NANOV300.IMG copied and verified. Safely eject, disconnect USB, and restart.')
        return dict(message='Copied and verified. Safely eject the player, disconnect USB, then restart to run its updater.')


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, value, status=200, content_type='application/json'):
        body = json.dumps(value).encode() if content_type == 'application/json' else value
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; frame-ancestors 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def trusted(self):
        expected = f'127.0.0.1:{self.server.server_port}'
        return self.headers.get('Host') == expected and self.headers.get('Origin', f'http://{expected}') == f'http://{expected}'

    def do_GET(self):
        if not self.trusted():
            return self.reply({'error': 'Local access only'}, 403)
        path = urlparse(self.path).path
        try:
            if path in ('/', '/index.html'):
                return self.reply(studio_page(), content_type='text/html; charset=utf-8')
            if path == '/api/session':
                return self.reply(dict(token=TOKEN))
            if path == '/api/state':
                return self.reply(dict(token=TOKEN, shuffleIcon=SHUFFLE_ICON, dualPowerTest=DUAL_POWER_TEST, powerControls=POWER_CONTROLS,
                    screensaverDefault=screensaver.default_frames(), project=saved_project(),
                    desktop=bool(os.environ.get('SNOWYDAY_DESKTOP')),
                    assets=[{k:v for k,v in a.items() if k not in ('offset','size')} for a in ASSETS]))
            if path.startswith('/api/assets/'):
                index = int(path.rsplit('/', 1)[1])
                if not 0 <= index < len(ASSETS):
                    raise ValueError('Unknown bitmap')
                return self.reply(dict(**ASSETS[index], pixels=pixels(IMAGE, ASSETS[index])))
            if path == '/api/devices':
                return self.reply(dict(devices=usb_volumes()))
            if path.startswith('/api/jobs/'):
                with LOCK:
                    job = copy.deepcopy(JOBS.get(path.rsplit('/',1)[1]))
                return self.reply(job if job else {'error':'Unknown build'}, 200 if job else 404)
            if path.startswith('/download/'):
                parts = path.strip('/').split('/')
                if len(parts) != 3 or parts[2] not in (UPDATE_FILENAME, 'SNOWBOOT.BIN', 'manifest.json', 'TEST-RESULTS.txt'):
                    raise ValueError('Unknown download')
                with LOCK:
                    job = JOBS.get(parts[1], {})
                    ready = job.get('status') == 'ready' and (parts[2] != 'SNOWBOOT.BIN' or bool(job['manifest'].get('externalBoot')))
                    if ready and parts[2].endswith('.IMG'):
                        ready = parts[2] == job['manifest'].get('filename', UPDATE_FILENAME)
                if not ready:
                    raise ValueError('Build is not ready')
                name=parts[2]
                return self.reply(verified_output(parts[1], job['manifest'], name), content_type='application/octet-stream')
            relative = 'index.html' if path == '/' else path.lstrip('/')
            file = (WEB / relative).resolve()
            if not file.is_relative_to(WEB) or not file.is_file():
                return self.reply({'error':'Not found'}, 404)
            return self.reply(file.read_bytes(), content_type=mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            self.reply({'error': str(exc)}, 400)

    def do_POST(self):
        if not self.trusted() or not secrets.compare_digest(self.headers.get('X-Snowyday-Token', ''), TOKEN):
            return self.reply({'error':'Invalid local session'}, 403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_BODY:
                raise ValueError('Request is empty or too large')
            data = json.loads(self.rfile.read(size))
            if not isinstance(data,dict):
                raise ValueError('Expected a JSON object')
            path = urlparse(self.path).path
            if path == '/api/build':
                project = validate_project(data)
                require_shutdown(project)
                with LOCK:
                    if any(j['status']=='building' for j in JOBS.values()):
                        return self.reply({'error':'A firmware build is already running'}, 409)
                    job_id = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3)
                    JOBS[job_id] = dict(id=job_id, status='building', message='Checking official firmware', progress=5)
                threading.Thread(target=build_job, args=(job_id,project), daemon=True).start()
                return self.reply({'id':job_id}, 202)
            if path == '/api/validate':
                return self.reply(validate_project(data))
            if path == '/api/project':
                return self.reply(save_project(data))
            if path == '/api/upload':
                return self.reply(upload(data.get('job'), data.get('volume'), data.get('acknowledged'), data.get('project')))
            if path == '/api/shutdown':
                with LOCK:
                    if any(j['status']=='building' for j in JOBS.values()):
                        return self.reply({'error':'Wait for the current build to finish before closing the companion.'},409)
                if UPLOAD_LOCK.locked():
                    return self.reply({'error':'Wait for the USB copy to finish before closing the companion.'},409)
                self.reply({'message':'Local companion stopped'})
                threading.Thread(target=self.server.shutdown,daemon=True).start()
                return
            self.reply({'error':'Unknown action'}, 404)
        except (ValueError, OSError, TypeError, subprocess.TimeoutExpired) as exc:
            self.reply({'error':str(exc)}, 400)


def main():
    global IMAGE, ASSETS
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    IMAGE = stock_image()
    ASSETS = asset_table(IMAGE)
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    except OSError:
        # Reopening the launcher should reuse this local companion, keeping the
        # same origin so browser autosave survives launches.
        from urllib.request import urlopen
        url = f'http://127.0.0.1:{args.port}'
        with urlopen(url+'/api/state', timeout=3) as response:
            state = json.load(response)
        if len(state.get('assets', [])) != 245 or state.get('project', {}).get('schema') != 1:
            raise RuntimeError('Port is occupied by another application')
        if not args.no_browser:
            webbrowser.open(url)
        return
    url = f'http://127.0.0.1:{server.server_port}'
    print(f'SNOWYDAY {url}', flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
