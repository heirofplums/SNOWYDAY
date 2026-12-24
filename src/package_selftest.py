"""Verify bundled Python, native assemblers/emulator and a complete generated candidate."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
from firmware import DEFAULT, DEFAULT_BINDINGS, validate_project, stock_image, asset_table, pixels
import native_engine
from build_variant import DUAL_POWER_TEST, POWER_CONTROLS

print('Bundled interpreter:',sys.executable,flush=True)
project=json.loads(json.dumps(DEFAULT))
original=stock_image()
for row in asset_table(original):
    if row['id'] in (1,239,240,241,242,243,244):
        bits=pixels(original,row)
        project['assets'][str(row['id'])]=('1' if bits[0]=='0' else '0')+bits[1:]
projects=[project]
configured=json.loads(json.dumps(project))
configured['configuration']={'order':[4,5,0,2,1,3], 'home':5, 'bindings':json.loads(json.dumps(DEFAULT_BINDINGS)),
    'menus':[{'enabled':True,'features':[True]*n} for n in (2,10,10,6,9,0)]}
configured['configuration']['menus'][0]['features'][0]=False
configured['features']['memory']=False
configured['configuration']['menus'][1]['features'][4]=False
configured['uacInSettings']=True
configured['gaplessPlayback']=True
configured['trimSilence']=True
configured['autoRefresh']=True
configured['wideMenus']=True
configured['screensaver']=True
configured['screensaverBrightness']=4
configured['shuffleIcon']='0011'*80
configured['powerSaving']=dict(idleSleep=True,decoderClocks=True,wheelPolling=True)
configured['configuration']['menus'][4]['features'][2]=True
configured['configuration']['bindings']['select']['playback']['double']='ADD TO FAVORITE'
configured['configuration']['bindings']['select']['playback']['hold']='NONE'
if not DUAL_POWER_TEST:
    configured['screenSoftlock'] = dict(mode='selected', volume=True, playPause=True, tracks=False)
    configured['powerPress'] = dict(menu='SELECT', playback='PLAY / PAUSE',
                                    scroll='SELECT', confirm='CONFIRM')
    configured['powerDouble'] = dict(menu='NONE', playback='BACK', scroll='BACK', confirm='BACK')
    configured['shutdownControl'] = dict(key='select', safeguard=True,
        hold=dict(menu='BACK', playback='NEXT TRACK', scroll='SELECT', confirm='SCREEN ON / OFF'))
    configured['configuration']['bindings']['select']['playback']['press']='SCREEN ON / OFF'
    configured['configuration']['bindings']['rocker']['playback']['up_hold']='SCREEN ON / OFF'
    configured['configuration']['bindings']['rocker']['scroll']['down_double']='SCREEN ON / OFF'
if POWER_CONTROLS:
    from firmware import validate_project
    power=validate_project(configured)['powerControls']
    power['key']='left'
    power['screen']=['select.playback.press','rocker.menu.up_hold']
    power['bindings']['playback']=dict(press='PLAY / PAUSE',double='NEXT TRACK',hold='BACK')
    configured['powerControls']=power
configured['intro']={'replace':True,'skip':True,'key':'SELECT','knob':True,'frames':['1'*4096,'01'*2048]}
configured['animationFps']={'boot':1,'shutdown':60}
configured['shutdownFrames']=['01'*2048,'0011'*1024,'1'*4096]
projects.append(configured)
long_intro = json.loads(json.dumps(configured))
if not DUAL_POWER_TEST:
    long_intro['screenSoftlock']['mode']='wake'
    long_intro['shutdownControl'].update(key='right', safeguard=False)
    long_intro['shutdownControl']['hold']['playback']='BACK'
    long_intro['powerDouble'].update(menu='SCREEN ON / OFF', playback='REPEAT MODE')
if POWER_CONTROLS:
    long_intro['powerControls']['key']='right'
    long_intro['powerControls']['bindings']['playback']=dict(press='ADD TO FAVORITE',double='NONE',hold='SCREEN ON / OFF')
long_intro['intro']['frames'] = [format(i,'013b')+'0'*4083 for i in range(6702)]
long_intro['screensaverFrames'] = ['10'*2048,'11'*2048,'01'*2048]
long_intro['animationFps']['screensaver'] = 15
projects.append(long_intro)
for project in projects:
    with tempfile.TemporaryDirectory(dir=os.environ.get('SNOWYDAY_DATA_DIR') if Path(os.environ.get('SNOWYDAY_DATA_DIR','')).is_dir() else None) as directory:
        root=Path(directory)
        report=native_engine.compile_project(validate_project(project),root,'20261206')
        native_engine.run('verify',root/'candidate.bin')
        if bool(report['frames']) != (project is long_intro):
            raise RuntimeError('Expected automatic streaming only for the large timeline')
        (root/'project.json').write_text(json.dumps(project))
        if report['frames']:
            if report['frames']!=6702 or (root/'SNOWBOOT.BIN').stat().st_size!=6703*512:
                raise RuntimeError('Incorrect SNOWBOOT.BIN length')
        run=subprocess.run([sys.executable,str(Path(__file__).with_name('verify_candidate.py')),str(root/'candidate.bin'),str(root/'project.json')],capture_output=True,text=True)
        print(run.stdout,flush=True);print(run.stderr,flush=True)
        if run.returncode:sys.exit(run.returncode)
        if project.get('wideMenus') and 'PASS: wide scrolling menus' not in run.stdout:
            raise RuntimeError('Missing Wide Menus checks')
        if project.get('autoRefresh') and 'PASS: USB storage refresh' not in run.stdout:
            raise RuntimeError('Missing USB disconnect and library refresh checks')
        if project['features']['controls'] and 'test_repeat_icon_preserves_scrolling_title' not in run.stderr:
            raise RuntimeError('Missing repeat mode and title scrolling checks')
        if not DUAL_POWER_TEST and 'test_power_tap_wake_and_native_shutdown' not in run.stderr:
            raise RuntimeError('Missing power button execution checks')
        if not DUAL_POWER_TEST and 'test_assigned_screen_buttons_sleep_and_wake_once' not in run.stderr:
            raise RuntimeError('Missing screen button execution checks')
        if not DUAL_POWER_TEST and project['screenSoftlock']['mode'] != 'standard':
            if 'test_screen_softlock_dark_inputs' not in run.stderr:
                raise RuntimeError('Missing Screen Softlock input checks')
            if project is configured and 'PASS: Screen Softlock volume popup' not in run.stdout:
                raise RuntimeError('Missing Screen Softlock volume overlay checks')
        if not DUAL_POWER_TEST and project['shutdownControl']['key'] != 'knob' and 'PASS: assigned shutdown button' not in run.stdout:
            raise RuntimeError('Missing shutdown assignment checks')
        if DUAL_POWER_TEST and not ('PASS: dual power shutdown' in run.stdout and
                                    'PASS: V3 battery startup hold' in run.stdout):
            raise RuntimeError('Missing dual power execution checks')
        if project.get('screensaver') and 'screensaver' not in run.stdout.lower():
            raise RuntimeError('Missing screensaver execution checks')
        if project is long_intro:
            if 'test_sidecar_matches_every_project_pixel' not in run.stderr or 'test_full_animation_from_internal_storage_to_display' not in run.stderr:
                raise RuntimeError('Missing long boot execution checks')
            print('PASS: 6702 boot frames verified with independent shutdown artwork.',flush=True)
print('PASS: standalone runtime, official firmware, native dependencies, default and configured firmware execution tests.',flush=True)
