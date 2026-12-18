"""Execute the generated V3 gapless menu, service entry and audio buffer paths."""
import struct

from firmware import stock_image
from player_text import LANGUAGES, SWITCHES
from gapless_v3 import MUSIC, TITLE, ENABLED, DISABLED, TITLES
from uac_v3 import HEADER, languages, require
import gapless_audio as gl
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R12, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC)


def menu(image, native):
    for base, title, locale in zip(languages(image), TITLES, LANGUAGES, strict=True):
        def node(sid):
            return HEADER.unpack_from(image.d, base+sid*258)
        def label(sid):
            a = base+sid*258+HEADER.size
            return bytes(image.d[a:a+200]).decode('utf-16-le').split('\0')[0]
        h = node(MUSIC)
        row = h[7]-1
        require(row >= 0 and h[8+row] == TITLE and node(TITLE)[:4] == (TITLE,MUSIC,row,ENABLED)
                and node(TITLE)[7:10] == (2,ENABLED,DISABLED) and label(TITLE) == title,
                'Invalid Gapless Playback submenu')
        for i, sid in enumerate((ENABLED,DISABLED)):
            require(node(sid)[:6] == (sid,TITLE,i,0xffff,ENABLED if i else 0xffff,
                                       0xffff if i else DISABLED)
                    and label(sid) == label(0xf9-i) == SWITCHES[locale][i],
                    f'Incorrect {locale} gapless option')

    for old, choice in ((0,1),(1,0),(255,1)):
        m = native.Machine(32,10,image)
        m.settings(MUSIC,row)
        cpu = m.cpu
        # Run the player's actual startup restore on a simulated saved block.
        init=native.Machine(1,0,image)
        init.cpu.reg_write(UC_ARM_REG_R12,0x0300c190)
        init.cpu.reg_write(UC_ARM_REG_SP,native.RETURN)
        init.cpu.mem_write(native.RETURN+0x522,bytes([12,old,0]))
        init.cpu.mem_write(gl.PREFERENCE+1,b'\x14')
        init.cpu.emu_start(0x0307ab9d,0x0307aba4,count=2)
        saved=bytes(init.cpu.mem_read(gl.PREFERENCE-1,3))
        require(saved==bytes([12,old,20]),'Startup did not restore the gapless setting')
        cpu.mem_write(gl.PREFERENCE-1,saved)
        def dispatch(sid,stop):
            cpu.reg_write(UC_ARM_REG_R0,sid)
            cpu.reg_write(UC_ARM_REG_SP,native.RETURN)
            cpu.reg_write(UC_ARM_REG_LR,native.RETURN|1)
            cpu.emu_start(0x0307b309,stop,count=20000)
            require(cpu.reg_read(UC_ARM_REG_PC)==stop,'Unexpected gapless settings path')
        dispatch(TITLE,0x0307b51a)
        cursor = 0x03005150+24+10
        require(cpu.mem_read(cursor,2) == struct.pack('<H',int(old==1)), 'Wrong gapless row')
        cpu.mem_write(cursor,struct.pack('<H',choice))
        dispatch(ENABLED+choice,0x0307d30e)
        require(cpu.mem_read(gl.PREFERENCE-1,3) == bytes([12,choice,20]),
                'Gapless choice did not reach native settings save')


def playback(image, native, gapless=True, trim=False):
    m = native.Machine(33,0,image)
    m.load(gl.GL_SLOT)
    cpu = m.cpu
    # Read the vector used by AudioStart, independently of the patch addresses.
    insn = struct.unpack('<H',cpu.mem_read(0x03082086,2))[0]
    vector = m.read32(0x03082088+4*(insn & 255))
    require(insn>>8 == 0x49 and vector == gl.EXPORT['PendSV']|1,
            'AudioStart must install the gapless refill vector')
    require(m.read32(0x030350a0) == gl.EXPORT['ShimMp3']|1 and
            m.read32(0x030350ac) == gl.EXPORT['ShimWav']|1 and
            m.read32(0x030350b8) == gl.EXPORT['ShimFlac']|1, 'Wrong codec dispatch')
    def hook(address,fn):
        cpu.hook_add(UC_HOOK_CODE,lambda *_:fn(),begin=address,end=address)
    # Drive a valid near-EOF request up to the first external playlist query.
    ti = 0x0303d000
    m.write32(gl.G['MS']+12,ti)
    m.write32(ti,4000)
    m.write32(ti+4,3100)
    m.write32(ti+0x1c,2)
    m.write32(gl.G['PL'],2)
    m.write32(gl.GLD,gl.MAGIC)
    hook(gl.F['LOOP_CONT'],cpu.emu_stop)
    hook(gl.F['CheckMsg'],cpu.emu_stop)
    m.write32(ti+0x10,2)
    m.write32(ti+0x9c,16)
    import gapless_flac
    gapless_flac.fixture(m)
    for disabled,codec,ext,eligible in ((1,0,b'MP3',True),(1,3,b'WAV',True),(1,6,b'FLA',True),
                                        (0,1,b'WMA',False),(0,0,b'MP2',False),(0,0,b'MP3',True),
                                        (0,3,b'WAV',True),(0,6,b'FLA',True)):
        cpu.mem_write(gl.PREFERENCE,bytes([disabled]))
        m.write32(gl.GLD+4,gl.ST_IDLE)
        m.write32(gl.GLB+12,0)
        cpu.mem_write(gl.G['PL']+0x1c,ext)
        m.write32(gl.G['CODEC'],codec)
        cpu.reg_write(UC_ARM_REG_SP,native.RETURN)
        cpu.emu_start(0x03083771,native.RETURN,count=2000)
        lookahead = eligible and (trim or (gapless and not disabled))
        require(cpu.reg_read(UC_ARM_REG_PC)==gl.F['CheckMsg' if lookahead else 'LOOP_CONT'],
                'Incorrect track prebuffer activation')
    # Inject a last partial stereo block, intercept the decoder mailbox, and
    # check every segment crossing, including the MP3-only staging space.
    for name in ('DelayUs','MBX_CMD','MBX_DAT'):
        hook(gl.F[name],m.ret)
    bbs = gl.G['BBS']
    start = 0x03041000
    for shim,boundary,bits in (('ShimWav',gl.SEG1,16),('ShimFlac',gl.RSIZE,24),
                               ('ShimMp3',gl.RSIZE,16),('ShimMp3',gl.RSIZE+gl.MP3_SEG,16),
                               ('ShimMp3',gl.RSIZE+gl.MP3_EXTRA,16)):
        mp3 = shim=='ShimMp3'
        frames = 1152 if mp3 else 465
        block = bytes(i%253 for i in range((frames*bits+15)//16*4))
        cpu.mem_write(start,block)
        cpu.mem_write(gl.GLB,struct.pack('<8I',boundary-18,boundary-18,0,1,0,0,0,0))
        m.write32(gl.GLB+0x28,gl.MP3_EXTRA if mp3 else 0)
        m.write32(gl.G['CODEC'],0 if mp3 else 3 if bits==16 else 6)
        m.write32(bbs+12,bits)
        cpu.mem_write(bbs+0x1c,struct.pack('<5I',start,frames,1,0,0))
        m.write32(gl.G['AO']+16,0)
        m.call(vector & ~1,limit=80000)
        require(m.read32(gl.GLB+8)==8+len(block), 'Audio prefetch missed final block')
        cpu.reg_write(UC_ARM_REG_R1,start-8)
        cpu.reg_write(UC_ARM_REG_R2,start-4)
        require(m.call(gl.EXPORT[shim],10,limit=80000)==1 and m.read32(start-4)==frames
                and cpu.mem_read(m.read32(start-8),len(block))==block and not m.read32(gl.GLB+8),
                'Gapless buffer did not preserve the partial block')
    m.call(gl.EXPORT['BufReset'])
    require(m.read32(gl.GLB+0x28)==0, 'MP3 storage must be released on stop')


def mp3_transition(image, native, tail, head, marker=True):
    """Execute the actual ring writer/reader with the decoder PCM boundary supplied."""
    require(len(tail)==2*4608 and len(head)==4608, 'Expected three stereo MPEG-1 blocks')
    m = native.Machine(33,0,image)
    m.load(gl.GL_SLOT)
    cpu = m.cpu
    for name in ('DelayUs','MBX_CMD','MBX_DAT'):
        addr=gl.F[name]
        cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(),begin=addr,end=addr)
    src=0x03041000
    bbs=gl.G['BBS']
    toggle=gl.G['TOGGLE']
    cpu.mem_write(toggle,b'\0')
    def next_block(*_):
        # The native decoder alternates the same buffers as the shim.
        side=cpu.mem_read(toggle,1)[0]
        dest=gl.G['BUF_B' if side else 'BUF_A']
        cpu.mem_write(toggle,bytes([side^1]))
        m.write32(src-8,dest)
        m.write32(src-4,1152)
        cpu.mem_write(dest,head)
        m.ret(1)
    glue=gl.GLUE_MP3 & ~1
    cpu.hook_add(UC_HOOK_CODE,next_block,begin=glue,end=glue)
    m.call(gl.EXPORT['BufReset'])
    m.write32(gl.GLB+0x28,gl.MP3_EXTRA)
    m.write32(gl.GLB+0xc,1)
    m.write32(bbs+12,16)
    m.write32(gl.G['AO']+16,0)
    for samples in [tail[:4608],tail[4608:]] + ([b''] if marker else []):
        if samples:
            cpu.mem_write(src,samples)
        cpu.mem_write(bbs+0x1c,struct.pack('<5I',src,1152,1,0,int(not samples)))
        m.call(gl.EXPORT['Prefetch'],limit=80000)
    require(m.read32(gl.GLB+8)==9232+8*marker and m.read32(gl.GLB+16)==int(marker),
            'MP3 tail or EOF marker missing')
    # Stage B before A has been consumed, including the no-marker EOF race.
    m.write32(gl.GLB+0xc,gl.HEAD_BLOCKS+2)
    m.write32(gl.GLB+0x10,0)
    cpu.mem_write(src,head)
    cpu.mem_write(bbs+0x1c,struct.pack('<5I',src,1152,1,0,0))
    m.call(gl.EXPORT['Prefetch'],limit=90000)
    require(m.read32(gl.GLB+8)==3*4616+8*marker and m.read32(gl.GLB+12)==gl.HEAD_BLOCKS+1
            and m.read32(bbs+36)==0 and m.read32(bbs+40)==1,
            'Next track was not staged behind the current PCM')
    out=[]
    for buffer in ('BUF_A','BUF_B','BUF_A'):
        cpu.reg_write(UC_ARM_REG_R1,src-8)
        cpu.reg_write(UC_ARM_REG_R2,src-4)
        require(m.call(gl.EXPORT['ShimMp3'],10,limit=80000)==1, 'MP3 handoff stalled')
        count=m.read32(src-4)
        require(count==1152 and m.read32(src-8)==gl.G[buffer],
                'MP3 block was shortened or overwrote the active buffer')
        out.append(bytes(cpu.mem_read(gl.G[buffer],count*4)))
    require(not m.read32(gl.GLB+8) and m.read32(gl.GLB+0x14)==int(marker),
            'MP3 handoff did not finish')
    return b''.join(out[:-1]),out[-1]


def mp3_edges(image, native):
    loud=struct.pack('<hh',10000,-9000)
    quiet=struct.pack('<hh',8,-4)
    tail=loud*557+quiet*1747
    head=quiet*1057+loud*95
    require(mp3_transition(image,native,tail,head)==(tail,head),
            'MP3 lost low-level audio at the join')
    require(mp3_transition(image,native,tail,head,False)==(tail,head),
            'Early EOF notification altered PCM')
    for a,b in ((quiet*2304,quiet*1152),(loud*2304,loud*1152),
                (loud*1000+struct.pack('<hh',900,-900)*200+quiet*1104,
                 quiet*600+struct.pack('<hh',900,-900)*250+loud*302)):
        require(mp3_transition(image,native,a,b)==(a,b), 'Unexpected trim of a fade or unpadded PCM')
    # A short metadata-corrected head must not cause its own DMA transfer.
    # Check the final stereo buffer before and after the native expansion.
    m = native.Machine(33,0,image)
    m.load(gl.GL_SLOT)
    cpu = m.cpu
    pos = 0x03041000
    for tail_n,head_n in ((1105,47),(445,95)):
        m.call(gl.EXPORT['BufReset'])
        m.write32(gl.GLB+0x28,gl.MP3_EXTRA)
        pcm = loud*tail_n + quiet*head_n
        records = (struct.pack('<II',tail_n,tail_n*4) + loud*tail_n +
                   struct.pack('<II',head_n,head_n*4) + quiet*head_n)
        cpu.mem_write(gl.RING1,records)
        m.write32(gl.GLB+4,len(records))
        m.write32(gl.GLB+8,len(records))
        cpu.mem_write(gl.G['TOGGLE'],b'\x01')
        cpu.mem_write(gl.MP3_RING_B,b'guard')
        cpu.reg_write(UC_ARM_REG_R1,pos)
        cpu.reg_write(UC_ARM_REG_R2,pos+4)
        require(m.call(gl.EXPORT['ShimMp3'],10,limit=80000)==1 and
                m.read32(pos+4)==tail_n+head_n and not m.read32(gl.GLB+8) and
                m.read32(pos)==gl.G['BUF_B'] and cpu.mem_read(m.read32(pos),len(pcm))==pcm,
                'Short MP3 head was not joined to its preceding tail')
        cpu.reg_write(UC_ARM_REG_R1,pos+4)
        m.call(0x03064310,m.read32(pos),limit=30000)
        require(cpu.mem_read(gl.MP3_RING_B,5)==b'guard', 'MP3 transfer crossed the output buffer')


def startup_and_silence(image,native,trim):
    """Execute the V3 startup call, readback and native compressed PCM ring."""
    m=native.Machine(33,0,image)
    m.load(gl.GL_SLOT)
    cpu=m.cpu
    src,bbs=0x03041000,gl.G['BBS']
    m.write32(gl.G['CODEC'],0)
    cpu.mem_write(gl.G['PL']+0x1c,b'MP3')
    cpu.mem_write(bbs+12,struct.pack('<III',16,44100,2))
    m.write32(gl.G['AO']+16,0)
    for name in ('DelayUs','MBX_CMD','MBX_DAT'):
        addr=gl.F[name]
        cpu.hook_add(UC_HOOK_CODE,lambda *_:m.ret(),begin=addr,end=addr)
    reads=[]
    def decoder(*_):
        reads.append(bytes(cpu.mem_read(src,4608)))
        m.write32(src-8,src)
        m.write32(src-4,1152)
        m.ret(1)
    for entry in (gl.GLUE_MP3,gl.GLUE_FLAC):
        addr=entry & ~1
        cpu.hook_add(UC_HOOK_CODE,decoder,begin=addr,end=addr)
    silent=bytes(4608)
    attack=silent[:-2]+b'\x01\0'  # last sample, right channel, one least significant bit
    def block(data):
        cpu.mem_write(src,data)
        cpu.mem_write(bbs+0x1c,struct.pack('<5I',src,1152,1,0,0))
    def read():
        cpu.reg_write(UC_ARM_REG_R1,src-8)
        cpu.reg_write(UC_ARM_REG_R2,src-4)
        return m.call(gl.EXPORT['ShimMp3'],10,limit=90000)
    def output():
        return bytes(cpu.mem_read(m.read32(src-8),4*m.read32(src-4)))
    m.call(gl.EXPORT['BufReset'])
    block(attack)
    def start():
        cpu.reg_write(UC_ARM_REG_R0,src-8)
        cpu.reg_write(UC_ARM_REG_R1,src-4)
        cpu.reg_write(UC_ARM_REG_SP,native.RETURN)
        cpu.emu_start(0x03082147,0x0308214a,count=30000)
        m.check_return(0x0308214a)
    start()
    for i in range(4):
        if i:
            require(read()==1,'Missing startup buffer')
        require(output()==silent and not reads, 'DAC warmup consumed MP3 audio')
    require(read()==1 and reads==[attack], 'MP3 opening sample lost')
    if not trim:
        return
    block(silent)
    require(read()==1 and reads[-1]==silent, 'Deleted a mid-song pause')
    m.write32(gl.GLB+0x2c,1)
    require(read()==2 and len(reads)==2, 'Leading silence was not skipped')
    block(attack)
    require(read()==1 and reads[-1]==attack,'Trim clipped a quiet attack')
    m.call(gl.EXPORT['BufReset'])
    m.write32(gl.GLB+12,2)
    for data in (attack,silent,attack,silent,silent):
        block(data)
        m.call(gl.EXPORT['Prefetch'],limit=90000)
    m.write32(bbs+0x24,1)
    m.write32(bbs+0x2c,1)
    m.call(gl.EXPORT['Prefetch'])
    for data in (attack,silent,attack):
        require(read()==1 and output()==data,'Trim altered audio or an internal rest')
    block(attack)
    require(read()==1 and output()==attack and not m.read32(gl.GLB+8),
            'Trailing silence did not end at the boundary')
    # Protect both startup buffers and the first DMA refill. Once either
    # channel produces sound, a later pause must play in full.
    for codec,ext in ((3,b'WAV'),(6,b'FLA')):
        m.write32(gl.G['CODEC'],codec)
        cpu.mem_write(gl.G['PL']+0x1c,ext)
        for second,third in ((silent,silent),(attack,silent),(silent,attack)):
            m.call(gl.EXPORT['BufReset'])
            block(silent)
            start()
            for data in (second,third):
                block(data)
                require(read()==1 and output()==data, 'Missing startup or first DMA buffer')
            block(silent)
            require(read()==(2 if second==third==silent else 1),'Incorrect lossless trim after startup')


def verify(image,project,native):
    gapless,trim=project.get('gaplessPlayback',False),project.get('trimSilence',False)
    if not gapless and not trim:
        stock=stock_image()
        for i in (45,73,76,78):
            require(stock.modules[i]==image.modules[i], 'Unexpected gapless module')
            m=stock.modules[i]
            a=stock.l2f(m['code_load'])
            n=m['code_len']
            require(stock.d[a:a+n]==image.d[a:a+n], 'Unexpected codec changes')
        return 'PASS: gapless omitted, original decoder modules retained'
    import gapless_flac, gapless_mp3
    if gapless:
        import gapless_cue
        menu(image,native)
        gapless_cue.verify(image,native)
    gapless_flac.verify(image,native)
    gapless_mp3.verify(image,native)
    playback(image,native,gapless,trim)
    mp3_edges(image,native)
    startup_and_silence(image,native,trim)
    checks = 'same-file CUE, ' if gapless else ''
    return (f'PASS: gapless={gapless}, trim silence={trim}, {checks}FLAC sample count, MP3 timing and joined DMA transfers, '
            'MP3/WAV/FLAC dispatch, PCM buffers and partial blocks')
