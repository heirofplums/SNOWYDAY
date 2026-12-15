"""Table-driven Thumb gesture routing in the already retired input routines."""
import re
import struct
from configuration import assemble
from build_controls_v8 import ASM, branch, code_calls

RETIRED_BINS = ((0x030638dc,116),(0x03063986,86),(0x03063aa4,30),(0x03063b04,82),
                (0x03063b74,30),(0x03063b94,22),(0x03063bae,22),
                (0x03063c1c,64),(0x03063c68,180),(0x030500f6,66))
SLOTS = dict(input=(0x03063c68,156), track=(0x03063d04,24), buttons=(0x030638dc,116),
             action=(0x03063986,86), cycle=(0x03063b04,70), dac_event=(0x03063b4a,12),
             favorite=(0x03063c1c,64), guard=(0x03063aa4,12), finish=(0x03063ab0,18),
             memory=(0x03063b74,24), result=(0x03063b8c,4),
             post=(0x03063b94,6), back=(0x03063bae,22),
             discard=(0x03063b9a,4), back_event=(0x03063b9e,12), table=(0x030500f6,64))
ACTION = {'NONE':0,'SELECT':1,'CONFIRM':1,'BACK':2,'PREVIOUS ITEM':3,
          'NEXT ITEM':4,'PLAY / PAUSE':5,'REPEAT MODE':6,'PREVIOUS TRACK':7,
          'NEXT TRACK':8,'VOLUME +':9,'VOLUME −':10,'PREVIOUS OPTION':3,
          'NEXT OPTION':4,'DECREASE':4,'INCREASE':3,'ADD TO FAVORITE':14}


def binding_table(bindings, dac=True):
    table=[]
    for env in ('menu','playback','scroll','confirm'):
        defaults=('PLAY / PAUSE','REPEAT MODE','BACK') if env=='playback' else ('SELECT','NONE','BACK')
        row=[]
        for key,default in zip(('press','double','hold'),defaults):
            action=bindings['select'][env][key]
            row.append(ACTION[default if action=='DEFAULT' else action])
        for side,default in (('up','VOLUME +' if env=='playback' else 'PREVIOUS ITEM'),
                             ('down','VOLUME −' if env=='playback' else 'NEXT ITEM')):
            for gesture in ('press','double','hold'):
                action=bindings['rocker'][env][side+'_'+gesture]
                if action=='DEFAULT':
                    action=default if gesture!='double' else (
                        'ADD TO FAVORITE' if env=='playback' and side=='down' else 'NONE')
                row.append(ACTION[action])
        for gesture,default in (('counterclockwise','PREVIOUS TRACK' if env=='playback' else 'PREVIOUS ITEM'),
                                ('clockwise','NEXT TRACK' if env=='playback' else 'NEXT ITEM')):
            action=bindings['knob'][env][gesture]
            row.append(ACTION[default if action=='DEFAULT' else action])
        table+=row+[0]*5
    # The three unused bytes after the scrolling bindings hold the dedicated
    # DAC selection actions. Playback and scroll overrides never claim them.
    table[43:46] = [1,13 if dac else 0,2]
    return bytes(table)


SOURCE = {
'input': '''
    push {r4,r5,r6,lr}
    mov r5,lr
    uxth r5,r5
    movw r0,#0x8a97
    cmp r5,r0
    ite eq
    moveq r6,#3
    movne r6,#2
    uxtb r5,r5
    cmp r5,#0xb3
    it eq
    moveq r6,#1
    cmp r5,#0xf7
    it eq
    moveq r6,#0
    cmp r6,#1
    beq timer
    movs r0,#1
    bl 0x0306b9e2
timer:
    ldr r2,=0x030040f8
    ldr r4,[r2,#4]
    ubfx r0,r4,#4,#2
    cmp r0,r6
    beq context
    movs r4,#0
    str r4,[r2,#4]
context:
    lsrs r1,r4,#6
    cmp r1,#1
    bne read_key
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
    orr r0,r0,r6,lsl #4
    b.w action
    .ltorg
''',
'buttons': '''
    cmp r0,#0x20
    it eq
    cmpeq r5,#0xc9
    it eq
    moveq r0,#0x2b
    ldr r2,=0x030040f8
    ldr r3,[r2,#4]
    lsrs r1,r4,#28
    cmp r1,#1
    beq down
    cmp r1,#4
    beq release
    cmp r1,#2
    beq hold
    cmp r1,#3
    bne ignored
    tst r0,#0xf
    beq ignored
hold:
    orr r1,r0,#0x100
    str r1,[r2,#4]
    adds r0,#2
    b.w action
down:
    orr r1,r0,#0x40
    cmp r1,r3
    ite eq
    orreq r1,r0,#0x80
    movne r1,r0
    str r1,[r2,#4]
ignored:
    b.w discard
release:
    movs r1,#0
    str r1,[r2,#4]
    lsrs r1,r3,#8
    bne ignored
    orr r1,r0,#0x80
    cmp r1,r3
    beq double
    ldr r1,=table
    adds r3,r0,#1
    ldrb r1,[r1,r3]
    cbz r1,single
    orr r4,r0,#0x40
    bl 0x0306ae92
    str r0,[r2]
    str r4,[r2,#4]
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
    b.w back_event
none:
    b.w discard
    .balign 4
events: .hword 0x1b7,0,0x1b5,0x1b6,0x1d6,0x1d7
    .ltorg
''',
'back': '''
    cmp r6,#1
    bne key
    movs r0,#0
    movs r1,#0
    bl 0x0306bbca
    b.w discard
key:
    movs r4,#0x40
    orr r4,r4,#0x20000000
    b.w result
''',
'result':'mov r0,r4; pop {r4,r5,r6,pc}',
'discard':'movs r4,#0; b.w result',
'post':'bl 0x0306b9a0\nb.w discard',
'back_event': '''
    cmp r6,#1
    bne.n back
    movs r0,#0x19
    bl 0x0306b9a0
    b.w back
''',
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
# Raw rocker direction is mapped by the editor. Never apply the native
# Previous/Next swap a second time. Ignore both halves pressed together.
'guard': '''
    and r2,r4,#0xc
    cmp r2,#0xc
    it eq
    moveq r4,#0
    b.w 0x03063ac2
''',
'finish':ASM['finish'].replace('#0x70','#0x7c'),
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
'cycle':ASM['cycle_mode'].replace('0x0300c0b9','0x0300c1fd').replace('0x0306b0d8','0x0306b9a0'),
}


def apply_controls(stock,image,project,changes,calls):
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
    for name,source in SOURCE.items():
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
        patch('configured_input_'+name,0,address,blob)
    patch('configured_input_table',0,SLOTS['table'][0],binding_table(config['bindings'],not project.get('uacInSettings',False)))
    for mod,addr in calls:
        patch('configured_input_caller',mod,addr,branch(addr,SLOTS['input'][0],'bl'))
    for addr,symbol,mnemonic in ((0x03063982,'guard','b.w'),(0x03063c5c,'finish','bl')):
        patch('configured_input_hook',0,addr,branch(addr,SLOTS[symbol][0],mnemonic))
    if project['features']['memory']:
        patch('configured_input_memory_restore',21,0x0307a76c,branch(0x0307a76c,SLOTS['memory'][0],'bl'))
    patch('configured_input_memory_save',21,0x0307ae76,branch(0x0307ae76,SLOTS['memory'][0]+8,'bl'))


def install_controls(stock, image, project, changes):
    # These callers and counter lifetimes belong to the verified V3 binary.
    calls = list(code_calls(stock, 0x03063322))
    preprocess = list(code_calls(stock, 0x030500f6))
    tags = {0xb3:(27,0x0307cfae), 0xf7:(21,0x0307aff2),
            0xc9:(9,0x0307dac4)}
    if [p for p in calls if (p[1]+5)&0xffff == 0x8a97] != [(0,0x03058a92)]:
        raise ValueError('Unexpected confirmation caller')
    if len(calls)!=33 or len(preprocess)!=9 or any(
            [pair for pair in calls if (pair[1]+5)&255 == tag] != [target]
            for tag,target in tags.items()):
        raise ValueError('Unexpected V3 input call inventory')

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
    if project['features']['volumeDirection']:
        for source,dest in ((0x0307ddde,0x0307de12),(0x0307ddf8,0x0307de38)):
            patch('volume_direction',32,source,branch(source,dest,'beq.n'))
    return calls,preprocess
