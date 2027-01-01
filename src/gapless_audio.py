"""ECHO NANO V3 playback overlay, derived from echo-nano-gapless (MIT).
See build/THIRD-PARTY-NOTICES.txt for the license and attribution.
All addresses refer to the verified V3 image. The first ring segment stops
before the V3 display drivers. Leave room for every codec including module 59.
"""
GL_SLOT = 45
GL_BASE = 0x03087C30
# Reserve the space below the live display drivers for code, decoder
# state, two playlist snapshots and the first common PCM segment.
# Move the second segment down to the first 16-byte boundary after module
# 62. The loader and header checks still leave 31 MP3 records plus EOF.
GLB, GLB_SZ = 0x03089140, 0x60
GLD = GLB + GLB_SZ
RING1 = GLD + 0x300
SEG1 = 0x03092138 - RING1
RING2 = 0x03093390
SEG2 = 0x0309FE00 - RING2
RSIZE = SEG1 + SEG2
GL_FILE_OFF = 0xA59E00
MAGIC = 0x314C4721
ARM_MS, KICK_US = 4000, 20
TRIM_WINDOW_MS = 5500
# pf_en is 0 for direct playback, 1 for a pending join, 2 for tail-only.
# Larger values count down to 2 while staging the next track behind the old one.
HEAD_BLOCKS = 12
# Stereo MP3 payload per hardware buffer. Never expand beyond MP3_RESERVE.
MP3_FRAMES = 1152
MIN_REFILL = 384
STALL_TICKS = 200  # two seconds without PCM or EOF at the end of an active track
PREFERENCE = 0x0300C190 + 0x25B
SNAP_BASE, SNAP_LEN = 0x0300C818, 0x15C
OFF = dict(magic=0, state=4, h2=8, size=0xC, pos=0x10, mode=0x14, rate=0x18, bps=0x1C, ch=0x20,
           drv=0x24, current=0x28, codec=0x2C, stalled=0x30, since=0x34,
           next_codec=0x38, file_type=0x3C, pre=0x40, post=0x1A0)
ST_IDLE, ST_ARMED, ST_SWITCH, ST_DISABLED, ST_DRAIN, ST_TAIL = range(6)

F = dict(
    SendMsg=0x0306B9A0, CheckMsg=0x0306BA00, OVL_LOAD=0x0306C01C, MEMCPY=0x03057A02,
    FOPEN=0x0305BEBA, SNIFF=0x03066150, SELSTEP=0x03060CEC, META=0x0305E478,
    CLOSE_CODEC=0x030841BA, SEND65=0x03081A86, OPEN=0x030840AC, LYRICS=0x03081F6A,
    MBX_CMD=0x03071BAC, MBX_DAT=0x03071B80, FILE_CLOSEALL=0x03085FA8,
    LOOP_CONT=0x03083774, REFILL_CONT=0x030643EE, INIT_ORIG=0x03083386,
    REFILL=0x030643A2, SETVEC=0x0306AC4C, PENDSV_SET=0x0306AE1E, DelayUs=0x0306A9C8,
    LOAD_BB=0x03071600, ZERO=0x03057A50, CODEC_CLOCK=0x030817E8,
    RELEASE_CLOCK=0x0306B890,
)
G = dict(AO=0x0300C008, PLAYST=0x0300C03A, MS=0x030394E8, BBS=0x03039C00, INITBLK=0x03039C30,
         CODEC=0x03039C74, PL=0x0300C834, AB=0x03039694, DRIVE=0x0300C494, CURH=0x0300457C,
         FCLOSEP=0x03004574, FTAB=0x030789B8, W=0x0300428C, NAMEBUF=0x0300495C, META_BUF=0x03039578,
         TOGGLE=0x0303509C, BUF_A=0x0302309C, BUF_B=0x0302C09C, VT_PENDSV=0x03004038,
         TICKS=0x0300C170, FREADP=0x03004560, FSEEKP=0x03004564, BB_READY=0x030042e0)
GLUE_WAV, GLUE_FLAC = 0x030862B1, 0x030862B9
GLUE_MP3 = GLUE_WAV  # Both glue overlays enter at the same Thumb address.
# Module 73 increments this word for each ID3v2 header and seeks to the sum.
# A normal module reload initializes it to zero. A gapless reopen reuses RAM.
MP3_ID3_BYTES = 0x01024314
# The V3 output routine at 0x03064310 expands a 16-bit stereo MP3 block
# in place from 4608 to 9216 bytes. Reserve the first 9 KiB of each 36 KiB
# buffer for playback. Only MP3 can borrow the two disjoint tails.
MP3_RESERVE = MP3_FRAMES * 2 * 4
OUTPUT_FRAMES = (G['BUF_B'] - G['BUF_A']) // 8  # expanded stereo in 32-bit slots
MP3_RING_A = G['BUF_A'] + MP3_RESERVE
MP3_RING_B = G['BUF_B'] + MP3_RESERVE
MP3_SEG = G['BUF_B'] - MP3_RING_A
MP3_EXTRA = 2 * MP3_SEG
CORE = ('OnAudioStart','LoopHook','EofHook','CloseAll','PendSV','ShimWav','ShimFlac',
        'BufReset','RestoreVec','Prefetch')
ENTRY = CORE + ('CueTime','FlacCanJoin','Mp3Open','Mp3Block')
EXPORT = {name: GL_BASE + 4*i for i,name in enumerate(ENTRY)}
EXPORT['ShimMp3'] = EXPORT['ShimWav']


def LI(r, v):
    # Pools follow unconditional returns so the join code fits without
    # reducing the 31-packet ring or moving any display/codec data.
    return f"ldr {r}, ={v:#x}"


def source(gapless=True, trim=False):
    o = OFF
    def C(name):
        return f"bl {F[name]:#x}"
    def J(name):
        return f"b.w {F[name]:#x}"
    # GLB +18 startup mute blocks, +2c scanning leading silence, +30
    # consecutive silent ring bytes, +34 confirmed end of the current stream.
    vectors = '\n'.join('bx lr\n nop' if name == 'CueTime' and not gapless else f'b.w GL_{name}'
                        for name in ENTRY)
    checks = chain = at_end = after_open = ''
    if gapless or trim:
        import gapless_flac
        checks = 'bl GL_FlacCanJoin\n cmp r0,#0\n beq ta_ret'
        at_end = f"""
        ldr r0,[r4,#{o['codec']}]
        cmp r0,#6
        bne gt_ready
        @ EOF alone also fires on read errors. Only chain a complete FLAC.
        {LI('r0',gapless_flac.TOTAL)}
        ldrd r1,r2,[r0]
        {LI('r0',gapless_flac.CURSOR)}
        ldrd r0,r3,[r0]
        cmp r0,r1
        it eq
        cmpeq r3,r2
        bne gt_cancel
        """
        after_open = f"""
        ldr r0,[r4,#{o['codec']}]
        cmp r0,#6
        bne ds_format
        bl GL_FlacCanJoin
        cmp r0,#0
        beq ds_fail
        """
        chain = gapless_flac.source()
    choose_codec = 'bne ta_restore'
    check_header = check_position = load_codec = recheck = ''
    if gapless:
        import gapless_cue
        chain += '\n' + gapless_cue.source()
        if trim:
            recheck = f"""
            ldr r0,[r4,#{o['next_codec']}]
            cbz r0,gt_unchanged
            {LI('r0',PREFERENCE)}
            ldrb r0,[r0]
            cmp r0,#1
            beq gt_cancel
        gt_unchanged:
            """
        # V3's SNIFF dispatches on the playing codec and always reports
        # WAV for a WAV source. Inspect the candidate independently, without
        # changing the live decoder until it has reached a confirmed EOF.
        choose_codec = f"""
        beq ta_match
        {LI('r0',PREFERENCE)}
        ldrb r0,[r0]
        cmp r0,#1
        beq ta_restore
        ldr r0,[r6,#0x10]
        cmp r0,#2
        bne ta_restore
        ldr r0,[r6,#0x9c]
        cmp r0,#16
        bne ta_restore
        {LI('r0',G['CODEC'])}
        ldr r0,[r0]
        cmp r0,#3
        beq ta_to_flac
        cmp r0,#6
        bne ta_restore
        movs r2,#3
        {LI('r1',int.from_bytes(b'WAV','little'))}
        b ta_check_ext
    ta_to_flac:
        movs r2,#6
        {LI('r1',int.from_bytes(b'FLA','little'))}
    ta_check_ext:
        ldr r0,[r7,#0x1c]
        eors r0,r1
        lsls r0,#8
        bne ta_restore
    ta_match:
        str r2,[r4,#{o['next_codec']}]
        """
        check_header = f"""
        ldr r2,[r4,#{o['next_codec']}]
        cbz r2,ta_same_codec
        mov r2,r0
        mov r0,sp
        movs r1,#12
        {LI('r3',G['FREADP'])}
        ldr r3,[r3]
        blx r3
        cmp r0,#12
        bne ta_close_restore
        ldr r0,[r4,#{o['next_codec']}]
        cmp r0,#6
        beq ta_flac_magic
        ldr r0,[sp,#8]
        {LI('r1',int.from_bytes(b'WAVE','little'))}
        cmp r0,r1
        bne ta_close_restore
        {LI('r1',int.from_bytes(b'RIFF','little'))}
        b ta_magic
    ta_flac_magic:
        {LI('r1',int.from_bytes(b'fLaC','little'))}
    ta_magic:
        ldr r0,[sp]
        cmp r0,r1
        bne ta_close_restore
        ldr r2,[r4,#{o['h2']}]
        movs r0,#0
        movs r1,#0
        {LI('r3',G['FSEEKP'])}
        ldr r3,[r3]
        blx r3
        cbnz r0,ta_close_restore
        b ta_nosniff
    ta_same_codec:
        """
        check_position = f"""
        ldr r0,[r4,#{o['next_codec']}]
        cbz r0,ta_pos_ok
        cbnz r1,ta_close_restore
    ta_pos_ok:
        """
        # The two lossless decoders use the same output and PCM buffers.
        # Replicate the V3 loader pairs only while GL_Park gates the mailbox.
        # A timeout must never send OPEN to a non-responsive decoder.
        load_codec = f"""
        ldr r0,[r4,#{o['next_codec']}]
        cbz r0,ds_same
        {LI('r1',G['CODEC'])}
        str r0,[r1]
        str r0,[r4,#{o['codec']}]
        cmp r0,#6
        ite eq
        moveq r0,#54
        movne r0,#52
        add.w r7,r0,#24
        movs r1,#7
        {C('OVL_LOAD')}
        @ AudioStop releases only the active codec's clock. Request the
        @ new one before releasing the old one, including on load failure.
        {C('CODEC_CLOCK')}
        cmp r7,#78
        ite eq
        moveq r0,#9
        movne r0,#19
        {C('RELEASE_CLOCK')}
        mov r0,r7
        {C('LOAD_BB')}
        {LI('r0',G['BB_READY'])}
        ldr r0,[r0]
        cmp r0,#0
        beq ds_fail
    ds_same:
        """
    import gapless_mp3
    chain += '\n' + gapless_mp3.source(trim)
    # Trim needs the same continuous PCM queue for supported stereo tracks.
    # The on-device gapless preference still controls all other formats.
    allow_trim = """
        ldr r0,[r6,#0x10]
        cmp r0,#2
        bne want_preference
        ldr r0,[r6,#0x9c]
        cmp r0,#16
        bne want_preference
        movs r0,#0
        bx lr
    """ if trim else ''
    idle = 'bl GL_TryArm'
    if trim:
        idle = f"""
        sub.w r0,r4,#{GLD-GLB}
        ldr r1, [r0, #0x2c]
        cmp r1, #0
        bne gt_ret
        {idle}
        bl GL_TryTail
        """
    return f"""
gl_base:
 {vectors}

@ =====================================================================================
@ AP side
@ =====================================================================================
GL_fclose:
 cmp r0, #8
 bhs gf_ret
 {LI('r1', G['FCLOSEP'])}
 ldr r1, [r1]
 cmp r1, #0
 beq gf_ret
 bx r1
gf_ret:
 bx lr

@ close h2 only once (mark 0xFF; GL_fclose ignores handle > 8). r4 = GLD
GL_CloseH2:
 ldr r0, [r4, #{o['h2']}]
 movs r1, #0xff
 str r1, [r4, #{o['h2']}]
 b GL_fclose

@ states that still hold h2 open: ARMED, SWITCH and DRAIN (in DRAIN the BB may have stream B open and read from it)
GL_HasH2:
 ldr r0, [r4, #{o['state']}]
 cmp r0, #{ST_DRAIN}
 beq hh_yes
 subs r0, r0, #1
 cmp r0, #1
 bhi hh_no
hh_yes:
 movs r0, #1
 bx lr
hh_no:
 movs r0, #0
 bx lr

GL_OnAudioStart:
 push {{r4, lr}}
 {LI('r4', GLD)}
 ldr r0, [r4, #{o['magic']}]
 {LI('r1', MAGIC)}
 cmp r0, r1
 bne oas_init
 bl GL_HasH2
 cbz r0, oas_init
 bl GL_CloseH2
oas_init:
 {LI('r1', MAGIC)}
 str r1, [r4, #{o['magic']}]
 movs r0, #{ST_IDLE}
 str r0, [r4, #{o['state']}]
 str r0, [r4, #{o['stalled']}]
 bl GL_BufReset
 movs r0, #0x22
 movs r1, #7
 {C('OVL_LOAD')}
 pop {{r4, pc}}

GL_LoopHook:
 push.w {{r4, r5, r6, r7, r8, r9, r10, r11, lr}}
 bl GL_Tick
 {J('LOOP_CONT')}

GL_Clamp:
 ldr r0, [r6]
 cmp r0, #0
 beq gc_ret
 ldr r1, [r6, #4]
 cmp r1, r0
 blo gc_ret
 subs r0, r0, #1
 str r0, [r6, #4]
gc_ret:
 bx lr

@ stop the ring prefetch and open the EOF gate (a BB EOF, if any, stays visible to the glue)
GL_Release:
 {LI('r0', GLB)}
 movs r1, #0
 str r1, [r0, #0xc]
 str r1, [r0, #0x10]
 bx lr

GL_Tick:
 push {{r4, r5, r6, r7, lr}}
 {LI('r4', GLD)}
 ldr r0, [r4, #{o['magic']}]
 {LI('r1', MAGIC)}
 cmp r0, r1
 bne gt_ret
 {LI('r6', G['MS'])}
 ldr r6, [r6, #0xc]
 cmp r6, #0
 beq gt_ret
 @ A decoder IRQ can publish a reply after the V3 reader returned WAIT
 @ but before REFILL subscribed to the wakeup. The last DMA interrupt
 @ will not retry an outstanding refill. Request normal service from
 @ the music loop only, never spin or consume the reply in foreground.
 {LI('r0', G['AO'])}
 ldr r1,[r0,#0x10]
 cmp r1,#1
 bne gt_state
 ldr r1,[r0,#0x18]
 cbz r1,gt_state
 ldr r1,[r0,#8]               @ paused or stop pending
 cbnz r1,gt_state
 ldrh r1,[r0,#{G['PLAYST']-G['AO']}]
 cbnz r1,gt_state
 ldr r1,[r4,#{o['state']}]
 cmp r1,#{ST_SWITCH}
 beq gt_state
 {LI('r0',GLB)}
 ldr r1,[r0,#0x10]
 cbnz r1,gt_state
 {LI('r0',G['BBS'])}
 ldr r1,[r0,#0x24]
 cbz r1,gt_state
 ldr r1,[r0,#0x28]
 cbz r1,gt_retry
 ldr r1,[r0,#0x2c]            @ V3 EOF leaves request set
 cbz r1,gt_state
gt_retry:
 {LI('r0', G['VT_PENDSV'])}
 ldr r0,[r0]
 {LI('r1', EXPORT['PendSV'] | 1)}
 cmp r0,r1
 bne gt_state
 {C('PENDSV_SET')}
gt_state:
 ldr r5, [r4, #{o['state']}]
 cmp r5, #{ST_IDLE}
 beq gt_idle
 cmp r5, #{ST_ARMED}
 beq gt_armed
 cmp r5, #{ST_SWITCH}
 beq gt_armed
 cmp r5, #{ST_DRAIN}
 beq gt_clamp
 cmp r5, #{ST_TAIL}
 bne gt_ret
gt_clamp:
 bl GL_Stalled
 cmp r0,#0
 bne gt_timeout
 bl GL_Clamp                    @ DRAIN holds the end-by-time until the factory EOF
 b gt_ret
gt_idle:
 sub.w r0,r4,#{GLD-GLB}
 ldr r0,[r0,#8]                @ previous track is still draining on short songs
 cmp r0,#0
 bne gt_ret
 {idle}
 b gt_ret
gt_armed:
 @ The refill interrupt may already have parked the decoder at EOF.
 @ Validate again here, before replacing the live playlist and handle.
 bl GL_JoinDisabled
 cmp r0,#1
 beq gt_cancel
 {recheck}
 {LI('r0', G['CURH'])}
 ldr r0,[r0]
 ldr r1,[r4,#{o['current']}]
 cmp r0,r1
 bne gt_cancel
 {LI('r0', G['CODEC'])}
 ldr r0,[r0]
 ldr r1,[r4,#{o['codec']}]
 cmp r0,r1
 bne gt_cancel
 {LI('r0', G['PL'])}
 ldr r1,[r0]
 ldr r2,[r4,#{o['pre']+0x1c}]
 cmp r1,r2
 bne gt_cancel
 ldrh r1,[r0,#0xc]
 cmp r1,#1
 beq gt_cancel
 ldr r1,[r6,#0x20]
 cmp r1,#1
 beq gt_cancel
 {LI('r0', G['AB'])}
 ldr r0,[r0]
 cmp r0,#0
 bne gt_cancel
 ldr r0, [r6, #0x1c]
 ldr r1, [r4, #{o['mode']}]
 cmp r0, r1
 bne gt_cancel
 cmp r5,#{ST_SWITCH}
 beq gt_switch
 {LI('r0', G['BBS'])}
 ldr r1, [r0, #0x2c]
 cmp r1, #1
 bne gt_clamp
 ldr r1, [r0, #0x24]
 cmp r1, #1
 bne gt_clamp
gt_switch:
 {at_end}
gt_ready:
 movs r0, #{ST_SWITCH}
 str r0, [r4, #{o['state']}]
 bl GL_Clamp
 bl GL_DoSwitch
 b gt_ret
gt_cancel:
 ldr r0,[r4,#{o['state']}]
 cmp r0,#{ST_SWITCH}
 bne gt_release
 @ Undo GL_EofHook's park so the normal reader receives the real EOF.
 {LI('r0', G['BBS'])}
 movs r1,#0
 str r1,[r0,#0x28]
 movs r1,#1
 str r1,[r0,#0x2c]
 str r1,[r0,#0x24]
gt_release:
 bl GL_CloseH2
 bl GL_Release
 movs r0, #{ST_DRAIN}
 str r0, [r4, #{o['state']}]
 b gt_ret
gt_timeout:
 @ Release the time clamp. DRAIN may still own a decoder file until AudioStop.
 cmp r5,#{ST_ARMED}
 bne gt_unclamp
 bl GL_CloseH2
 movs r0,#{ST_DRAIN}
 str r0,[r4,#{o['state']}]
gt_unclamp:
 bl GL_Release
gt_ret:
 pop {{r4, r5, r6, r7, pc}}

@ Never time out a paused track, an interior rest or queued audio. Counting
@ from duration-1 tolerates a coarse player clock, including tick wrap.
GL_Stalled:
 ldr r0,[r6]
 ldr r1,[r6,#4]
 adds r1,#1
 cmp r1,r0
 blo gs_live
 {LI('r0',G['PLAYST'])}
 ldrh r0,[r0]
 cbnz r0,gs_live
 {LI('r0',GLB)}
 ldr r0,[r0,#8]
 cbnz r0,gs_live
 {LI('r0',G['BBS'])}
 ldr r0,[r0,#0x24]
 cbnz r0,gs_live
 {LI('r0',G['TICKS'])}
 ldr r0,[r0]
 ldr r1,[r4,#{o['stalled']}]
 cbnz r1,gs_check
 str r0,[r4,#{o['since']}]
 movs r1,#1
 str r1,[r4,#{o['stalled']}]
 movs r0,#0
 bx lr
gs_check:
 ldr r1,[r4,#{o['since']}]
 subs r0,r0,r1
 cmp r0,#{STALL_TICKS}
 ite hs
 movhs r0,#1
 movlo r0,#0
 bx lr
gs_live:
 movs r0,#0
 str r0,[r4,#{o['stalled']}]
 bx lr

 .ltorg
GL_ExtSame:
 ldr r0,[r7,#0x1c]
 ldr r1,[r4,#{o['pre'] + 0x1c + 0x1c}]
 eors r0,r1
 lsls r0,#8
 bx lr

GL_SnapPre:
 add.w r0, r4, #{o['pre']}
 {LI('r1', SNAP_BASE)}
 movw r2, #{SNAP_LEN:#x}
 {J('MEMCPY')}

GL_RestorePre:
 {LI('r0', SNAP_BASE)}
 add.w r1, r4, #{o['pre']}
 movw r2, #{SNAP_LEN:#x}
 {J('MEMCPY')}

GL_JoinDisabled:
 {allow_trim}
want_preference:
 {LI('r0', PREFERENCE) if gapless else 'movs r0,#1'}
 {'ldrb r0,[r0]' if gapless else ''}
 bx lr

GL_TryArm:
 push {{r4, r5, r6, r7, lr}}
 sub sp, #12
 bl GL_JoinDisabled
 cmp r0, #1
 beq ta_ret
 {LI('r0', G['PLAYST'])}
 ldrh r0, [r0]
 cmp r0, #0
 bne ta_ret
 {LI('r0', G['AO'])}
 ldrh r1, [r0, #8]
 cmp r1, #0
 bne ta_ret
 ldrh r1, [r0, #0xa]
 cmp r1, #0
 bne ta_ret
 {LI('r0', G['CODEC'])}
 ldr r0, [r0]
 {LI('r7', G['PL'])}
 cmp r0, #0
 bne ta_lossless
 @ V3 codec 0 also handles MPEG layer I/II. Only join stereo MP3.
 ldrh r0, [r7, #0x1c]
 movw r1, #0x504d
 cmp r0, r1
 bne ta_ret
 ldrb r0, [r7, #0x1e]
 cmp r0, #0x33
 bne ta_ret
 ldr r0, [r6, #0x10]
 cmp r0, #2
 bne ta_ret
 ldr r0, [r6, #0x9c]
 cmp r0, #16
 bne ta_ret
 b ta_c_ok
ta_lossless:
 cmp r0, #3
 beq ta_c_ok
 cmp r0, #6
 bne ta_ret
 {checks}
ta_c_ok:
 ldr r0, [r7, #0x44]
 cmp r0, #0
 bne ta_ret
 {LI('r0', G['AB'])}
 ldr r0, [r0]
 cmp r0, #0
 bne ta_ret
 ldrh r0, [r7, #0xc]
 cmp r0, #1
 beq ta_ret
 ldr r0, [r6, #0x20]
 cmp r0, #1
 beq ta_ret
 ldrh r0, [r7, #2]
 ldrh r1, [r7]
 cmp r0, r1
 bhs ta_ret
 ldr r0, [r6, #0x1c]
 cmp r0, #9
 bhi ta_ret
 movw r1, #0x2dd
 lsrs r1, r1, r0
 lsls r1, r1, #31
 beq ta_ret
 ldr r0, [r6]
 ldr r1, [r6, #4]
 cmp r1, r0
 bhs ta_ret
 subs r0, r0, r1
 movw r1, #{TRIM_WINDOW_MS if trim else ARM_MS}
 cmp r0, r1
 bhi ta_ret
 movw r0, #0x1db
 {C('CheckMsg')}
 cmp r0, #0
 bne ta_ret
 ldr r0, [r6, #0x1c]
 str r0, [r4, #{o['mode']}]
 ldr r0, [r6, #8]
 str r0, [r4, #{o['rate']}]
 ldr r0, [r6, #0x9c]
 str r0, [r4, #{o['bps']}]
 ldr r0, [r6, #0x10]
 str r0, [r4, #{o['ch']}]
 bl GL_SnapPre
 ldr r0, [r6, #0x1c]
 movs r1, #0xd
 lsrs r1, r1, r0
 lsls r1, r1, #31
 beq ta_m2
 movs r1, #2
 strh r1, [r7, #0xa]
 b ta_step
ta_m2:
 movs r1, #0x90
 lsrs r1, r1, r0
 lsls r1, r1, #31
 beq ta_step
 movs r1, #3
 strh r1, [r7, #0xa]
ta_step:
 mov r0, r7
 movs r1, #1
 {C('SELSTEP')}
 ldrh r0, [r7, #2]
 ldrh r1, [r4, #{o['pre'] + 0x1c + 2}]
 adds r1, r1, #1
 cmp r0, r1
 bne ta_restore
 ldr r0, [r7, #0x44]
 cmp r0, #0
 bne ta_restore
 movs r2,#0
 bl GL_ExtSame
 {choose_codec}
 ldrb r0, [r7, #0x5c]
 ldrb r1, [r4, #{o['pre'] + 0x1c + 0x5c}]
 cmp r0, r1
 bne ta_restore
 add.w r0, r4, #{o['post']}
 {LI('r1', SNAP_BASE)}
 movw r2, #{SNAP_LEN:#x}
 {C('MEMCPY')}
 {LI('r5', G['DRIVE'])}
 ldrb r0, [r5]
 str r0, [r4, #{o['drv']}]
 ldrb r0, [r7, #0x5c]
 strb r0, [r5]
 ldrh.w r0, [r7, #0xf2]
 movs r3, #3
 cmp r0, #10
 bne ta_m8
 movs r3, #1
 b ta_open
ta_m8:
 cmp r0, #8
 bne ta_open
 movs r3, #2
ta_open:
 str r3,[r4,#{o['file_type']}]
 {LI('r0', G['NAMEBUF'])}
 str r0, [sp]
 add.w r0, r7, #0x14
 ldr r1, [r7, #0x34]
 ldr r2, [r7, #0x38]
 subs r2, r2, #1
 {C('FOPEN')}
 cmp r0, #8
 bhs ta_restore_drv
 {LI('r1',G['CURH'])}
 ldr r1,[r1]
 cmp r0,r1
 beq ta_restore_drv
 str r1,[r4,#{o['current']}]
 str r0, [r4, #{o['h2']}]
 {LI('r1', G['CODEC'])}
 ldr r1, [r1]
 str r1,[r4,#{o['codec']}]
 {check_header}
 cmp r1, #3
 beq ta_nosniff
 add.w r0, r7, #0x1c
 ldr r1, [r4, #{o['h2']}]
 {C('SNIFF')}
 bl GL_ExtSame
 bne ta_close_restore
ta_nosniff:
 ldr r1, [r4, #{o['drv']}]
 strb r1, [r5]
 ldr r0, [r4, #{o['h2']}]
 movw r1, #0x27e
 {LI('r2', G['FTAB'])}
 mla r2, r0, r1, r2
 ldr r1, [r2, #0x10]
 str r1, [r4, #{o['size']}]
 ldr r1, [r2, #0x20]
 {check_position}
 str r1, [r4, #{o['pos']}]
 bl GL_RestorePre
 sub.w r1,r4,#{GLD-GLB}
 {LI('r2', G['CODEC'])}
 ldr r2, [r2]
 cmp r2, #0
 ite eq
 moveq.w r2, #{MP3_EXTRA}
 movne r2, #0
 str r2, [r1, #0x28]
 movs r0, #{ST_ARMED}
 str r0, [r4, #{o['state']}]
 movs r2,#0
 str r2,[r1,#0x50]
 str r0, [r1, #0xc]             @ GLB.pf_en = 1 (the ring starts to fill)
 b ta_ret
ta_close_restore:
 ldr r0, [r4, #{o['h2']}]
 bl GL_fclose
ta_restore_drv:
 ldr r1, [r4, #{o['drv']}]
 strb r1, [r5]
ta_restore:
 bl GL_RestorePre
 movs r0, #{ST_DISABLED}
 str r0, [r4, #{o['state']}]
ta_ret:
 add sp, #12
 pop {{r4, r5, r6, r7, pc}}

 .ltorg
GL_Park:
 .byte 0xef,0xf3,0x10,0x83   @ mrs r3, primask
 cpsid i
 movs r0, #0
 str r0, [r5, #0x24]
 str r0, [r5, #0x2c]
 movs r0, #1
 str r0, [r5, #0x28]
 .byte 0x83,0xf3,0x10,0x88   @ msr primask, r3
 bx lr

@ switch: no BASEPRI; GLB.eof gate; format checked before TI is touched
GL_DoSwitch:
 push {{r4, r5, r6, r7, lr}}
 sub sp, #4
 sub.w r6,r4,#{GLD-GLB}
 movs r0, #1
 str r0, [r6, #0x10]            @ GLB.eof = 1: the shim serves only the ring (or returns 2); prefetch stopped
 {LI('r5', G['BBS'])}
 bl GL_Park
 {C('CLOSE_CODEC')}
 {load_codec}
 ldr r0, [r6, #0x28]
 cbz r0, ds_init
 {LI('r1', MP3_ID3_BYTES)}
 movs r0, #0
 str r0, [r1]                   @ do not skip the previous track's ID3 bytes again
ds_init:
 {LI('r7', G['INITBLK'])}
 movs r0, #0
 str r0, [r7]
 str r0, [r7, #4]
 str r0, [r7, #8]
 str r0, [r7, #0xc]
 str r0, [r7, #0x10]
 str r0, [r7, #0x14]
 ldr r0, [r4, #{o['h2']}]
 strb r0, [r7]
 ldr r0, [r4, #{o['size']}]
 str r0, [r7, #4]
 ldr r0, [r4, #{o['pos']}]
 str r0, [r7, #8]
 {C('SEND65')}
 {C('OPEN')}                    @ glue cmd 8 -> A2B ch1 1, waits for msg 3 (1 = ok)
 mov r7, r0
 bl GL_Park                     @ gate msg 3 until the new format is checked
 cmp r7, #1
 bne ds_fail
 {after_open}
ds_format:
 ldr r1, [r5, #0x10]            @ BBS[4] rate
 ldr r2, [r4, #{o['rate']}]
 cmp r1, r2
 bne ds_fail
 ldr r1, [r5, #0x0c]            @ BBS[3] bits
 ldr r2, [r4, #{o['bps']}]
 cmp r1, r2
 bne ds_fail
 ldr r1, [r5, #0x14]            @ BBS[5] channels
 ldr r2, [r4, #{o['ch']}]
 cmp r1, r2
 bne ds_fail
 ldr r1, [r5, #4]               @ BBS[1] duration
 cmp r1, #0
 beq ds_fail
 {LI('r0', G['MS'])}
 ldr r0, [r0, #0xc]
 str r1, [r0]                   @ TI[0] = duration (same rate/bits/channels: TI stays valid)
 ldr r1, [r5, #8]
 str r1, [r0, #0xc]             @ TI bitrate
 movs r1, #0
 str r1, [r5]                   @ BBS[0] = 0 (stale position after the reopen)
 bl GL_Mp3Prepare
 ldr r0, [r6, #0x28]            @ MP3 only: open already decoded the first PCM block
 cbz r0, ds_kick
 ldr r0, [r5, #0x1c]
 cbz r0, ds_kick
 ldr r0, [r5, #0x20]
 cbz r0, ds_kick
 str r1, [r5, #0x28]            @ the first reply belongs to the new stream
 movs r0, #1
 str r0, [r5, #0x24]
 b ds_drain
ds_kick:
 bl send_decode
ds_drain:
 {'bl GL_SealTail' if trim else ''}
 @ Publish B only after validation. Keep decoding behind A while it drains.
 @ If A already ran out, leave B in the mailbox for the normal reader.
 ldr r0,[r6,#8]
 cmp r0,#8
 ite hi
 movhi r0,#{HEAD_BLOCKS+2}
 movls r0,#0
 str r0,[r6,#0xc]
 bl GL_Commit
 b ds_ret
ds_fail:
 @ h2 is NOT closed here: with the open done and a different format the BB has stream B open and still
 @ reads from h2 (read-ahead); closing it now would leave RPCs on a closed handle (or one reused by the
 @ next track). AudioStop closes the codec and then GL_CloseAll closes h2.
 movs r0, #{ST_DRAIN}
 str r0, [r4, #{o['state']}]
 movs r0, #1
 str r0, [r5, #0x24]            @ BB "ready + EOF": the glue returns 0 once the ring is empty
 str r0, [r5, #0x2c]
 {'bl GL_EndTail' if trim else ''}
 bl GL_Release
 {C('PENDSV_SET')}
ds_ret:
 add sp, #4
 pop {{r4, r5, r6, r7, pc}}

GL_Commit:
 push {{r4, r5, r6, r7, lr}}
 sub sp, #4
 {LI('r5', G['CURH'])}
 ldr r0, [r5]
 bl GL_fclose
 ldr r0, [r4, #{o['h2']}]
 str r0, [r5]
 {LI('r0', SNAP_BASE)}
 add.w r1, r4, #{o['post']}
 movw r2, #{SNAP_LEN:#x}
 {C('MEMCPY')}
 {LI('r7', G['PL'])}
 ldrb r0, [r7, #0x5c]
 {LI('r1', G['DRIVE'])}
 strb r0, [r1]
 @ The new handle, playlist and drive are now committed. Let the refill
 @ interrupt queue B while the foreground reads metadata and lyrics.
 movs r0, #{ST_IDLE}
 str r0, [r4, #{o['state']}]
 str r0, [r4, #{o['stalled']}]
 str r0, [r6, #0x10]
 {C('PENDSV_SET')}
 ldr r2,[r4,#{o['file_type']}]
 ldr r0, [r7, #0x34]
 ldr r1, [r7, #0x38]
 subs r1, r1, #1
 {LI('r3', G['META_BUF'])}
 {C('META')}
 {C('LYRICS')}
 {LI('r0', G['MS'])}
 movs r1, #0
 str r1, [r0, #8]
 str r1, [r0, #0x10]
 ldr r0, [r0, #0xc]
 str r1, [r0, #4]
 {LI('r0', G['W'])}
 str r1, [r0]
 str r1, [r0, #8]
 {LI('r0', 0x0300C141)}
 strb r1, [r0]
 {LI('r0', 0x0300C130)}
 movs r2, #2
 str r2, [r0]
 {LI('r0', 0x0300C170)}
 ldr r2, [r0]
 {LI('r0', 0x0300C12C)}
 str r2, [r0]
 movs r0, #0xf7
 {C('SendMsg')}
 movs r0, #0x23
 {C('SendMsg')}
 mov.w r0, #0x110
 {C('SendMsg')}
 movs r0, #0x39
 {C('SendMsg')}
 add sp, #4
 pop {{r4, r5, r6, r7, pc}}

@ refill EOF branch (s00 0x030643ea -> GL_EofHook), refill frame intact: r7 = AO
 .ltorg
GL_EofHook:
 {LI('r0', GLD)}
 ldr r1, [r0, #{o['magic']}]
 {LI('r2', MAGIC)}
 cmp r1, r2
 bne eh_orig
 ldr r1, [r0, #{o['state']}]
 subs r1, r1, #1
 cmp r1, #1
 bhi eh_orig
 {LI('r2', G['BBS'])}
 ldr r3, [r2, #0x2c]
 cmp r3, #1
 bne eh_orig
 movs r3, #0
 str r3, [r2, #0x24]
 str r3, [r2, #0x2c]
 movs r3, #1
 str r3, [r2, #0x28]
 movs r1, #{ST_SWITCH}
 str r1, [r0, #{o['state']}]
 str r3, [r7, #0x18]
 add sp, #0x104
 pop.w {{r4, r5, r6, r7, r8, r9, pc}}
eh_orig:
 {LI('r0', G['CURH'])}
 ldr r0, [r0]
 {J('REFILL_CONT')}

@ AudioStop -> CloseAll + fclose(h2) + IDLE state + ring cleared + PendSV vector given back
GL_CloseAll:
 push {{r4, lr}}
 {C('FILE_CLOSEALL')}
 {LI('r4', GLD)}
 ldr r0, [r4, #{o['magic']}]
 {LI('r1', MAGIC)}
 cmp r0, r1
 bne ca_ring
 bl GL_HasH2
 cbz r0, ca_idle
 bl GL_CloseH2
ca_idle:
 movs r0, #{ST_IDLE}
 str r0, [r4, #{o['state']}]
ca_ring:
 bl GL_BufReset
 pop.w {{r4, lr}}
 b.w GL_RestoreVec

@ =====================================================================================
@ Pre-buffer (ring in 2 segments)
@ =====================================================================================
GL_PendSV:
 push {{r4, lr}}
 {LI('r0', G['AO'])}
 ldr r1, [r0, #0x10]
 cmp r1, #1
 bne pv_skip
 {C('REFILL')}
pv_skip:
 bl GL_Prefetch
 pop {{r4, pc}}

GL_ShimWav:
 {LI('r12', GLUE_WAV)}
 b GL_Shim
GL_ShimFlac:
 {LI('r12', GLUE_FLAC)}
GL_Shim:
 cmp r0, #10
 beq sh_10
 bx r12
sh_10:
 push {{r4-r8, lr}}
 mov r8, r12
 mov r6, r1
 mov r7, r2
 {LI('r4', GLB)}
 @ The factory AudioStart discards its first MP3 packet to prime the DAC
 @ and refill then mutes three more. Feed the four warmup slots silence
 @ without advancing the decoder. A gapless reopen never calls AudioStart.
 {LI('r1', 0x0308214b)}
 cmp lr,r1
 bne sh_check_prime
 {LI('r1', G['BBS'])}
 ldr r0,[r1]
 cmp r0,#0
 bne sh_direct
 ldr r0,[r1,#0xc]
 cmp r0,#16
 bne sh_direct
 ldr r0,[r1,#0x14]
 cmp r0,#2
 bne sh_direct
 {LI('r1', G['CODEC'])}
 ldr r1,[r1]
 cmp r1,#3
 beq sh_other
 cmp r1,#6
 beq sh_other
 cmp r1,#0
 bne sh_direct
 {LI('r1', G['PL'])}
 ldrh r0,[r1,#0x1c]
 movw r2,#0x504d
 cmp r0,r2
 bne sh_direct
 ldrb r0,[r1,#0x1e]
 cmp r0,#0x33
 bne sh_direct
 {LI('r1', G['BBS'])}
 ldr r0,[r1,#0x24]
 cmp r0,#1
 bne sh_direct
 ldr r5,[r1,#0x20]
 cbz r5,sh_again
 cmp.w r5,#1152
 bhi sh_again
 movs r0,#4
 str r0,[r4,#0x18]
 movs r0,#1
 {'str r0,[r4,#0x2c]' if trim else ''}
 b sh_check_prime
sh_other:
 @ Let both native startup buffers and the first DMA refill complete.
 @ Earlier asynchronous skips can reuse an input buffer while the WAV
 @ decoder is still reading it. Stop scanning at any audible refill.
 movs r0,#3
 {'str r0,[r4,#0x2c]' if trim else ''}
 b sh_direct
sh_check_prime:
 ldr r0,[r4,#0x18]
 cbz r0,sh_again
 {LI('r1', G['BBS'])}
 ldr r5,[r1,#0x20]
 subs r0,#1
 str r0,[r4,#0x18]
 movs r3,#0
 b sh_blk
sh_again:
 {'bl GL_DiscardSuffix' if trim else ''}
 ldr r0, [r4, #8]
 cbnz r0, sh_pop
 ldr r0, [r4, #0x10]
 cbz r0, sh_fwd
 ldr r0, [r4, #0x1c]
 adds r0, r0, #1
 str r0, [r4, #0x1c]
 movs r0, #2
 pop {{r4-r8, pc}}
sh_fwd:
 @ A slow decoder can run out of queued data before the head budget ends.
 ldr r0,[r4,#0xc]
 cmp r0,#2
 itt hi
 movhi r0,#0
 strhi r0,[r4,#0xc]
 bl GL_Mp3Skip
 {'b GL_TryHead' if trim else ''}
sh_direct:
 mov r12, r8
 movs r0, #10
 mov r1, r6
 mov r2, r7
 movs r3, #0
 @ Use the decoder's complete block, including the first block after reopen.
 pop.w {{r4-r8, lr}}
 bx r12
sh_pop:
 @ A previous output may have borrowed part of the next MP3 packet.
 @ Its header is consumed and the read cursor points at the remaining PCM.
 ldr r5,[r4,#0x58]
 cbz r5,sh_header
 movs r0,#0
 str r0,[r4,#0x58]
 lsls r3,r5,#2
 b sh_blk
sh_header:
 sub sp, #8
 mov r0, sp
 movs r1, #8
 movs r2, #1
 bl ring_xfer
 ldr r5, [sp]
 ldr r3, [sp, #4]
 add sp, #8
 adds r0, r5, #1
 bne sh_blk
 movs r0, #1
 str r0, [r4, #0x14]
 b sh_again
sh_blk:
 {LI('r0', G['TOGGLE'])}
 ldrb r1, [r0]
 cbnz r1, sh_b
 movs r1, #1
 strb r1, [r0]
 {LI('r0', G['BUF_A'])}
 b sh_cp
sh_b:
 movs r1, #0
 strb r1, [r0]
 {LI('r0', G['BUF_B'])}
sh_cp:
 str r0, [r6]
 str r5, [r7]
 cbnz r3,sh_data
 @ A zero payload length is a silent stereo block. Reconstruct it when
 @ it precedes more music, preserving rests and the exact sample count.
 lsls r1,r5,#2
 bl 0x03057a50
 movs r0,#1
 pop {{r4-r8,pc}}
sh_data:
 mov r1, r3
 movs r2, #1
 bl ring_xfer
 @ V3 gives the next refill only the playback time of this block.
 @ A 47-sample head lasts ~1 ms. Pack short MP3 records into the same
 @ DMA buffer across EOF, preserving every sample and toggling only once.
 ldr r0,[r4,#0x28]
 cmp r0,#0
 beq sh_done
sh_more:
 cmp.w r5,#{MP3_FRAMES}
 bhs sh_done
 ldr r0,[r4,#8]
 cmp r0,#8
 blo sh_done
 ldr r8,[r4]
 sub sp,#8
 mov r0,sp
 movs r1,#8
 movs r2,#1
 bl ring_xfer
 pop {{r0,r1}}
 cmn r0,#1
 bne sh_audio
 movs r0,#1
 str r0,[r4,#0x14]
 b sh_more
sh_audio:
 @ Never consume a compressed silent record as if it contained PCM.
 cbz r1,sh_restore
 adds r3,r0,r5
 cmp.w r3,#{MP3_FRAMES}
 bls sh_append
 cmp.w r5,#{MIN_REFILL}
 bhs sh_restore
 @ A small head followed by a full packet won't fit in 9 KiB. Split
 @ the pair into two substantial transfers, the first aligned for EQ.
 lsrs r2,r3,#7
 lsls r2,r2,#6
 subs r0,r3,r2
 str r0,[r4,#0x58]
 subs r1,r2,r5
 lsls r1,r1,#2
 mov r3,r2
sh_append:
 ldr r0,[r6]
 add.w r0,r0,r5,lsl #2
 mov r5,r3
 str r5,[r7]
 movs r2,#1
 bl ring_xfer
 ldr r0,[r4,#0x58]
 cmp r0,#0
 beq sh_more
 b sh_done
sh_restore:
 str r8,[r4]
 ldr r0,[r4,#8]
 adds r0,#8
 str r0,[r4,#8]
sh_done:
 movs r0, #1
 pop {{r4-r8, pc}}

 .ltorg
GL_Prefetch:
 push {{r4-r8, lr}}
 {LI('r4', GLB)}
 ldr r0, [r4, #0x0c]
 cbz r0, pf_ret
 @ B reads must use the committed file. A pending refill can interrupt
 @ GL_Commit while V3 still owns A's old file and metadata buffers.
 cmp r0,#2
 bls pf_gate_ok
 add.w r1,r4,#{GLD-GLB}
 ldr r0,[r1,#4]
 cbnz r0,pf_ret
pf_gate_ok:
 ldr r0, [r4, #0x10]
 cbnz r0, pf_ret
 {LI('r5', G['AO'])}
 ldrh r0, [r5, #8]
 cbnz r0, pf_ret
 {LI('r6', G['BBS'])}
pf_loop:
 @ Sample request first. The IRQ publishes ready=1 and request=0
 @ together, so a reply between loads cannot trigger a second decode.
 ldr r1, [r6, #0x28]
 ldr r0, [r6, #0x24]
 cmp r0, #1
 beq pf_ready
 cbnz r1, pf_wait
 movs r0, #1
 str r0, [r6, #0x28]
 bl send_decode
pf_wait:
 movs r0, #1
 str r0, [r5, #0x18]
 @ If the reply beat the subscription, handle it in this pass.
 ldr r0, [r6, #0x24]
 cbnz r0, pf_ready
pf_ret:
 pop {{r4-r8, pc}}
pf_ready:
 {LI('r8', RSIZE)}
 ldr r0, [r4, #0x28]
 add r8, r0
 ldr r0, [r4, #8]
 sub r8, r8, r0
 ldr r0, [r6, #0x2c]
 cmp r0, #1
 bne pf_block
 @ A very short B may already be at EOF. Leave its EOF for the reader.
 ldr r0,[r4,#0xc]
 cmp r0,#2
 bls pf_tail_eof
 movs r0,#0
 str r0,[r4,#0xc]
 b pf_ret
pf_tail_eof:
 {'b GL_TailEof' if trim else ''}
pf_marker:
 cmp r8, #8
 blo pf_ret
 sub sp, #8
 mvn r0, #0
 str r0, [sp]
 movs r0, #0
 str r0, [sp, #4]
 mov r0, sp
 movs r1, #8
 movs r2, #0
 bl ring_xfer
 add sp, #8
 movs r0, #1
 str r0, [r4, #0x10]
 b pf_ret
pf_block:
 bl GL_Mp3SkipPf
 ldr r7, [r6, #0x20]
 @ Only the native FLAC reader can split an oversized decoder reply.
 @ Leave the reply in the mailbox for it, even with bad STREAMINFO.
 cmp.w r7,#{OUTPUT_FRAMES}
 bhi pf_ret
 {'bl GL_StageHead' if trim else ''}
 ldr r0,[r4,#0x28]
 cbz r0,pf_size
 cmp.w r7,#1152
 bhi pf_ret
pf_size:
 ldr r0, [r6, #0x0c]
 mul r0, r0, r7
 adds r0, r0, #15               @ round up (24 bits with an odd frame count lost 2 bytes)
 lsrs r0, r0, #4
 lsls r0, r0, #2
 {'bl GL_PackSilent' if trim else ''}
 adds r1, r0, #8
 cmp r8, r1
 blo pf_ret
 ldr r1, [r6, #0x1c]
 {'bl GL_MatchEdges' if trim else ''}
 sub sp, #16
 str r7, [sp]
 str r0, [sp, #4]
 str r1, [sp, #8]
 movs r0, #0
 str r0, [r6, #0x24]
 movs r0, #1
 str r0, [r6, #0x28]
 mov r0, sp
 movs r1, #8
 movs r2, #0
 bl ring_xfer
 ldr r0, [sp, #8]
 ldr r1, [sp, #4]
 movs r2, #0
 bl ring_xfer
 add sp, #16
 ldr r0,[r4,#0xc]
 cmp r0,#2
 bls pf_kick
 subs r0,#1
 cmp r0,#2
 it eq
 moveq r0,#0
 str r0,[r4,#0xc]
pf_kick:
 @ the kick (cmd 4) goes AFTER the copy and a short pause. Right after msg 5 the BB WAV codec starts an
 @ asynchronous read (RPC 0x6b) and goes back to its loop; a cmd 4 before the reply makes it decode the
 @ stale input buffer. During the pause the RPC IRQ (priority 0) preempts this PendSV and is served
 @ before the kick. The factory firmware never sends cmd 4 this early (only in the refill, ~1 block later).
 movs r0, #{KICK_US}
 {C('DelayUs')}
 bl send_decode
 ldr r0,[r4,#0xc]
 cmp r0,#0
 beq pf_ret
 b pf_loop

send_decode:
 push {{r4, lr}}
 movs r0, #4
 movs r1, #0
 movs r2, #1
 {C('MBX_CMD')}
 movs r0, #0
 movs r1, #0
 movs r2, #1
 {C('MBX_DAT')}
 pop {{r4, pc}}

 .ltorg
GL_BufReset:
 {LI('r0', GLB)}
 movs r1, #{GLB_SZ}
 {J('ZERO')}

{trim_source() if trim else ''}
 .ltorg
{chain}

 .ltorg
@ give the vector back only if it is still GL_PendSV (do not overwrite another task's PendSV, e.g. s14)
GL_RestoreVec:
 {LI('r0', G['VT_PENDSV'])}
 ldr r1, [r0]
 {LI('r2', EXPORT['PendSV'] | 1)}
 cmp r1, r2
 it ne
 bxne lr
 movs r0, #14
 {LI('r1', F['REFILL'] | 1)}
 {J('SETVEC')}

@ ring_xfer(ptr r0, len r1, dir r2): dir 0 = push (ptr -> ring), 1 = pop (ring -> ptr)
@ Two common segments and two MP3-only segments, separated by live buffers.
ring_xfer:
 push {{r3-r11, lr}}
 {LI('r4', GLB)}
 mov r5, r0
 mov r6, r1
 mov r9, r2
 ldr r0, [r4, #8]
 cmp r9, #0
 ite eq
 addeq r0, r0, r6
 subne r0, r0, r6
 str r0, [r4, #8]
 eor r10, r9, #1
 ldr r7, [r4, r10, lsl #2]
 {LI('r8', RSIZE)}
 ldr r0, [r4, #0x28]
 add r8, r0
rx_loop:
 cmp r6, #0
 beq rx_done
 {LI('r12', SEG1)}
 cmp r7, r12
 bhs rx_seg2
 {LI('r3', RING1)}
 mov r11, r12
 b rx_go
rx_seg2:
 {LI('r11', RSIZE)}
 cmp r7, r11
 bhs rx_mp3
 {LI('r3', RING2 - SEG1)}
 b rx_go
rx_mp3:
 {LI('r11', RSIZE + MP3_SEG)}
 cmp r7, r11
 bhs rx_mp3_b
 {LI('r3', MP3_RING_A - RSIZE)}
 b rx_go
rx_mp3_b:
 {LI('r3', MP3_RING_B - RSIZE - MP3_SEG)}
 mov r11, r8
rx_go:
 sub r2, r11, r7
 cmp r2, r6
 it hi
 movhi r2, r6
 add r3, r3, r7
 cmp r9, #0
 ite eq
 moveq r0, r3
 movne r0, r5
 ite eq
 moveq r1, r5
 movne r1, r3
 add r5, r5, r2
 sub r6, r6, r2
 add r7, r7, r2
 bl hcopy
 cmp r7, r8
 bne rx_loop
 movs r7, #0
 b rx_loop
rx_done:
 str r7, [r4, r10, lsl #2]
 pop {{r3-r11, pc}}

hcopy:
 cbz r2, hc_done
hc_loop:
 ldrh r3, [r1], #2
 strh r3, [r0], #2
 subs r2, r2, #2
 bne hc_loop
hc_done:
 bx lr
 .ltorg
gl_end:
 bx lr
"""


def trim_source():
    """Boundary-only PCM filtering. Never estimate silence from time or tags."""
    import gapless_flac
    return f"""
@ Keep the normal single-track decoder when the next file is
@ incompatible or this is the last file. Use prefetch solely
@ for end-of-file lookahead, without opening another file or changing
@ the native next-track policy. r4 = GLD, r6 = track information.
GL_TryTail:
 ldr r0,[r4,#4]
 cmp r0,#{ST_ARMED}
 beq tt_ret
 ldr r0,[r6]
 ldr r1,[r6,#4]
 subs r0,r0,r1
 bls tt_ret
 movw r1,#{TRIM_WINDOW_MS}
 cmp r0,r1
 bhi tt_ret
 {LI('r0',G['PLAYST'])}
 ldrh r0,[r0]
 cbnz r0,tt_ret
 {LI('r0',G['AO'])}
 ldr r0,[r0,#8]
 cbnz r0,tt_ret
 {LI('r0',G['AB'])}
 ldr r0,[r0]
 cbnz r0,tt_ret
 {LI('r0',G['PL'])}
 ldr r0,[r0,#0x44]
 cbnz r0,tt_ret
 {LI('r0',G['CODEC'])}
 ldr r0,[r0]
 cmp r0,#3
 beq tt_format
 cmp r0,#6
 bne tt_mp3
 {LI('r1',gapless_flac.INFO)}
 ldr r1,[r1,#12]
 cmp.w r1,#{OUTPUT_FRAMES}
 bhi tt_ret
 b tt_format
tt_mp3:
 cbnz r0,tt_ret
 {LI('r1',G['PL'])}
 ldrb r1,[r1,#0x1e]
 cmp r1,#0x33
 bne tt_ret
tt_format:
 ldr r1,[r6,#0x10]
 cmp r1,#2
 bne tt_ret
 ldr r1,[r6,#0x9c]
 cmp r1,#16
 bne tt_ret
 {LI('r1',GLB)}
 movs r0,#{ST_TAIL}
 str r0,[r4,#4]
 movs r0,#2
 str r0,[r1,#0xc]
tt_ret:
 bx lr

@ Input r1 = decoder status. Return 1 only for a valid, fully silent
@ stereo s16 buffer. One nonzero sample in either channel keeps it all.
GL_ZeroBlock:
 movs r0,#0
 ldr r2,[r1,#0xc]
 cmp r2,#16
 bne zb_ret
 ldr r2,[r1,#0x14]
 cmp r2,#2
 bne zb_ret
 ldr r2,[r1,#0x20]
 cbz r2,zb_ret
 cmp.w r2,#4608
 bhi zb_ret
 ldr r3,[r1,#0x1c]
 cbz r3,zb_ret
zb_loop:
 ldr r12,[r3],#4
 cmp r12,#0
 bne zb_ret
 subs r2,#1
 bne zb_loop
 movs r0,#1
zb_ret:
 bx lr

@ Only advance past complete leading zero blocks. Stop scanning at the
@ first sound, even for a single quiet sample. Request one block at a
@ time using the normal async refill protocol. Never spin in an IRQ.
GL_TryHead:
 ldr r0,[r4,#0x2c]
 cmp r0,#0
 beq sh_direct
 {LI('r1',G['BBS'])}
 ldr r0,[r1,#0x24]
 cmp r0,#1
 bne sh_direct
 ldr r0,[r1,#0x2c]
 cmp r0,#0
 bne th_end
 ldr r0,[r1]
 movw r2,#{TRIM_WINDOW_MS}
 cmp r0,r2
 bhi th_end
 bl GL_ZeroBlock
 cbz r0,th_end
 ldr r2,[r4,#0x2c]
 cmp r2,#2
 bhs th_prime
 movs r0,#0
 str r0,[r1,#0x24]
 movs r0,#1
 str r0,[r1,#0x28]
 movs r0,#{KICK_US}
 bl {F['DelayUs']:#x}
 bl send_decode
 movs r0,#2
 pop {{r4-r8,pc}}
th_prime:
 subs r0,r2,#1
 str r0,[r4,#0x2c]
 b sh_direct
th_end:
 movs r0,#0
 str r0,[r4,#0x2c]
 b sh_direct

@ Run-length storage for digital silence: the normal eight-byte header
@ still holds the exact stereo frame count. No payload is needed. A later
@ nonzero block invalidates the entire candidate suffix, so an interior
@ rest will be reconstructed on playback. r8 = available ring bytes.
GL_PackSilent:
 ldr r1,[r4,#0xc]
 cmp r1,#2
 it hi
 bxhi lr
 cmp r8,#8
 it lo
 bxlo lr
 push {{r0,lr}}
 mov r1,r6
 bl GL_ZeroBlock
 cbz r0,ps_sound
 ldr r1,[r4,#0x30]
 adds r1,#8
 str r1,[r4,#0x30]
 movs r0,#0
 str r0,[sp]
 pop {{r0,pc}}
ps_sound:
 str r0,[r4,#0x30]
 pop {{r0,pc}}

GL_TailEof:
 ldr r0,[r4,#0xc]
 cmp r0,#2
 bne te_join
 movs r0,#1
 str r0,[r4,#0x34]
 movs r0,#0
 str r0,[r4,#0xc]
 b pf_ret
te_join:
 cmp r8,#8
 blo pf_ret
 ldr r0,[r4,#0x30]
 @ Always retire the marker itself before staging B.
 adds r0,#8
 str r0,[r4,#0x30]
 b pf_marker

@ A join can also see decoder EOF before the ring's EOF marker.
@ Remove only A's confirmed, still-queued silent suffix. Rewind the writer
@ (+4), never the reader (+0). PendSV may have consumed part during OPEN.
GL_SealTail:
 .byte 0xef,0xf3,0x10,0x83   @ mrs r3, primask
 cpsid i
 ldr r0,[r6,#8]
 ldr r1,[r6,#0x30]
 cmp r1,r0
 it hi
 movhi r1,r0
 subs r0,r0,r1
 push {{r4,lr}}
 mov r4,r6
 bl edge_writer
 pop.w {{r4,lr}}
 movs r0,#0
 str r0,[r6,#0x30]
 str r0,[r6,#0x34]
 movs r0,#1
 str r0,[r6,#0x2c]
 .byte 0x83,0xf3,0x10,0x88   @ msr primask, r3
 bx lr

@ Consume silent B replies while A is still audible. These do not spend
@ the budget for playable B blocks. Never include B in A's suffix count.
GL_StageHead:
 ldr r0,[r4,#0xc]
 cmp r0,#2
 bls stage_ret
 ldr r0,[r4,#0x2c]
 cbz r0,stage_ret
 ldr r0,[r6]
 movw r1,#{TRIM_WINDOW_MS}
 cmp r0,r1
 bhi stage_play
 mov r1,r6
 push {{r1,lr}}
 bl GL_ZeroBlock
 pop.w {{r1,lr}}
 cbz r0,stage_play
 movs r0,#0
 ldr r1,[r4,#0x28]
 cbz r1,stage_skip
 str r0,[r4,#0x50]
stage_skip:
 str r0,[r6,#0x24]
 movs r0,#1
 str r0,[r6,#0x28]
 b pf_kick
stage_play:
 movs r0,#0
 str r0,[r4,#0x2c]
stage_ret:
 bx lr

@ Uncompensated stereo MP3 can have short, nonzero encoder residue on
@ both sides of a continuous recording. Inspect at most two tail packets
@ and one head packet. No edits unless BOTH abrupt edges are still in
@ the queue and the two loud samples match on both channels.
@ r0 = bytes, r1 = PCM, r7 = frames. Run only after the space check.
 .ltorg
GL_MatchEdges:
 ldr r2,[r4,#0xc]
 cmp r2,#1
 beq edge_start
 cmp r2,#{HEAD_BLOCKS+2}
 bne edge_ret
edge_start:
 push {{r0,r1,r5,r6,r8,lr}}
 ldr r5,[r4,#0x50]
 ldr r3,[r4,#0x28]
 cbnz r3,edge_mp3
 @ WAV/FLAC: keep even a single nonzero sample. Remember the used
 @ portion of the last non-silent A record across zero-only records.
 cmp r0,#0
 beq edge_done
 ldr r3,[r6,#12]
 cmp r3,#16
 bne edge_done
 ldr r3,[r6,#20]
 cmp r3,#2
 bne edge_done
 cmp r2,#1
 bne pcm_head
 str r0,[r4,#0x54]
 mov r5,r7
 add r1,r0
pcm_tail:
 ldr r3,[r1,#-4]!
 cbnz r3,pcm_keep
 subs r5,#1
 bne pcm_tail
pcm_keep:
 cmp r5,r7
 it eq
 moveq r5,#0
 str r5,[r4,#0x50]
 b edge_done
pcm_head:
 movs r6,#0
pcm_scan:
 ldr r3,[r1]
 cbnz r3,pcm_ready
 adds r1,#4
 adds r6,#1
 cmp r6,r7
 blo pcm_scan
 b edge_done
pcm_ready:
 ldr r2,[r4,#0x54]
 adds r2,#8
 b edge_crop
edge_mp3:
 movs r3,#0
 str r3,[r4,#0x50]
 cmp.w r0,#4608
 bne edge_done
 ldr r0,[r4,#0x38]
 ldr r3,[r4,#0x48]
 orrs r0,r3
 bne edge_done
 movs r6,#0
 movs r3,#4
 cmp r2,#1
 bne edge_head
 add.w r1,r1,#4608
 subs r1,#4
 rsbs r3,r3,#0
 b edge_scan
edge_head:
 @ Require a digital-zero start to B. A low-level intro alone is not
 @ evidence of encoder padding, even if it ends in a loud transient.
 ldr r0,[r1]
 cmp r0,#0
 bne edge_done
 cmp r5,#128
 blo edge_done
 cmp.w r5,#2304
 bhs edge_done
edge_scan:
 ldr r2,[r1]
 sxth r0,r2
 cmp r0,#0
 it mi
 rsbmi r0,r0,#0
 asrs r2,r2,#16
 it mi
 rsbmi r2,r2,#0
 cmp r0,r2
 it lo
 movlo r0,r2
 cmp.w r0,#512
 bhs edge_sound
 add r1,r3
 adds r6,#1
 cmp r6,r7
 blo edge_scan
 @ Count a fully quiet packet only after a candidate tail.
 cmp r3,#0
 bge edge_done
 cbz r5,edge_done
 add r6,r5
 b edge_tail
edge_sound:
 cmp.w r0,#4096
 blo edge_done
 cmp r3,#0
 bgt edge_compare
 ldr r0,[r1]
 str r0,[r4,#0x54]
edge_tail:
 str r6,[r4,#0x50]
edge_done:
 pop {{r0,r1,r5,r6,r8,pc}}
edge_ret:
 bx lr
edge_compare:
 cmp r6,#128
 blo edge_done
 ldr r2,[r4,#0x54]
 ldr r3,[r1]
 sxth r0,r2
 ldrsh r12,[r1]
 sub r0,r12
 add.w r0,r0,#2048
 cmp.w r0,#4096
 bhs edge_done
 asrs r2,r2,#16
 sub.w r2,r2,r3,asr #16
 add.w r2,r2,#2048
 cmp.w r2,#4096
 bhs edge_done
 @ A may have drained during the reopen. Require all affected packets.
 movw r2,#4616
 cmp r5,r7
 itt hs
 subhs r5,r5,r7
 lslhs r2,r2,#1
 rsbs r5,r5,r7
 cmp r5,#32
 blo edge_done
 sub.w r0,r7,r6
 cmp r0,#32
 blo edge_done
 ldr r0,[r4,#8]
 cmp r0,r2
 blo edge_done
edge_crop:
 str r1,[sp,#4]
 subs r7,r7,r6
 lsls r1,r7,#2
 str r1,[sp]
 cmp r5,#0
 beq edge_done
 ldr r0,[r4,#8]
 subs r0,r0,r2
 blo edge_done
 @ Reuse A's payload in place. Rewrite its header through ring_xfer,
 @ including when that header straddles a segment or the ring boundary.
 bl edge_writer
 lsls r6,r5,#2
 push {{r5,r6}}
 mov r0,sp
 movs r1,#8
 movs r2,#0
 bl ring_xfer
 add sp,#8
 ldr r0,[r4,#8]
 add r0,r6
 bl edge_writer
 b edge_done
edge_writer:
 str r0,[r4,#8]
 ldr r1,[r4]
 add r0,r1
 {LI('r2',RSIZE)}
 ldr r1,[r4,#0x28]
 add r2,r1
 cmp r0,r2
 it hs
 subhs r0,r0,r2
 str r0,[r4,#4]
 bx lr

GL_EndTail:
 movs r0,#1
 str r0,[r6,#0x2c]
 str r0,[r6,#0x34]
 bx lr

GL_DiscardSuffix:
 ldr r0,[r4,#0x34]
 cbz r0,dsf_ret
 ldr r1,[r4,#8]
 ldr r2,[r4,#0x30]
 cmp r1,r2
 bhi dsf_ret
 ldr r1,[r4,#4]
 str r1,[r4]
 movs r0,#0
 str r0,[r4,#8]
 str r0,[r4,#0x30]
 str r0,[r4,#0x34]
dsf_ret:
 bx lr
"""
