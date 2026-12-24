"""Small, explicit firmware adapter. No UI code, USB access, or device writes."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = Path(os.environ.get('SNOWYDAY_FIRMWARE_TOOLS') or ROOT / 'nanitecfw-main').resolve()
sys.path[:0] = [str(REPO / 'tools'), str(ROOT / 'firmware/analysis/python-deps')]
from rknano_fw import Image
from build_variant import DUAL_POWER_TEST, POWER_CONTROLS
import screensaver

STOCK = Path(os.environ.get('SNOWYDAY_V3_IMAGE') or os.environ.get('SNOWYDAY_STOCK_IMAGE') or ROOT / 'firmware/ECHO NANO V3.0.0/NANOV300.IMG')
STOCK_HASH = '5970e2653fc098c6e85601f1a5701140fe9c23c2e58a2d022af749c86e342780'
POWER_OPTIONS = ('decoderClocks','idleSleep','wheelPolling')
SHUTDOWN_KEYS = {'select': 0x40, 'left': 8, 'right': 4}
SHUFFLE_ICON = ''.join(
    '0' if c=='#' else '1'
    for row in (
        '....................',
        '....................',
        '...............#....',
        '...............##...',
        '...#####....######..',
        '...######..######...',
        '.......######..#....',
        '........####........',
        '.........##.........',
        '........####...#....',
        '.......######..##...',
        '...######..#######..',
        '...#####....#####...',
        '...............#....',
        '....................',
        '....................',
    ) for c in row)
DEFAULT = {
    'schema': 1, 'name': 'MY ECHO NANO', 'accent': '#dedede',
    'features': {'controls': True, 'memory': True, 'hideFavorites': True,
                 'volumeDirection': True, 'shortLabel': True},
    'assets': {}, 'uacInSettings': False, 'gaplessPlayback': False, 'trimSilence': False,
    'autoRefresh': False, 'wideMenus': False,
    'screenSoftlock': dict(mode='standard', volume=True, playPause=True, tracks=False),
    'powerPress': dict.fromkeys(('menu', 'playback', 'scroll', 'confirm'), 'SCREEN ON / OFF'),
    'powerDouble': dict.fromkeys(('menu', 'playback', 'scroll', 'confirm'), 'NONE'),
    'shutdownControl': dict(key='knob', safeguard=True,
                            hold=dict.fromkeys(('menu','playback','scroll','confirm'), 'NONE')),
    'screensaver': False, 'screensaverBrightness': screensaver.DEFAULT_BRIGHTNESS,
    'refreshSource': 'tf',
    'shuffleIcon': SHUFFLE_ICON, 'powerSaving':dict.fromkeys(POWER_OPTIONS,False),
}


DEFAULT_BINDINGS = {'select': {'menu': {'press': 'SELECT', 'double': 'NONE', 'hold': 'BACK'}, 'playback': {'press': 'PLAY / PAUSE', 'double': 'REPEAT MODE', 'hold': 'BACK'}, 'scroll': {'press': 'SELECT', 'double': 'NONE', 'hold': 'BACK'}, 'confirm': {'press': 'CONFIRM', 'double': 'NONE', 'hold': 'BACK'}}, 'knob': {'menu': {'counterclockwise': 'DEFAULT', 'clockwise': 'DEFAULT'}, 'playback': {'counterclockwise': 'PREVIOUS TRACK', 'clockwise': 'NEXT TRACK'}, 'scroll': {'counterclockwise': 'DEFAULT', 'clockwise': 'DEFAULT'}, 'confirm': {'counterclockwise': 'DEFAULT', 'clockwise': 'DEFAULT'}}, 'rocker': {'menu': {'up_press': 'DEFAULT', 'up_double': 'NONE', 'up_hold': 'DEFAULT', 'down_press': 'DEFAULT', 'down_double': 'NONE', 'down_hold': 'DEFAULT'}, 'playback': {'up_press': 'VOLUME +', 'up_double': 'NONE', 'up_hold': 'VOLUME +', 'down_press': 'VOLUME −', 'down_double': 'ADD TO FAVORITE', 'down_hold': 'VOLUME −'}, 'scroll': {'up_press': 'DEFAULT', 'up_double': 'NONE', 'up_hold': 'DEFAULT', 'down_press': 'DEFAULT', 'down_double': 'NONE', 'down_hold': 'DEFAULT'}, 'confirm': {'up_press': 'DEFAULT', 'up_double': 'NONE', 'up_hold': 'DEFAULT', 'down_press': 'DEFAULT', 'down_double': 'NONE', 'down_hold': 'DEFAULT'}}}
BEHAVIOR_OPTIONS = {'INCREASE', 'NONE', 'SELECT', 'DECREASE', 'PLAY / PAUSE', 'DEFAULT', 'NEXT ITEM', 'CONFIRM', 'BACK', 'PREVIOUS TRACK', 'NEXT TRACK', 'PREVIOUS OPTION', 'VOLUME −', 'VOLUME +', 'PREVIOUS ITEM', 'REPEAT MODE', 'NEXT OPTION'}

def stock_image():
    blob = STOCK.read_bytes()
    if hashlib.sha256(blob).hexdigest() != STOCK_HASH:
        raise ValueError('The official V3.0.0 source does not match the verified image.')
    return Image(blob)


def asset_table(image):
    sec = next(s for s in image.sections if s['name'] == 'images')
    base = sec['offset']
    if image.d[base:base+16] != b'ROCK26IMAGERES  ':
        raise ValueError('Unknown image resource format')
    count, = struct.unpack_from('<I', image.d, base+16)
    if count < 240 or 32+16*count > sec['length']:
        raise ValueError('Unexpected image inventory')
    rows = []
    for i in range(240):
        w, h, meta, size, off = struct.unpack_from('<HHIII', image.d, base+32+i*16)
        if size != w*h*2 or off+size > sec['length'] or off < 32+16*count:
            raise ValueError(f'Invalid image bounds: {i}')
        name = {0: 'SNOWSKY wordmark', 1: 'Shutdown · SEE YOU!'}.get(i, f'Bitmap {i:03d}')
        if i >= 204:
            name = f'Boot frame {i-203:02d}'
        elif 167 <= i <= 203:
            name = f'Heart sequence {i-166:02d}'
        rows.append(dict(id=i, width=w, height=h, offset=base+off, size=size, name=name))
    # Main carousel: module 21 reads this five-pointer table and draws 20x16
    # page-packed icons (0307b600 / 03050868 / 030507d2). One byte per column
    # in each eight-row page, least significant bit at the top. Set bit = lit.
    names = ['File Browser', 'Media Library', 'Music Playback', 'Music Settings', 'System Settings']
    from configuration import ICON_ADDRESSES
    pointers = struct.unpack_from('<5I', image.d, image.region(0, 0x03004164)[0])
    if any(pointer not in ICON_ADDRESSES for pointer in pointers):
        raise ValueError('Unknown main-menu icon table')
    for i, (address, name) in enumerate(zip(ICON_ADDRESSES, names)):
        rows.append(dict(id=240+i, width=20, height=16, offset=image.region(0,address)[0],
                         size=40, name=name, format='page1', category='menu'))
    return rows


def pixels(image, row):
    """Project polarity: 0 is white; 1 is black. Existing binary edits stay valid.

    The boot path uses 03067c78, where every word except FFFF lights the LCD.
    The other native blitter at 03052204 tests zero instead; its binary artwork
    has the same result. Preserve original nonbinary words unless edited.
    """
    if row.get('format') == 'page1':
        raw = image.d[row['offset']:row['offset']+row['size']]
        return ''.join('0' if raw[(y//8)*20+x] & (1 << (y%8)) else '1'
                       for y in range(16) for x in range(20))
    values = struct.unpack_from(f"<{row['width']*row['height']}H", image.d, row['offset'])
    return ''.join('1' if v == 0xffff else '0' for v in values)


def validate_project(value):
    if not isinstance(value, dict) or value.get('schema') != 1:
        raise ValueError('This is not a SNOWYDAY version 1 project.')
    name = value.get('name', '')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise ValueError('Project name must contain 1–80 characters.')
    accent = value.get('accent', '')
    import re
    if not isinstance(accent, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', accent):
        raise ValueError('Invalid accent color')
    features = value.get('features')
    if not isinstance(features, dict) or set(features) != set(DEFAULT['features']):
        raise ValueError('Unknown or missing function options')
    if any(type(v) is not bool for v in features.values()):
        raise ValueError('Function options must be on or off')
    if not features['controls'] and any(features[k] for k in ('memory', 'hideFavorites', 'volumeDirection')):
        raise ValueError('Tab memory, Favorites removal and knob correction require the Custom control layout.')
    assets = value.get('assets', {})
    if not isinstance(assets, dict) or len(assets) > 245:
        raise ValueError('Invalid artwork collection')
    rows = asset_table(stock_image())
    assets = dict(assets)
    for key, data in assets.items():
        if not isinstance(key, str) or not key.isdigit() or str(int(key)) != key or not 0 <= int(key) < len(rows):
            raise ValueError('Unknown bitmap ID')
        row = rows[int(key)]
        # Two ten-pixel artwork slots grew by one row at either edge.
        if (key in ('16','134') and isinstance(data,str) and len(data)==100
                and 'uacInSettings' not in value and (row['width'],row['height'])==(10,12)):
            assets[key] = data = '1'*10 + data + '1'*10
        if not isinstance(data, str) or len(data) != row['width']*row['height'] or set(data)-{'0','1'}:
            raise ValueError(f'Bitmap {key} must keep its original pixel dimensions.')
    result=dict(schema=1, name=name.strip(), accent='#dedede', features=dict(features), assets=dict(assets))
    if value.get('firmwareBase','v3') not in ('v2','v3'):
        raise ValueError('Unknown project format')
    if type(value.get('uacInSettings', False)) is not bool:
        raise ValueError('UAC charging location must be on or off')
    result['uacInSettings'] = value.get('uacInSettings', False)
    if type(value.get('wideMenus', False)) is not bool:
        raise ValueError('Wide Menus must be on or off')
    result['wideMenus'] = value.get('wideMenus', False)
    if type(value.get('gaplessPlayback', False)) is not bool:
        raise ValueError('Gapless playback must be on or off')
    result['gaplessPlayback'] = value.get('gaplessPlayback', False)
    if type(value.get('trimSilence', False)) is not bool:
        raise ValueError('Trim silence must be on or off')
    result['trimSilence'] = value.get('trimSilence', False)
    if type(value.get('screensaver', False)) is not bool:
        raise ValueError('Screensaver must be on or off')
    result['screensaver'] = value.get('screensaver', False)
    brightness = value.get('screensaverBrightness', screensaver.DEFAULT_BRIGHTNESS)
    if type(brightness) is not int or not 1 <= brightness <= 5:
        raise ValueError('Screensaver brightness must be between 1 and 5.')
    result['screensaverBrightness'] = brightness
    softlock = value.get('screenSoftlock', DEFAULT['screenSoftlock'])
    if (not isinstance(softlock, dict) or set(softlock) != set(DEFAULT['screenSoftlock'])
            or softlock['mode'] not in ('standard', 'selected', 'wake')
            or any(type(softlock[k]) is not bool for k in ('volume', 'playPause', 'tracks'))):
        raise ValueError('Invalid Screen Softlock mode or action selection.')
    result['screenSoftlock'] = dict(softlock)
    if type(value.get('autoRefresh', False)) is not bool:
        raise ValueError('Auto refresh must be on or off')
    result['autoRefresh'] = value.get('autoRefresh', False)
    if value.get('refreshSource','tf') not in ('tf','flash'):
        raise ValueError('Choose TF card or internal storage for Auto Refresh')
    result['refreshSource'] = value.get('refreshSource','tf')
    power=value.get('powerSaving',{})
    if not isinstance(power,dict) or set(power)-set(POWER_OPTIONS) or any(type(v) is not bool for v in power.values()):
        raise ValueError('Invalid power saving options')
    result['powerSaving']={key:power.get(key,False) for key in POWER_OPTIONS}
    icon=value.get('shuffleIcon',SHUFFLE_ICON)
    if not isinstance(icon,str) or len(icon)!=320 or set(icon)-{'0','1'}:
        raise ValueError('Shuffle icon must be 20 by 16 pixels')
    result['shuffleIcon']=icon
    rates=value.get('animationFps',{})
    animations = {'boot','shutdown','screensaver'}
    if not isinstance(rates,dict) or set(rates)-animations or any(
        type(rate) not in (int,float) or not 1<=rate<=60 for rate in rates.values()
    ):
        raise ValueError('Animation frame rates must be between 1 and 60 FPS.')
    if rates:
        result['animationFps']=dict(rates)
    presets=value.get('animationPresets', {})
    if not isinstance(presets,dict) or set(presets)-animations:
        raise ValueError('Unknown animation preset.')
    for key,preset in presets.items():
        if not isinstance(preset,dict) or set(preset)!={'effect','frames'}:
            raise ValueError('Invalid animation preset.')
        if preset['effect'] not in ('Fade in','Fade out','Slide from left','Slide from right',
                                    'Slide from top','Slide from bottom','Wipe right','Wipe down','Zoom in'):
            raise ValueError('Unknown animation effect.')
        if type(preset['frames']) is not int or not 2<=preset['frames']<=(120 if key=='shutdown' else 65535-240):
            raise ValueError('Invalid animation preset frame count.')
    if presets:
        result['animationPresets']={key:dict(preset) for key,preset in presets.items()}
    intro=value.get('intro', {})
    if not isinstance(intro,dict) or set(intro)-{'skip','key','knob','frames','replace'}:
        raise ValueError('Invalid intro settings')
    skip=intro.get('skip',False)
    knob=intro.get('knob',False)
    key=intro.get('key','SELECT')
    frames=intro.get('frames',[])
    replace=intro.get('replace',False)
    if type(replace) is not bool or type(skip) is not bool or type(knob) is not bool or key not in ('SELECT','VOLUME'):
        raise ValueError('Invalid intro controls')
    if not isinstance(frames,list) or any(not isinstance(f,str) or len(f)!=4096 or set(f)-{'0','1'} for f in frames):
        raise ValueError('Invalid boot frames')
    if intro:
        result['intro']=dict(skip=skip,knob=knob,key=key,frames=list(frames),replace=replace)
    if 'shutdownFrames' in value:
        shutdown=value['shutdownFrames']
        if not isinstance(shutdown,list) or any(not isinstance(f,str) or len(f)!=4096 or set(f)-{'0','1'} for f in shutdown):
            raise ValueError('Invalid shutdown frames')
        result['shutdownFrames']=list(shutdown)
    if len(frames)+len(result.get('shutdownFrames',[]))>65535-240:
        raise ValueError('Animation frame directory exceeds the player format')
    if 'screensaverFrames' in value:
        saver = value['screensaverFrames']
        if (not isinstance(saver,list) or len(saver)>screensaver.MAX_FRAMES
                or any(not isinstance(f,str) or len(f)!=4096 or set(f)-{'0','1'} for f in saver)):
            raise ValueError('Invalid screensaver frames')
        result['screensaverFrames'] = list(saver)
    config=value.get('configuration')
    if config is not None:
        if not isinstance(config,dict) or not {'menus','bindings'}<=set(config) or set(config)-{'menus','bindings','order','home'}:
            raise ValueError('Invalid editor configuration')
        menus=config['menus']
        if not isinstance(menus,list) or len(menus) not in (5,6):
            raise ValueError('Invalid menus')
        order=config.get('order',list(range(len(menus))))
        if (not isinstance(order,list) or any(type(i) is not int for i in order)
                or sorted(order)!=list(range(len(menus)))):
            raise ValueError('Invalid menu order')
        for menu,counts in zip(menus,((2,),(8,10),(8,10),(6,7),(9,),(0,))):
            if (not isinstance(menu,dict) or set(menu)!={'enabled','features'}
                    or type(menu['enabled']) is not bool or not isinstance(menu['features'],list)
                    or len(menu['features']) not in counts or any(type(v) is not bool for v in menu['features'])):
                raise ValueError('Invalid menu selection')
        if not any(menu['enabled'] for menu in menus):
            raise ValueError('Keep at least one main menu enabled.')
        if 'home' in config:
            home = config['home']
            if type(home) is not int or home not in order or not menus[home]['enabled']:
                raise ValueError('Choose an enabled main menu as Home.')
            # Home seeds the startup cursor even when the user explicitly
            # re-enables remembering the last tab during a listening session.
        config=json.loads(json.dumps(config))
        config['order']=list(order)
        if len(menus)==5:
            config['menus'].append(dict(enabled=False,features=[]))
            config['order'].append(5)
        for library in config['menus'][1:3]:
            if len(library['features'])==8:
                library['features'].extend([library['features'][2],False])
        music = config['menus'][3]
        if len(music['features']) == 6:  # pre-gapless project
            music['features'].append(False)
        if 'gaplessPlayback' not in value:
            result['gaplessPlayback'] = music['enabled'] and music['features'][6]
        if result['gaplessPlayback']:
            music['enabled'] = True
        music['features'][6] = result['gaplessPlayback']
        system = config['menus'][4]
        # Keep the historic checkbox index stable in saved projects.
        if 'uacInSettings' not in value and value.get('firmwareBase') != 'v3':
            result['uacInSettings'] = system['enabled'] and system['features'][2]
        if result['uacInSettings'] or result['screensaver']:
            system['enabled'] = True
        system['features'][2] = result['uacInSettings']
        bindings=config['bindings']
        if isinstance(bindings,dict) and set(bindings)=={'menu','playback'}:
            old=bindings;bindings=json.loads(json.dumps(DEFAULT_BINDINGS))
            bindings['select'].update(old);config['bindings']=bindings
        if not isinstance(bindings,dict) or set(bindings)!=set(DEFAULT_BINDINGS):raise ValueError('Invalid control assignments')
        for control,environments in bindings.items():
            if not isinstance(environments,dict) or set(environments)!=set(DEFAULT_BINDINGS[control]):raise ValueError('Invalid environments')
            for name,env in environments.items():
                if not isinstance(env,dict) or set(env)!=set(DEFAULT_BINDINGS[control][name]):
                    raise ValueError('Invalid gesture assignments')
                options = BEHAVIOR_OPTIONS | {'ADD TO FAVORITE'} if name == 'playback' else BEHAVIOR_OPTIONS
                if control in ('select', 'rocker'):
                    options = options | {'SCREEN ON / OFF'}
                if any(not isinstance(v,str) or v not in options for v in env.values()):
                    raise ValueError('Invalid gesture assignments')
        result['configuration']=json.loads(json.dumps(config))
    press = value.get('powerPress', DEFAULT['powerPress'])
    if not isinstance(press, dict) or set(press) != set(DEFAULT['powerPress']):
        raise ValueError('Invalid power press environments')
    result['powerPress'] = {}
    for env, action in press.items():
        allowed = BEHAVIOR_OPTIONS | {'SCREEN ON / OFF'}
        if env == 'playback':
            allowed.add('ADD TO FAVORITE')
        if not isinstance(action, str) or action not in allowed:
            raise ValueError('Invalid power press action')
        result['powerPress'][env] = 'SCREEN ON / OFF' if action == 'DEFAULT' else action
    shutdown = value.get('shutdownControl', DEFAULT['shutdownControl'])
    if (not isinstance(shutdown, dict) or set(shutdown) != {'key', 'safeguard', 'hold'}
            or not isinstance(shutdown['key'], str)
            or shutdown['key'] not in ('knob', 'none', *SHUTDOWN_KEYS)
            or type(shutdown['safeguard']) is not bool
            or (not shutdown['safeguard'] and shutdown['key'] not in SHUTDOWN_KEYS)):
        raise ValueError('Invalid shutdown button or safeguard setting.')
    doubles = value.get('powerDouble', DEFAULT['powerDouble'])
    for label, actions in (('hold', shutdown['hold']), ('double press', doubles)):
        if not isinstance(actions, dict) or set(actions) != set(DEFAULT['powerPress']):
            raise ValueError(f'Invalid knob {label} environments.')
        for env, action in actions.items():
            allowed = (BEHAVIOR_OPTIONS - {'DEFAULT'}) | {'SCREEN ON / OFF'}
            if env == 'playback':
                allowed.add('ADD TO FAVORITE')
            if not isinstance(action, str) or action not in allowed:
                raise ValueError(f'Invalid knob {label} action.')
    result['shutdownControl'] = dict(shutdown, hold=dict(shutdown['hold']))
    result['powerDouble'] = dict(doubles)
    if POWER_CONTROLS:
        import power_controls
        result['powerControls']=power_controls.validate(value.get('powerControls'), DEFAULT_BINDINGS, BEHAVIOR_OPTIONS)
    return result


def require_shutdown(project):
    """Allow unfinished projects to be saved, but never compile an unassigned hold."""
    if not project['features']['controls']:
        return
    key = project['shutdownControl']['key']
    if key == 'knob':
        return
    if key not in SHUTDOWN_KEYS:
        raise ValueError('Assign a shutdown button in Buttons / Power before generating firmware.')
    if DUAL_POWER_TEST:
        raise ValueError('The experimental power profile cannot move the shutdown button.')


def project_hash(project):
    build_settings={key:value for key,value in project.items() if key!='animationPresets'}
    if DUAL_POWER_TEST:
        build_settings['dualPowerTest'] = True
    return hashlib.sha256(json.dumps(build_settings, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


MENU_PANELS = {240:(6,148), 241:(7,127), 242:(3,), 243:(4,131), 244:(5,130)}


def compiled_assets(project, stock):
    """Keep the native submenu panel's frame, replacing its separate icon copy.

    The panel bitmap stores its glyph as FFFF against zero, opposite to the
    packed carousel icon. The native display routine supplies the panel polarity.
    """
    result=dict(project['assets'])
    shutdown=project.get('shutdownFrames')
    if shutdown is not None and len(shutdown)<=1:
        # Let the stock power-off path display and hold still artwork.
        result['1']=shutdown[0] if shutdown else '1'*4096
    rows=asset_table(stock)
    for main,panels in MENU_PANELS.items():
        if str(main) not in result:continue
        bits=result[str(main)]
        for panel in panels:
            target=list(result.get(str(panel),pixels(stock,rows[panel])))
            width=rows[panel]['width']
            if (width,rows[panel]['height']) not in ((128,32),(30,32)):
                raise ValueError('Unexpected submenu panel geometry')
            # Clear the old glyph, including the wider System Settings symbol.
            # Preserve the panel outline, bottom decoration, and right-side content.
            for y in range(4,23):
                for x in range(3,27):target[y*width+x]='0'
            for y in range(16):
                for x in range(20):target[(y+6)*width+x+5]='1' if bits[y*20+x]=='0' else '0'
            result[str(panel)]=''.join(target)
    return result


def streams_boot(changes):
    return any(change['kind'] == 'external_boot_reader' for change in changes)


def compose(project):
    """Compile the entire project against one verified V3 image."""
    import uac_v3
    from configuration import apply_menus, apply_browser
    from library_v3 import install_scan, install_views
    from playback_v3 import install_playback_mode, install_power, install_shuffle
    from control_configuration import apply_controls, install_controls
    project = validate_project(project)
    require_shutdown(project)
    features = project['features']
    stock, image, changes = uac_v3.compose(project)
    callers, preprocess = [], []
    stock_library = 'configuration' not in project and not features['controls']
    if 'configuration' not in project:
        project['configuration'] = dict(order=list(range(6)), bindings=DEFAULT_BINDINGS,
            menus=[dict(enabled=bool(n), features=[True]*n) for n in (2,10,10,6,9,0)])
    project['configuration']['menus'][4]['features'][2] = project['uacInSettings']
    project['configuration']['menus'][3]['features'][6:] = [project['gaplessPlayback']]
    if project['gaplessPlayback'] or project['trimSilence']:
        from gapless_v3 import install
        install(image, changes, project['gaplessPlayback'], project['trimSilence'])
    if features['controls']:
        callers, preprocess = install_controls(stock, image, project, changes)
    apply_menus(stock, image, project, changes)
    if not stock_library:
        install_scan(image, changes)
        install_views(image, project, changes)
        install_playback_mode(image, changes)
    if project['autoRefresh']:
        from library_v3 import install_auto_refresh
        install_auto_refresh(image, changes, project['refreshSource'])
    install_power(image, project, changes)
    apply_browser(stock, image, project, changes)
    apply_controls(stock, image, project, changes, callers, power=project.get('powerControls'),
                   press=None if DUAL_POWER_TEST else project['powerPress'])
    if not stock_library or project['autoRefresh']:
        from notice_v3 import install as install_notice_dismissal
        install_notice_dismissal(image, changes)
    install_shuffle(image, project, changes)
    if project['wideMenus']:
        import menu_layout
        menu_layout.install(image, changes)
    if features['shortLabel']:
        found = []
        for sid in range(430):
            off = image.lang_text(2, sid)
            text = bytes(image.d[off:off+200]).decode('utf-16-le').split('\0')[0]
            if text == 'Screen Always On':
                found.append(sid)
        if len(found) != 1:
            raise ValueError('Expected one English Screen Always On label')
        off = image.patch_lang(2, found[0], 'Always On\0'.encode('utf-16-le'))
        changes.append(dict(kind='short_label', offset=off, length=200))
    rows = asset_table(stock)
    for key, bits in compiled_assets(project,stock).items():
        row = rows[int(key)]
        data = b''.join(b'\xff\xff' if bit == '1' else b'\0\0' for bit in bits)
        if row.get('format') == 'page1':
            data = bytes(sum((bits[(page*8+y)*20+x]=='0') << y for y in range(8))
                         for page in range(2) for x in range(20))
        image.d[row['offset']:row['offset']+row['size']] = data
        changes.append(dict(kind='bitmap', asset=int(key), offset=row['offset'], length=row['size']))
    from boot import apply_intro, AnimationCapacityError
    saver = screensaver.frames_for(project)
    def pack_animations(selected):
        rates = selected.get('animationFps',{})
        intro = selected.get('intro',{})
        try:
            return apply_intro(image, rows, intro, changes, selected.get('shutdownFrames',[]), rates, saver)
        except AnimationCapacityError:
            if saver and not intro.get('frames'):
                raise AnimationCapacityError('Screensaver and shutdown artwork exceed the player’s embedded storage. Reduce the number of unique frames.') from None
            raise
    try:
        first = pack_animations(project)
    except AnimationCapacityError:
        # The packer checks the complete directory before modifying the image.
        # Keep shutdown and screensaver embedded. Stream the entire boot timeline.
        if not project.get('intro',{}).get('frames'):
            raise
        import external_boot
        first = pack_animations(external_boot.effective_project(project))
        external_boot.install(image, changes)
    if saver:
        import saver_runtime
        saver_runtime.install(image, changes, first, len(saver),
                              project.get('animationFps',{}).get('screensaver',screensaver.DEFAULT_FPS),
                              project['screensaverBrightness'],
                              buffered=project['gaplessPlayback'] or project['trimSilence'])
    if DUAL_POWER_TEST:
        import dual_power_boot, dual_power_v3
        key, defer = 0x40, False
        if POWER_CONTROLS:
            import power_controls
            key, defer = power_controls.mode(project)
        if key is not None:
            dual_power_boot.install(image, changes, key)
        dual_power_v3.install(image, changes, key, defer)
    elif features['controls']:
        import shutdown_scanner
        shutdown = project['shutdownControl']
        if shutdown['key'] == 'knob':
            shutdown_scanner.match_knob_hold(image, changes)
        else:
            shutdown_scanner.install(image, changes, SHUTDOWN_KEYS[shutdown['key']], shutdown['safeguard'],
                                     playback_back=shutdown['hold']['playback'] == 'BACK')
        softlock = project['screenSoftlock']
        if softlock['mode'] == 'selected' and softlock['volume']:
            import softlock_volume
            softlock_volume.install(image, changes, saver=bool(saver))
    return stock, image, changes, callers, preprocess


def audit(stock, candidate, changes):
    from gapless_v3 import verify_layout
    gapless = any(c['kind']=='gapless_menu' for c in changes)
    trim = any(c['kind']=='gapless_trim_overlay' for c in changes)
    if (len(stock.d) != len(candidate.d) or stock.sections != candidate.sections
            or not verify_layout(stock, candidate, gapless, trim)):
        raise ValueError('Firmware size or resource/module layout changed')
    if not candidate.header_copy_ok() or candidate.crc_calc() != candidate.crc_stored():
        raise ValueError('Final header or CRC validation failed')
    allowed = bytearray(len(candidate.d))
    ranges = [(c['offset'], c['length']) for c in changes]
    ranges += [(0, 4), (candidate.fw_len, 4), (len(candidate.d)-4, 4)]
    for off, n in ranges:
        allowed[off:off+n] = b'\1'*n
    if any(a != b and not allowed[i] for i, (a,b) in enumerate(zip(stock.d, candidate.d))):
        raise ValueError('Undeclared firmware mutation')
    asset_table(candidate)
    return hashlib.sha256(candidate.d).hexdigest()
