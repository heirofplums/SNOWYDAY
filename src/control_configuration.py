"""Table-driven Thumb gesture routing in the already retired input routines."""
import re
import struct
from configuration import assemble
from build_controls_v8 import ASM, branch, RETIRED_BINS

SLOTS = dict(input=(0x03063c20,156), track=(0x03063cbc,24), buttons=(0x03063894,116),
             action=(0x0306393e,86), cycle=(0x03063abc,82),
             raw=(0x03063bd4,16), guard=(0x03063be4,20), finish=(0x03063bf8,18),
             memory=(0x03063b2c,24), result=(0x03063b44,4),
             post=(0x03063b4c,6), back=(0x03063b66,22),
             discard=(0x03063b52,4), back_event=(0x03063b56,12), table=(0x030500f6,64))
ACTION = {'NONE':0,'SELECT':1,'CONFIRM':1,'BACK':2,'PREVIOUS ITEM':3,
          'NEXT ITEM':4,'PLAY / PAUSE':5,'REPEAT MODE':6,'PREVIOUS TRACK':7,
          'NEXT TRACK':8,'VOLUME +':9,'VOLUME −':10,'PREVIOUS OPTION':3,
          'NEXT OPTION':4,'DECREASE':12,'INCREASE':11}


def binding_table(bindings):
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
                row.append(ACTION[('NONE' if gesture=='double' else default) if action=='DEFAULT' else action])
        for gesture,default in (('counterclockwise','PREVIOUS TRACK' if env=='playback' else 'PREVIOUS ITEM'),
                                ('clockwise','NEXT TRACK' if env=='playback' else 'NEXT ITEM')):
            action=bindings['knob'][env][gesture]
            row.append(ACTION[default if action=='DEFAULT' else action])
        table+=row+[0]*5
    return bytes(table)


SOURCE = {
'input': '''
    push {r4,r5,r6,lr}
    mov r5,lr
    movs r6,#2
    uxtb r1,r5
    cmp r1,#0x3d
    it eq
    moveq r6,#1
    cmp r1,#0x83
    it eq
    moveq r6,#0
    cmp r1,#0x4f
    it eq
    moveq r6,#3
    cmp r6,#1
    beq timer
    movs r0,#1
    bl 0x0306b11a
timer:
    ldr r2,=0x030040f8
    ldr r4,[r2,#4]
    and r0,r4,#0x30
    cmp r0,r6,lsl #4
    beq context
    movs r4,#0
    str r4,[r2,#4]
context:
    cmp r4,#0x40
    blo read_key
    cmp r4,#0x80
    bhs read_key
    bl 0x0306a5ca
    ldr r1,[r2]
    subs r0,r0,r1
    cmp r0,#35
    bls read_key
    and r0,r4,#0x3f
    movs r1,#0
    str r1,[r2,#4]
    b.w action
read_key:
    bl 0x030632da
    mov r4,r0
    bic r1,r4,#0xf0000000
    cmp r1,#0x40
    beq select
    tst r1,#0xc
    it ne
    lslne r1,r1,#2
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
    tst r3,#0x100
    bne ignored
    orr r1,r0,#0x80
    cmp r1,r3
    beq double
    ldr r1,=table
    adds r3,r0,#1
    ldrb r1,[r1,r3]
    cbz r1,single
    orr r4,r0,#0x40
    bl 0x0306a5ca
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
    cmp r0,#11
    beq previous
    cmp r0,#12
    beq next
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
    bl 0x0306b302
    b.w discard
key:
    movs r4,#0x40
    orr r4,r4,#0x20000000
    b.w result
''',
'result':'mov r0,r4; pop {r4,r5,r6,pc}',
'discard':'movs r4,#0; b.w result',
'post':'bl 0x0306b0d8\nb.w discard',
'back_event': '''
    cmp r6,#1
    bne.n back
    movs r0,#0x19
    bl 0x0306b0d8
    b.w back
''',
'track': '''
    movw r1,#0x1b7
    cmp r0,r1
    bhs.w post
    ldr r1,=0x0300c07a
    ldrh r1,[r1]
    cbz r1,empty
    b.w post
empty:
    b.w discard
    .ltorg
''',
'raw':ASM['raw'], 'guard':ASM['guard'], 'finish':ASM['finish'],
'memory':ASM['menu_memory'], 'cycle':ASM['cycle_mode'],
}


def apply_controls(stock,image,project,changes,calls):
    config=project.get('configuration')
    if not config or not project['features']['controls']:
        return
    from firmware import DEFAULT_BINDINGS
    if config['bindings']==DEFAULT_BINDINGS:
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
    patch('configured_input_table',0,SLOTS['table'][0],binding_table(config['bindings']))
    for mod,addr in calls:
        patch('configured_input_caller',mod,addr,branch(addr,SLOTS['input'][0],'bl'))
    for addr,symbol,mnemonic in ((0x0306393a,'guard','b.w'),(0x03063a7a,'raw','bl'),(0x03063c14,'finish','bl')):
        patch('configured_input_hook',0,addr,branch(addr,SLOTS[symbol][0],mnemonic))
    if project['features']['memory']:
        patch('configured_input_memory_restore',21,0x0307a5f8,branch(0x0307a5f8,SLOTS['memory'][0],'bl'))
    patch('configured_input_memory_save',21,0x0307ad02,branch(0x0307ad02,SLOTS['memory'][0]+8,'bl'))
