"""Verify bundled Python, native assemblers/emulator and a complete generated candidate."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
from firmware import DEFAULT, DEFAULT_BINDINGS, compose, audit, stock_image, asset_table, pixels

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
configured['configuration']['menus'][4]['features'][2]=False
configured['configuration']['bindings']['select']['playback']['hold']='NONE'
configured['intro']={'replace':True,'skip':True,'key':'SELECT','knob':True,'frames':['1'*4096,'01'*2048]}
configured['animationFps']={'boot':1,'shutdown':60}
configured['shutdownFrames']=['01'*2048,'0011'*1024,'1'*4096]
projects.append(configured)
for project in projects:
    stock,image,changes,_,_=compose(project)
    image.set_date('20261206');image.finalize();audit(stock,image,changes)
    with tempfile.TemporaryDirectory(dir=os.environ.get('SNOWYDAY_DATA_DIR') if Path(os.environ.get('SNOWYDAY_DATA_DIR','')).is_dir() else None) as directory:
        root=Path(directory)
        (root/'candidate.bin').write_bytes(image.d)
        (root/'project.json').write_text(json.dumps(project))
        run=subprocess.run([sys.executable,str(Path(__file__).with_name('verify_candidate.py')),str(root/'candidate.bin'),str(root/'project.json')],capture_output=True,text=True)
        print(run.stdout,flush=True);print(run.stderr,flush=True)
        if run.returncode:sys.exit(run.returncode)
print('PASS: standalone runtime, official firmware, native dependencies, default and configured firmware execution tests.',flush=True)
