"""Compare the native schema and wire protocol against the original project reader.

Build the host probe from tests/project_probe.c, core/project.c, core/art.c
and core/vendor/cJSON.c with -Icore -DCJSON_NESTING_LIMIT=64.
Run python tests/project_compare.py .build/project_probe.exe [projects].
"""
from pathlib import Path
from copy import deepcopy
import io, itertools, json, re, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'src'))
import firmware, native_engine, screensaver

def ui_scenarios():
    """Cross-check real editor choices, including saved but disabled controls."""
    app=(root/'src/web/app.js').read_text(encoding='utf-8')
    def declaration(name):
        return json.loads(re.search(rf'^const {name}=(.*);$',app,re.M)[1])
    assert declaration('defaultBindings')==firmware.DEFAULT_BINDINGS
    choices=declaration('behaviorOptions')
    assert set(choices)==firmware.BEHAVIOR_OPTIONS
    assert set(choices)|{'SCREEN ON / OFF','ADD TO FAVORITE'}==set(native_engine.WIRE)
    d=firmware.DEFAULT
    base=dict(menus=[dict(features=[True]*n,enabled=True) for n in (2,10,10,7,9,0)],
              bindings=firmware.DEFAULT_BINDINGS,home=5,order=[5,4,3,2,1,0])

    for i,action in enumerate(native_engine.WIRE):
        c=deepcopy(base)
        for control,env in c['bindings'].items():
            for name,row in env.items():
                if (control=='knob' and action=='SCREEN ON / OFF') or (name!='playback' and action=='ADD TO FAVORITE'):continue
                for k in row:row[k]=action
        yield 'gesture '+action,dict(d,configuration=c,gaplessPlayback=bool(i%2),wideMenus=bool(i%3),uacInSettings=bool(i%4))
        for gesture in ('powerPress','powerDouble','hold'):
            row=dict.fromkeys(d['powerPress'],action)
            if action=='ADD TO FAVORITE':
                row=dict(d['powerDouble'],playback=action)
            update={gesture:row} if gesture!='hold' else {'shutdownControl':dict(key='left',safeguard=True,hold=row)}
            yield f'{gesture} {action}',dict(d,**update)

    # Reopening a disabled feature retains personal settings and artwork.
    # Only enabled functions should appear in the corresponding firmware rows.
    for i,(custom,charging,gapless,saver,shuffle,trim) in enumerate(itertools.product([False,True],repeat=6)):
        p=deepcopy(d)
        c=deepcopy(base)
        c['home']=5 if shuffle else 0
        c['menus'][5]['enabled']=shuffle
        for m in (3,4):
            c['menus'][m]['enabled']=False
            c['menus'][m]['features']=[j==i%5 for j in range(len(c['menus'][m]['features']))]
        p.update(configuration=c,uacInSettings=charging,gaplessPlayback=gapless,trimSilence=trim,
                 screensaver=saver,screensaverFrames=['0'*4096,'1'*4096],screensaverBrightness=i%5+1,
                 screenSoftlock=dict(mode='selected' if i%2 else 'wake',volume=True,playPause=False,tracks=True),
                 shutdownControl=dict(d['shutdownControl'],key='right',safeguard=False),
                 powerSaving=dict(decoderClocks=charging,idleSleep=gapless,wheelPolling=saver),
                 wideMenus=bool(i%3), autoRefresh=bool(i%4), refreshSource='flash' if i%3 else 'tf')
        p['features'].update(controls=custom,memory=False,volumeDirection=custom,hideFavorites=custom)
        yield 'switches '+str(i),p

    for i in range(6):
        c=deepcopy(base)
        c['home']=i
        c['menus'][i]['enabled']=False
        yield 'hidden home '+str(i),dict(d,configuration=c)
        c['menus'][i]['enabled']=True
        yield 'home '+str(i),dict(d,configuration=c)
    for invalid in ('knob','rocker'):
        c=deepcopy(base)
        if invalid=='knob': c['bindings'][invalid]['playback']['clockwise']='SCREEN ON / OFF'
        else: c['bindings'][invalid]['scroll']['up_press']='ADD TO FAVORITE'
        yield 'bad gesture '+invalid,dict(d,configuration=c)

def scenarios(projects):
    d = firmware.DEFAULT
    yield 'default', d
    yield 'unicode', dict(d, name=' \u3000' + '\u2603'*80 + '\xa0 ')
    yield 'saver', dict(d, screensaver=True)
    yield 'empty saver', dict(d, screensaver=True, screensaverFrames=[])
    yield 'no intro', dict(d, intro={}, shutdownFrames=[])
    yield 'rates', dict(d, animationFps={'boot':16,'shutdown':8,'screensaver':15.125},intro={'key':'VOLUME','skip':True,'knob':True})
    yield 'flags', dict(d, powerSaving={'idleSleep':True},screenSoftlock={'mode':'wake','tracks':True,'playPause':False,'volume':False})
    yield 'preset', dict(d,animationPresets={'boot':dict(effect='Zoom in',frames=210)})
    for key,value in [('name',''),('name','A'*81),('accent','zz'),('features',{}),('powerDouble',{'menu':'PLAY / PAUSE'}),
                   ('intro',{'bad':[]}), ('intro',{'frames':['x'*4096]}), ('firmwareBase','v4'), ('assets',{'245':'1'}),('assets',{'01':'0'*4096}),
                   ('powerSaving',{'decoderClocks':1}), ('autoRefresh',1), ('screenSoftlock',{}), ('shutdownControl',{'key':'none'}),('screensaverFrames',None),
                   ('animationFps',{'boot':1000}),('animationPresets',{'shutdown':{'effect':'Fade in','frames':121}})]:
        yield 'invalid '+key,dict(d,**{key:value})
    for key in ['none','knob','select','left','right']:
        for safeguard in [True,False]:
            yield 'shutdown '+key,dict(d,shutdownControl=dict(d['shutdownControl'],key=key,safeguard=safeguard))
    legacy=deepcopy(d)
    del legacy['uacInSettings']
    legacy.update(assets={'16':'0'*100,'134':'1'*100},configuration=dict(
        menus=[dict(features=[True]*n,enabled=True) for n in (2,8,8,6,9)],
        bindings={k:firmware.DEFAULT_BINDINGS['select'][k] for k in ['menu','playback']}))
    yield 'legacy',legacy
    # A project from before the newer function controls existed.
    early={key:legacy[key] for key in ('schema','name','features','assets','accent','configuration')}
    yield 'pre-V3',early
    yield 'V3 without linked flags',dict(early,firmwareBase='v3',assets={})
    yield 'full artwork inventory',dict(d,assets={str(a['id']):'1'*(a['width']*a['height'])
                                                  for a in firmware.asset_table(firmware.stock_image())})
    yield 'failed controls after frame validation',dict(d,intro=dict(frames=['1'*4096]),
        shutdownFrames=['0'*4096],screensaverFrames=['10'*2048],shutdownControl={'key':'none'})
    yield from ui_scenarios()
    for f in sorted(projects.glob('*.snowyday')):
        yield f.name,json.loads(f.read_bytes())

def run(exe,projects):
    stock=firmware.stock_image()
    with tempfile.TemporaryDirectory(dir=root/'.build') as temp:
        folder=Path(temp)
        def read(name):return json.loads((folder/name).read_bytes())
        with subprocess.Popen([exe,firmware.STOCK.resolve()],cwd=folder,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
            assert proc.stdout.readline().strip()==b'ready'
            assert read('default.json')==firmware.DEFAULT
            assert read('saver.json')==list(screensaver.default_frames())
            assert read('assets.json')==[dict(row,pixels=firmware.pixels(stock,row)) for row in firmware.asset_table(stock)]
            print('PASS: defaults, 84 screensaver frames, 245 descriptors and bitmaps',flush=True)
            proc.stdin.write(b'L');proc.stdin.flush()
            assert proc.stdout.readline().strip()==b'limits'
            print('PASS: 65,295 boot/shutdown positions with a separate disabled saver at its own limit',flush=True)
            count=0
            for name,data in scenarios(projects):
                (folder/'in.json').write_text(json.dumps(data),encoding='utf8')
                try:normal=firmware.validate_project(data)
                except ValueError:normal=None
                if normal:
                    out=io.BytesIO()
                    try:native_engine.write_request(normal,out)
                    except ValueError:out=None
                for op in (b'x',b't'):
                    proc.stdin.write(op);proc.stdin.flush()
                    result=proc.stdout.readline().strip()
                    if not normal:
                        assert result==b'invalid',(name,op,result)
                        continue
                    assert result==(b'ok' if out else b'unassigned'),(name,op,result)
                    received=read('out.json')
                    assert received==normal,(name,op,[k for k in received if normal.get(k)!=received[k]])
                    if out: assert (folder/'out.sdc').read_bytes()==out.getvalue(),(name,op)
                count+=1
                if name.endswith('.snowyday'): print('PASS',name,flush=True)
            print('PASS:', count,'projects and validation cases through both native readers',flush=True)
            proc.stdin.close()
            assert proc.wait(timeout=5)==0

if __name__=='__main__':
    projects=root/'projects'
    run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]) if len(sys.argv)>2 else projects)
