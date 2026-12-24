"""Run with an extracted SNOWYDAY runtime's python.exe. No device access."""
import json
import os
from pathlib import Path
import struct
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
projects = Path(os.environ.get('SNOWYDAY_TEST_PROJECTS', root / 'projects'))
out = Path(tempfile.mkdtemp(prefix='long-projects-',dir=root/'.build'))
for key in ('SNOWYDAY_DATA_DIR','SNOWYDAY_BASE_DATA_DIR','SNOWYDAY_OUTPUT_DIR'):
    os.environ[key] = str(out)
import firmware
import screensaver
import server

print('Runtime', firmware.__file__, '\nOutput', out, flush=True)
for name,boot,shutdown in (('Boot-6528-previous',6528,60), ('Boot-6702',6702,30)):
    source = projects/(name+'.snowyday')
    project = firmware.validate_project(json.loads(source.read_bytes()))
    if '--wide' in sys.argv:
        project['wideMenus'] = True
    if '--screensaver' in sys.argv:
        project['screensaver'] = True
        project.pop('screensaverFrames', None)
    if '--gapless' in sys.argv:
        project = firmware.validate_project(dict(project, gaplessPlayback=True, trimSilence=True))
    saver = screensaver.frames_for(project)
    assert len(project['intro']['frames']) == boot and len(project['shutdownFrames']) == shutdown
    server.JOBS[name] = {'id':name}
    server.build_job(name,project)
    job = server.JOBS[name]
    if job['status'] != 'ready':
        raise RuntimeError(job['message'])
    folder = out/name
    log = (folder/'TEST-RESULTS.txt').read_text()
    assert job['manifest']['engine'] == 'snowyday-core 2.0.0'
    if '--wide' in sys.argv:
        assert job['manifest']['wideMenus'] and 'PASS: wide scrolling menus' in log
    if '--gapless' in sys.argv:
        assert 'same-file CUE, FLAC sample count, MP3 timing' in log
    for check in ('test_sidecar_matches_every_project_pixel','test_full_animation_from_internal_storage_to_display',
                  'test_shutdown_frames_on_each_poweroff_path','test_refresh_overlay_and_full_title_sort'):
        assert any(line.startswith(check) and line.endswith('ok') for line in log.splitlines()), check
    assert job['manifest']['externalBoot']['frames'] == boot
    assert (folder/'SNOWBOOT.BIN').stat().st_size == 512*(1+boot)
    image = firmware.Image((folder/'NANOV300.IMG').read_bytes())
    base = next(s for s in image.sections if s['name']=='images')['offset']
    assert job['manifest']['screensaverFrameCount'] == len(saver)
    assert image.u32(base+16) == 240+shutdown+len(saver)
    for i,bits in enumerate([*project['shutdownFrames'], *saver]):
        w,h,meta,n,addr = struct.unpack_from('<HHIII',image.d,base+32+16*(240+i))
        assert (w,h,meta,n)==(128,32,0,512)
        raw = image.d[base+addr:base+addr+n]
        # Reconstruct every LCD pixel in display order without invoking the encoder.
        decoded = ''.join('0' if raw[x*4+y//8] & (1<<(y%8)) else '1' for y in range(h) for x in range(w))
        assert decoded==bits, (name,i)
    print('PASS',name,boot,'boot +',shutdown,'shutdown +',len(saver),'screensaver',project['animationFps'],flush=True)
