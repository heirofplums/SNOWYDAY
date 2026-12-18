"""Optional gapless playback for the verified ECHO NANO V3.0.0 base."""
import re
import struct
from functools import lru_cache

import gapless_audio as gl
import gapless_codecs as codecs
from build_controls_v8 import branch
from configuration import assemble
from uac_v3 import HEADER, languages, require

MUSIC, TITLE, ENABLED, DISABLED = 0xf0, 0x10e, 0x10f, 0x110
TABLE = 0x208 + 32 * gl.GL_SLOT
TITLES = (
    '无缝播放', '無縫播放', 'Gapless Playback', 'ギャップレス再生', '갭리스 재생',
    'Lecture sans pause', 'Lückenlose Wiedergabe', 'Riproduzione senza pause',
    'Reproducción sin pausas', 'Reprodução sem pausas', 'Без пауз',
    'Uppspelning utan paus', 'เล่นเพลงต่อเนื่อง', 'Odtwarzanie bez przerw',
    'Afspilning uden pause', 'Afspelen zonder pauzes', 'Αναπαραγωγή χωρίς παύσεις',
    'Přehrávání bez mezer', 'Kesintisiz çalma', 'נגינה ללא הפסקה', 'تشغيل دون فواصل',
)


@lru_cache(maxsize=3)
def overlay(gapless=True, trim=False):
    require(gl.MP3_RESERVE >= 1152 * 2 * 4 and
            gl.RSIZE + gl.MP3_EXTRA >= 31 * (1152 * 4 + 8) + 8 and
            gl.MP3_RING_A + gl.MP3_SEG <= gl.G['BUF_B'] and
            gl.MP3_RING_B + gl.MP3_SEG <= gl.G['TOGGLE'],
            'MP3 prefetch must leave both live output buffers intact')
    # The assembler resolves local labels. configuration.assemble relocates the
    # absolute firmware calls explicitly, including calls at the end of the blob.
    code = assemble(re.sub('@.*', '', gl.source(gapless, trim)), gl.GL_BASE, gl.GLB-gl.GL_BASE).rstrip(b'\0')
    require(code.endswith(b'\x70\x47') and gl.GL_BASE + len(code) <= gl.GLB,
            'Unexpected audio overlay length')
    return code


def descriptor(image, gapless=True, trim=False):
    load = image.load_base + gl.GL_FILE_OFF - 0x200
    n = len(overlay(gapless, trim))
    return struct.pack('<8I', load, gl.GL_BASE, n, load+n, gl.GLB, 0, gl.GLB, gl.GLB_SZ)


def verify_layout(stock, candidate, enabled, trim=False):
    if not enabled and not trim:
        return stock.modules == candidate.modules
    # Only the empty module 45 may change. Audit the serialized descriptor
    # as well as the parsed module list. All resource sections stay identical.
    i = gl.GL_SLOT
    code = overlay(enabled, trim)
    return (len(candidate.modules) == len(stock.modules)
            and candidate.modules[:i] == stock.modules[:i]
            and candidate.modules[i+1:] == stock.modules[i+1:]
            and candidate.d[TABLE:TABLE+32] == descriptor(stock, enabled, trim)
            and candidate.d[gl.GL_FILE_OFF:gl.GL_FILE_OFF+len(code)] == code)


def install(image, changes, gapless=True, trim=False):
    def write(kind, off, data):
        require(0 <= off < off+len(data) <= image.fw_len, 'Invalid gapless patch bounds')
        image.d[off:off+len(data)] = data
        changes.append(dict(kind='gapless_'+kind, offset=off, length=len(data)))

    def patch(kind, module, addr, expected, data):
        off, room = image.region(module, addr)
        if isinstance(expected, str):
            expected = bytes.fromhex(expected)
        require(len(expected) == len(data) <= room and image.d[off:off+len(data)] == expected,
                f'Unexpected V3 {kind} bytes in module {module} at {addr:#x}')
        write(kind, off, data)

    if gapless:
        install_menu(image, write, patch)
    install_audio(image, write, patch, gapless, trim)


def install_menu(image, write, patch):
    # Use three dormant FM resources. The main Music Settings list, sibling
    # links and position are finalized by configuration.apply_menus.
    for base, title in zip(languages(image), TITLES, strict=True):
        for sid, parent, index, label, children, prev_id, next_id in (
            (TITLE, MUSIC, 6, title.encode('utf-16-le'), (ENABLED, DISABLED), 0x10b, 0xffff),
            (ENABLED, TITLE, 0, None, (), 0xffff, DISABLED),
            (DISABLED, TITLE, 1, None, (), ENABLED, 0xffff)):
            off = base + sid*258
            require(image.u32(off) & 0xffff == sid, 'Unexpected V3 music resource')
            if label is None:
                start = base + (0xf9 if sid == ENABLED else 0xf8)*258 + HEADER.size
                label = bytes(image.d[start:start+200])
            head = HEADER.pack(sid, parent, index, children[0] if children else 0xffff,
                               prev_id, next_id, 0xffff if children else index+0x17,
                               len(children), *children, *([0xffff]*(21-len(children))))
            write('menu', off, head+label.ljust(200,b'\0'))

    # Settings save already writes the complete block. Restore both adjacent
    # bytes at startup, preserving the stock low byte (config + 0x25a).
    patch('restore',1,0x0307ab9c,'9df822358cf85a32',
          assemble('ldrh.w r3,[sp,#0x522]\nstrh.w r3,[ip,#0x25a]',0x0307ab9c,8))

    # Module 32: reuse one diagnostic string for two short dispatch branches.
    # The saved byte is in the reset-cleared spare area after config + 0x25a.
    # Use the player's normal settings write/return path at 0307d30e.
    get, put = 0x0307bae4, 0x0307baf8
    read = assemble("""
        cmp r0,#11
        beq gapless_row
        b.n 0x0307b490
    gapless_row:
        ldrb.w r0,[r7,#0x25b]
        cmp r0,#1
        it ne
        movne r0,#0
        b.n 0x0307b3f4
    """, get, put-get)
    save = assemble("""
        subw r2,r0,#0x10f
        cmp r2,#1
        bhi native
        strb.w r7,[r5,#0x25b]
        b.w 0x0307d30e
    native:
        cmp.w r0,#0x126
        b.w 0x0307d0b0
    """, put, 26)
    patch('menu_trace',32,0x0307b976,'5ba0d8f81010f6f7e2fa',b'\x00\xbf'*5)
    patch('menu_code',32,get,b'ReqMenuTxtInfoStructFlag = %d, Setdef = 0x%x\n\0',read+save)
    patch('menu_row',32,0x0307b3ba,'69e0',branch(0x0307b3ba,get,'b.n'))
    patch('menu_choice',32,0x0307d0ac,'b0f5937f',branch(0x0307d0ac,put))


def install_partial_eq(patch):
    """Preserve EQ and its gain across partial PCM transfers, without padding."""
    # Module 37 processes frame counts exactly, except for this module 33
    # filter which unrolls eight identical operations per channel. Retain
    # the stock arithmetic, delay registers and writeback. r9 is count-1.
    sample = bytes.fromhex(
        '0b684ff40052c3fb02404fea543444eac0444013224604f3170441f8084b'
        '83fb0740c2fb054014eb0b0450eb0c0083fb08bcc2fb06bc')
    original = sample * 8 + bytes.fromhex('b9f10809bff424af')
    step = '.byte ' + ','.join(map(str, sample))
    body = f"""
        cmp.w r9,#5
        blo eq_single
    eq_six:
        {step}
        {step}
        {step}
        {step}
        {step}
        {step}
        subs.w r9,r9,#6
        blo eq_done
        cmp.w r9,#5
        bhs eq_six
    eq_single:
        {step}
        subs.w r9,r9,#1
        bhs eq_single
    eq_done:
        b.n 0x030853aa
    """
    addr = 0x030851f2
    patch('eq_filter', 33, addr, original, assemble(body, addr, len(original)))
    # The caller already checks EQ mode and that the block is valid. Change
    # only the final multiple-of-64 check before the existing module 37 call.
    patch('eq_partial', 33, 0x03084674, '11f03f0f08bf01f01afc',
          assemble('cmp.w r1,#0\n it gt\n blgt 0x03085eb2', 0x03084674, 10))


def install_audio(image, write, patch, gapless, trim):
    # Audio overlay and codec tail fixes adapted from echo-nano-gapless (MIT).
    # Confirm the V3 placement against all the normal playback overlays.
    code = overlay(gapless, trim)
    # The V3 MP3 parser and its initial seek must use the same zero-initialized
    # word. Refuse to patch a decoder with a different data layout.
    for addr, value in ((0x01004adc,gl.MP3_ID3_BYTES),(0x010031d8,gl.MP3_ID3_BYTES),
                        (gl.MP3_ID3_BYTES,0)):
        offset=image.region(73,addr)[0]
        require(struct.unpack_from('<I', image.d, offset)[0]==value,
                'Unexpected V3 MP3 tag offset')
    space = image.modules[gl.GL_SLOT]
    require(not any(space[k+'_len'] for k in ('code','data','bss'))
            and all(m['code_exec']+m['code_len'] <= gl.GL_BASE for m in image.modules[41:60])
            and gl.GLB+gl.GLB_SZ <= gl.GLD and gl.GLD+gl.OFF['post']+gl.SNAP_LEN <= gl.RING1
            and gl.RING1+gl.SEG1 <= image.modules[60]['code_exec']
            and image.modules[62]['code_exec']+image.modules[62]['code_len'] <= gl.RING2,
            'V3 audio memory conflict')
    require(max(s['offset']+s['length'] for s in image.sections) <= gl.GL_FILE_OFF
            and gl.GL_FILE_OFF+len(code) <= image.fw_len
            and not any(image.d[gl.GL_FILE_OFF:gl.GL_FILE_OFF+len(code)]),
            'V3 audio overlay has no reserved file space')
    write('trim_overlay' if trim else 'overlay', gl.GL_FILE_OFF, code)
    write('descriptor', TABLE, descriptor(image, gapless, trim))
    # Keep the live Image object consistent with the serialized image.
    image.modules[gl.GL_SLOT] = type(image)(image.d).modules[gl.GL_SLOT]
    for table in (codecs.PATCHES, codecs.PATCHES_FLAC_LAST_FRAME):
        for module, rows in table.items():
            for addr, before, after in rows:
                patch('codec_tail',module,codecs.BB_AP_BASE+addr,before,bytes.fromhex(after))
    # Clear DMA CTL_HI when returning to chained transfers after a short tail.
    patch('dma',0,0x03059124,'c4f814e0',bytes.fromhex('c4f81ce0'))
    install_partial_eq(patch)
    export, functions = gl.EXPORT, gl.F
    import gapless_mp3
    gapless_mp3.install(patch,export)
    if gapless:
        import gapless_cue
        gapless_cue.install(image,patch,export['CueTime'])
    patch('start',33,0x03082014,'13a0eff795ff07212220e9f7fdff',
          bytes.fromhex('07212d20') + branch(0x03082018,functions['OVL_LOAD'],'bl')
          + branch(0x0308201c,export['OnAudioStart'],'bl') + b'\x00\xbf')
    patch('service',33,0x03083770,'2de9f04f',branch(0x03083770,export['LoopHook']))
    patch('stop',33,0x03082e78,'03f096f8',branch(0x03082e78,export['CloseAll'],'bl'))
    patch('eof',0,0x030643ea,'4f480068',branch(0x030643ea,export['EofHook']))
    patch('trace',33,0x030820e6,'f0a0eff72cff',b'\x00\xbf'*3)
    start = 0x030824a8
    stub = (bytes.fromhex('01b507212d20') + branch(start+6,functions['OVL_LOAD'],'bl')
            + bytes.fromhex('bde80140') + branch(start+14,functions['INIT_ORIG']))
    patch('init',33,start,b'file open totally over'[:18],stub)
    for addr, before, target in (
        (0x0302308c, functions['INIT_ORIG']|1, start),
        (0x03082480, functions['REFILL']|1, export['PendSV']),
        (0x030350a0, gl.GLUE_MP3, export['ShimMp3']),
        (0x030350ac, gl.GLUE_WAV, export['ShimWav']),
        (0x030350b8, gl.GLUE_FLAC, export['ShimFlac'])):
        patch('service_pointer',33,addr,struct.pack('<I',before),struct.pack('<I',target|1))
