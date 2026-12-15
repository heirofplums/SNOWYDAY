"""Verify bundled Python, native assemblers/emulator and a complete generated candidate."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
from firmware import DEFAULT, DEFAULT_BINDINGS, compose, audit, stock_image, asset_table, pixels, streams_boot

print('Bundled interpreter:',sys.executable,flush=True)
project=json.loads(json.dumps(DEFAULT))
original=stock_image()
for row in asset_table(original):
    if row['id'] in (1,239,240,241,242,243,244):
        bits=pixels(original,row)
        project['assets'][str(row['id'])]=('1' if bits[0]=='0' else '0')+bits[1:]
projects=[project]
configured=json.loads(json.dumps(project))
configured['configuration']={'order':[4,0,2,1,3], 'bindings':json.loads(json.dumps(DEFAULT_BINDINGS)),
    'menus':[{'enabled':True,'features':[True]*n} for n in (2,8,8,6,9)]}
configured['configuration']['menus'][0]['features'][0]=False
configured['configuration']['menus'][1]['features'][4]=False
configured['uacInSettings']=True
configured['configuration']['menus'][4]['features'][2]=True
configured['configuration']['bindings']['select']['playback']['double']='ADD TO FAVORITE'
configured['configuration']['bindings']['select']['playback']['hold']='NONE'
configured['intro']={'replace':True,'skip':True,'key':'SELECT','knob':True,'frames':['1'*4096,'01'*2048]}
configured['animationFps']={'boot':1,'shutdown':60}
configured['shutdownFrames']=['01'*2048,'0011'*1024,'1'*4096]
projects.append(configured)
long_intro = json.loads(json.dumps(configured))
long_intro['intro']['frames'] = [format(i,'013b')+'0'*4083 for i in range(6702)]
projects.append(long_intro)
for project in projects:
    stock,image,changes,_,_=compose(project)
    if streams_boot(changes) != (project is long_intro):
        raise RuntimeError('Expected automatic streaming only for the large timeline')
    image.set_date('20261206');image.finalize();audit(stock,image,changes)
    with tempfile.TemporaryDirectory(dir=os.environ.get('SNOWYDAY_DATA_DIR') if Path(os.environ.get('SNOWYDAY_DATA_DIR','')).is_dir() else None) as directory:
        root=Path(directory)
        (root/'candidate.bin').write_bytes(image.d)
        (root/'project.json').write_text(json.dumps(project))
        if streams_boot(changes):
            import external_boot
            meta=external_boot.write_animation(project, root / external_boot.NAME)
            if meta['frames']!=6702 or meta['bytes']!=6703*512:
                raise RuntimeError('Incorrect SNOWBOOT.BIN length')
        run=subprocess.run([sys.executable,str(Path(__file__).with_name('verify_candidate.py')),str(root/'candidate.bin'),str(root/'project.json')],capture_output=True,text=True)
        print(run.stdout,flush=True);print(run.stderr,flush=True)
        if run.returncode:sys.exit(run.returncode)
        if project is long_intro:
            if 'test_sidecar_matches_every_project_pixel' not in run.stderr or 'test_full_animation_from_internal_storage_to_display' not in run.stderr:
                raise RuntimeError('Missing long boot execution checks')
            print('PASS: 6702 boot frames verified with independent shutdown artwork.',flush=True)
print('PASS: standalone runtime, official firmware, native dependencies, default and configured firmware execution tests.',flush=True)
