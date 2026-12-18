"""Table-driven Thumb gesture routing in the already retired input routines."""
import re
import struct
from configuration import assemble
from build_controls_v8 import ASM, branch, code_calls

RETIRED_BINS = ((0x030638dc,116),(0x03063986,86),(0x03063aa4,30),(0x03063b04,82),
                (0x03063b74,30),(0x03063b94,22),(0x03063bae,22),
                (0x03063c1c,64),(0x03063c68,180),(0x030500f6,66))
SLOTS = dict(input=(0x03063c68,156), track=(0x03063d04,24), buttons=(0x030638dc,116),
             action=(0x03063986,86), cycle=(0x03063b04,72), dac_event=(0x03063b4c,10),
             favorite=(0x03063c1c,64), finish=(0x03063aa4,12), guard=(0x03063ab0,18),
             memory=(0x03063b74,24), result=(0x03063b8c,4),
             post=(0x03063b94,6), back=(0x03063bae,22),
             discard=(0x03063b9a,4), repeat_icon=(0x03063b9e,12), table=(0x030500f6,64))
ACTION = {'NONE':0,'SELECT':1,'CONFIRM':1,'BACK':2,'PREVIOUS ITEM':3,
          'NEXT ITEM':4,'PLAY / PAUSE':5,'REPEAT MODE':6,'PREVIOUS TRACK':7,
          'NEXT TRACK':8,'VOLUME +':9,'VOLUME −':10,'PREVIOUS OPTION':3,
          'NEXT OPTION':4,'DECREASE':3,'INCREASE':4,'ADD TO FAVORITE':14,'SCREEN ON / OFF':15}
SCROLL_ACTION = {**ACTION, 'NEXT ITEM':ACTION['SELECT'], 'PREVIOUS ITEM':ACTION['BACK']}


def binding_table(bindings, dac=True, reverse_limit=False):
    table=[]
    for env in ('menu','playback','scroll','confirm'):
        actions=SCROLL_ACTION if env=='scroll' else ACTION
        defaults=('PLAY / PAUSE','REPEAT MODE','BACK') if env=='playback' else ('SELECT','NONE','BACK')
        row=[]
        for key,default in zip(('press','double','hold'),defaults):
            action=bindings['select'][env][key]
            row.append(actions[default if action=='DEFAULT' else action])
        # With the knob on the left, the right rocker is + / next.
        # The physical input guard already mirrors both ends on rotation.
        for side,default in (('up','VOLUME +' if env=='playback' else 'NEXT OPTION'),
                             ('down','VOLUME −' if env=='playback' else 'PREVIOUS OPTION')):
            for gesture in ('press','double','hold'):
                action=bindings['rocker'][env][side+'_'+gesture]
                # An unassigned long press on an item must still enter/back
                # once, without scrolling or opening a second level.
                if env=='scroll' and gesture=='hold' and action in ('DEFAULT','NONE'):
                    press=bindings['rocker'][env][side+'_press']
                    if actions.get(press) in (ACTION['SELECT'],ACTION['BACK']):
                        action=press
                if action=='DEFAULT':
                    action=default if gesture!='double' else (
                        'ADD TO FAVORITE' if env=='playback' and side=='down' else 'NONE')
                row.append(actions[action])
        for gesture,default in (('counterclockwise','PREVIOUS TRACK' if env=='playback' else 'PREVIOUS OPTION'),
                                ('clockwise','NEXT TRACK' if env=='playback' else 'NEXT OPTION')):
            action=bindings['knob'][env][gesture]
            row.append(actions[default if action=='DEFAULT' else action])
        # Separate the first hold from subsequent hardware repeat pulses.
        # A slightly long navigation press with HOLD = NONE still moves once.
        # A confirmation is a two-way toggle and must never cycle on its own.
        row.extend([0]*5)
        for press,repeat in ((3,14),(6,15)):
            held=row[press+2]
            if env!='playback' and not held and row[press] in (3,4):
                row[press+2]=row[press]
            if held==15 or (env=='scroll' and held in (1,2)):
                continue
            if env!='confirm' or held not in (3,4):
                row[repeat]=held
        table+=row
    # Only the dial at Volume Limit follows the knob-direction switch.
    # Keep explicit increase/decrease assignments and the rocker independent.
    for slot,gesture in enumerate(('counterclockwise','clockwise'),11):
        code=table[32+slot-2]
        if reverse_limit and code in (3,4) and bindings['knob']['scroll'][gesture] not in ('INCREASE','DECREASE'):
            code=7-code
        table[slot]=code
    # The three unused bytes after the scrolling bindings hold the dedicated
    # DAC selection actions. Playback and scroll overrides never claim them.
    table[43:46] = [1,13 if dac else 0,2]
    return bytes(table)


SOURCE = {
'input': '''
    push {r4,r5,r6,lr}
    ubfx r0,lr,#8,#8
    cmp r0,#0x8a
    ite eq
    moveq r6,#3
    movne r6,#2
    uxtb r5,lr
    cmp r5,#0xb3
    itt eq
    moveq r6,#1
    beq timer
    cmp r5,#0xf7
    it eq
    moveq r6,#0
    movs r0,#1
    bl 0x0306b9e2
timer:
    ldr r2,=0x030040f8
    ldr r4,[r2,#4]
    @ A hold can open a different screen. Consume its eventual release
    @ there as well. Only a pending single tap expires on context change.
    lsrs r1,r4,#6
    subs r1,#1
    bne read_key
    ubfx r0,r4,#4,#2
    cmp r0,r6
    beq context
    str r1,[r2,#4]
    b read_key
context:
    bl 0x0306ae92
    ldr r1,[r2]
    subs r0,r0,r1
    cmp r0,#35
    bls read_key
    and r0,r4,#0x3f
    movs r1,#0
    str r1,[r2,#4]
    b.w action
read_key:
    bl 0x03063322
    mov r4,r0
    bic r1,r4,#0xf0000000
    cmp r1,#0x40
    beq select
    cmp r1,#0x10
    it lo
    lsllo r1,r1,#2
    movs r0,#3
    cmp r1,#0x10
    beq button
    movs r0,#6
    cmp r1,#0x20
    beq button
    movs r0,#9
    cmp r1,#0x8000
    beq wheel
    movs r0,#10
    cmp r1,#0x4000
    beq wheel
    b.w result
select:
    movs r0,#0
button:
    orr r0,r0,r6,lsl #4
    b.w buttons
wheel:
    cmp r5,#0xd7
    ite eq
    addeq r0,#2
    orrne r0,r0,r6,lsl #4
    b.w action
    .ltorg
''',
'buttons': '''
    cmp r5,#0xc9
    itt eq
    cmpeq r0,#0x20
    moveq r0,#0x2b
    ldr r2,=0x030040f8
    ldr r3,[r2,#4]
    eors r3,r0
    lsrs r1,r4,#28
    cmp r1,#1
    beq down
    cmp r1,#4
    beq release
    cmp r1,#2
    beq hold
    cmp r1,#3
    bne ignored
    @ Repeats belong only to the original key and environment.
    uxtb r1,r3
    cbnz r1,ignored
    @ Only the rocker (offsets 3 and 6) has repeat slots 14 and 15.
    and r1,r0,#0xf
    subs r1,#3
    cmp r1,#3
    bhi ignored
    lsrs r1,r1,#1
    adds r1,#14
    orr r0,r1,r6,lsl #4
    b.w action
hold:
    movs r1,#1
    strb r1,[r2,#5]
    adds r0,#2
    b.w action
down:
    cmp r3,#0x40
    it eq
    addeq r0,#0x80
    str r0,[r2,#4]
ignored:
    b.w discard
release:
    movs r1,#0
    str r1,[r2,#4]
    lsrs r1,r3,#8
    bne ignored
    cmp r3,#0x80
    beq double
    ldr r1,=table+1
    ldrb r1,[r1,r0]
    cbz r1,single
    adds r0,#0x40
    str r0,[r2,#4]
    bl 0x0306ae92
    str r0,[r2]
    b.w discard
double:
    adds r0,#1
single:
    b.w action
    .ltorg
''',
'action': '''
    ldr r1,=table
    ldrb r0,[r1,r0]
    cmp r0,#0
    beq none
    cmp r0,#1
    beq select
    cmp r0,#2
    beq back_key
    cmp r0,#3
    beq previous
    cmp r0,#4
    beq next
    cmp r0,#6
    beq repeat
    cmp r0,#13
    beq.w dac_event
    bhi.w favorite
    adr r1,events
    subs r0,#5
    ldrh r0,[r1,r0,lsl #1]
    b.w track
repeat:
    b.w cycle
select:
    movs r4,#0x40
    b out
previous:
    movs r4,#8
    b out
next:
    movs r4,#4
out:
    orr r4,r4,#0x40000000
    b.w result
back_key:
    b.w back
none:
    b.w discard
    .balign 4
events: .hword 0x1b7,0,0x1b5,0x1b6,0x1d6,0x1d7
    .ltorg
''',
# Let the active module process the native Back key. Playback needs its
# own browser history and ignores a direct request for window zero.
'back': '''
    movs r4,#0x40
    orr r4,r4,#0x20000000
    b.w result
''',
'result':'mov r0,r4; pop {r4,r5,r6,pc}',
'discard':'movs r4,#0; b.w result',
'post':'bl 0x0306b9a0\nb.w discard',
'dac_event': '''
    movs r0,#9
    bl 0x03050444
    b.w discard
''',
'track': '''
    movw r1,#0x1b7
    cmp r0,r1
    bhs.w post
    ldr r1,=0x0300c1be
    ldrh r1,[r1]
    cbz r1,empty
    b.w post
empty:
    b.w discard
    .ltorg
''',
# The physical rocker is 4/8. Stock V3 caches the display direction at
# [r6+28] on boot and on changing Auto Rotate (0 = rotated, 1 = normal).
# Mirror it once before gesture recognition. Never reverse generated actions.
'guard': '''
    ands r2,r4,#0xc
    beq unchanged
    cmp r2,#0xc
    beq.n 0x03063afe
    ldr r2,[r6,#28]
    cbnz r2,unchanged
    eor r4,r4,#0xc
unchanged:
    @ Fall through to the stock key handler at 0x03063ac2.
''',
'finish': '''
    tst r4,#0x7c
    itt eq
    ldrbeq r0,[r7]
    cmpeq r0,#1
    bx lr
''',
'memory':ASM['menu_memory'],
# Use the same active-track lookup, add/remove routines, feedback timestamp,
# preference save and icon refresh as the stock Previous double press.
'favorite': '''
    @ Held rockers send repeat pulses. Only toggle once per hold.
    lsrs r0,r4,#28
    cmp r0,#3
    beq.n discard
    bl 0x03069f70
    mov r4,r0
    ldr r1,=0x0300c170
    ldr r1,[r1]
    ldr r2,=0x030040ec
    str r1,[r2]
    adds r0,#0x13
    bl 0x03050444
    movs r0,#0
    cbnz r4,remove
    mov r1,r0
    mov r2,r0
    bl 0x0306a144
    b save_favorites
remove:
    bl 0x0306a024
save_favorites:
    bl 0x0307070e
    movs r0,#0x12
    bl 0x03050444
    b.w discard
    .ltorg
''',
# V3 event 0x39 rebuilds the whole playback page, including the title's
# scroll state. Mark the existing framebuffer for transfer and ask only
# the native repeat icon renderer (0x0307ce68) to update its pixels.
'repeat_icon': '''
    movs r0,#6
    bl 0x03050444
    movs r0,#0x43
    b.w post
''',
}


def apply_controls(stock,image,project,changes,calls,power=None,press=None):
    config=project.get('configuration')
    if not config or not project['features']['controls']:
        return
    # Compile in a local symbol table; concurrent builds cannot mutate global ASM.
    aliases={'return_key':'result','discard_key':'discard','post_event':'post'}
    def patch(kind,mod,addr,blob):
        off=image.patch(mod,addr,blob)
        changes.append(dict(kind=kind,offset=off,length=len(blob),module=mod,address=addr))
    for address,size in RETIRED_BINS:
        patch('configured_input_clear',0,address,b'\0\xbf'*(size//2))
    # A deliberate mode change ends shortcut ownership. If the user cycles
    # back to Shuffle later, subsequent file opens must respect that choice.
    source_map = SOURCE.copy()
    bindings = config['bindings']
    if power is not None:
        import power_controls
        bindings = power_controls.effective(bindings, power)
        power_controls.install(image, patch, source_map, power, bindings)
    else:
        import power_press
        shutdown = project.get('shutdownControl', {})
        moved = shutdown.get('key', 'knob') != 'knob' and press is not None
        if moved:
            bindings = power_press.effective_bindings(bindings, shutdown['key'])
        screen_envs = power_press.screen_environments(bindings)
        doubles = project.get('powerDouble') if press else None
        # The scanner also needs the shared knob-down tag to distinguish
        # playback Back from deferred holds. Unbound taps still fire immediately.
        early_back = moved and shutdown['hold']['playback'] == 'BACK'
        # Filtering operates on the resolved action for every physical input.
        # Keep the knob on the shared gesture route even with no double binds.
        softlock = project.get('screenSoftlock') if press else None
        if softlock and softlock['mode'] == 'standard':
            softlock = None
        if doubles and not (early_back or softlock) and all(action == 'NONE' for action in doubles.values()):
            doubles = None
        if doubles or moved or screen_envs or (press and any(action != power_press.SCREEN for action in press.values())):
            power_press.install(image, patch, source_map, press, screen_envs, project.get('screensaver', False),
                                shutdown['hold'] if moved else None, doubles, softlock)
    relinquish = """
            ldr r4,=0x03004102
            movs r0,#0
            strb r0,[r4]
    """ if config['menus'][5]['enabled'] else ''
    source_map['cycle'] = f"""
            ldr r2,=0x0300c1fd
            ldrb r0,[r2]
            ldrb r3,[r2,#2]
            cbz r3,advance
            movs r0,#3
        advance:
            adds r0,#1
            and r0,r0,#3
            adds r1,r0,#1
            lsrs r1,r1,#2
            strb r1,[r2,#2]
            ldrb r4,[r2,#0x134]
            cbz r4,save_mode
            adds r0,#4
        save_mode:
            strb r0,[r2]
            {relinquish}
            cmp r1,r3
            beq notify
            movw r0,#0x114
            bl 0x0306b9a0
        notify:
            movw r0,#0x113
            bl 0x0306b9a0
            cmp r6,#1
            bne.n discard
            b.w repeat_icon
            .ltorg
        """
    for name,source in source_map.items():
        for old,new in aliases.items():source=re.sub(r'\b'+old+r'\b',new,source)
        for symbol,(address,_) in SLOTS.items():
            source=re.sub(r'\b'+symbol+r'\b',hex(address),source)
        source=source.replace('b.w ', 'b.n ')
        source=re.sub(r'\b([0-9]+)[fb]\b',r'L\1',source)
        source=re.sub(r'\b([0-9]+):',r'L\1:',source)
        address,room=SLOTS[name]
        try:
            blob=assemble(source,address,room)
        except Exception as exc:
            raise ValueError(f'{name}: {exc}\n{source}') from exc
        if name=='guard' and (address+len(blob)!=0x03063ac2 or blob.endswith(b'\0\0')):
            raise ValueError('Rocker handler must fall through to the original V3 handler.')
        patch('configured_input_'+name,0,address,blob)
    table=binding_table(bindings,not project.get('uacInSettings',False),
                        project['features']['volumeDirection'])
    patch('configured_input_table',0,SLOTS['table'][0],table)
    for mod,addr in calls:
        patch('configured_input_caller',mod,addr,branch(addr,SLOTS['input'][0],'bl'))
    # Both V3 orientation entries must land on the same physical-key handler.
    for addr,symbol,mnemonic in ((0x03063982,'guard','b.w'),(0x03063a04,'guard','b.n'),
                                 (0x03063c5c,'finish','bl')):
        patch('configured_input_hook',0,addr,branch(addr,SLOTS[symbol][0],mnemonic))
    if project['features']['memory']:
        patch('configured_input_memory_restore',21,0x0307a76c,branch(0x0307a76c,SLOTS['memory'][0],'bl'))
    patch('configured_input_memory_save',21,0x0307ae76,branch(0x0307ae76,SLOTS['memory'][0]+8,'bl'))


def install_controls(stock, image, project, changes):
    # These callers and counter lifetimes belong to the verified V3 binary.
    calls = list(code_calls(stock, 0x03063322))
    preprocess = list(code_calls(stock, 0x030500f6))
    tags = {0xb3:(27,0x0307cfae), 0xf7:(21,0x0307aff2),
            0xc9:(9,0x0307dac4), 0xd7:(32,0x0307ddd2)}
    if [p for p in calls if ((p[1]+5)>>8)&255 == 0x8a] != [(0,0x03058a92)]:
        raise ValueError('Unexpected confirmation caller')
    if len(calls)!=33 or len(preprocess)!=9 or any(
            [pair for pair in calls if (pair[1]+5)&255 == tag] != [target]
            for tag,target in tags.items()):
        raise ValueError('Unexpected V3 input call inventory')
    # The five-band EQ uses key-down for band and raw wheel for gain.
    # Converting both axes to list-navigation releases disables both.
    calls.remove((32,0x0307d4b4))

    def patch(name, mod, addr, blob):
        off = image.patch(mod, addr, blob)
        changes.append(dict(kind=name, module=mod, address=addr, offset=off, length=len(blob)))
    for mod, addr in preprocess:
        patch('knob_passthrough',mod,addr,bytes.fromhex('00bf00bf'))
    for addr,target in ((0x030638d8,0x03063950),(0x03063b00,0x03063b56),(0x03063baa,0x03063c5c)):
        patch('gesture_counter_redirect',0,addr,branch(addr,target))
    patch('isolate_pause_state',0,0x030637e2,bytes.fromhex('d9f8100001460029'+'00bf'*5))
    patch('pause_cleanup',0,0x03063b5c,branch(0x03063b5c,0x03063baa,'bne.n'))
    patch('screen_off_dispatch',0,0x03063c60,branch(0x03063c60,0x03063d1c,'beq.n'))
    patch('previous_song',33,0x0308397a,branch(0x0308397a,0x03083a50)+bytes.fromhex('00bf'))
    patch('initial_menu',0,0x03004100,struct.pack('<I',2))
    return calls,preprocess
