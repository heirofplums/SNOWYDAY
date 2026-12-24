"""Build a Windows x64 portable EXE or per-user installer using local tools."""
from pathlib import Path
import argparse
import os
import re
import hashlib
import io
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib

BUILD_SCRIPTS=Path(__file__).resolve().parent
ROOT=BUILD_SCRIPTS.parent
EDITOR=ROOT/'src'
BUILD=ROOT/'.build'
DIST=ROOT/'dist'
CSC=Path('C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe')
DEFAULT_SDK=Path('C:/Program Files/Microsoft Office/root/Office16/ADDINS/Microsoft Power Query for Excel Integrated/bin')


def run(args):
    result=subprocess.run([str(a) for a in args],capture_output=True,text=True,errors="replace")
    if result.returncode:
        raise RuntimeError(result.stdout+result.stderr)
    if result.stdout.strip():print(result.stdout.strip(),flush=True)


def icon_file(path):
    # Same original pixel S as the SNOWYDAY wordmark.
    from draw_brand import GLYPHS
    def chunk(tag,data):return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
    images=[]
    for size in (32,64,256):
        raw=bytearray()
        for y in range(size):
            raw.append(0)
            for x in range(size):
                a=int(x*11/size)-3;b=int(y*11/size)-2
                on=0<=a<5 and 0<=b<7 and GLYPHS['S'][b][a]=='1'
                raw.extend((243,243,243,255) if on else (16,16,17,255))
        png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',size,size,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')
        images.append((size,png))
    write_icon(path,images)


def write_icon(path,images):
    offset=6+16*len(images);directory=bytearray(struct.pack('<HHH',0,1,len(images)));body=bytearray()
    for size,png in images:
        directory.extend(struct.pack('<BBBBHHII',0 if size==256 else size,0 if size==256 else size,0,0,1,32,len(png),offset));body.extend(png);offset+=len(png)
    path.write_bytes(directory+body)


def png_icon_file(source,path):
    sizes=(16,20,22,24,28,32,40,48,64,96,128,256)
    script="""
    $ErrorActionPreference='Stop'
    Add-Type -AssemblyName System.Drawing
    $source=[Drawing.Bitmap]::new($env:SNOWYDAY_ICON_SOURCE)
    try {
        foreach($size in ($env:SNOWYDAY_ICON_SIZES -split ',')) {
            $size=[int]$size
            $bitmap=[Drawing.Bitmap]::new($size,$size,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
            try {
                $graphics=[Drawing.Graphics]::FromImage($bitmap)
                try {
                    $scale=[Math]::Min($size/$source.Width,$size/$source.Height)
                    # Blend stroke coverage at folder-list sizes. Keep the source pixels crisp at larger sizes.
                    if($scale -lt 1){
                        $graphics.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
                        $graphics.PixelOffsetMode=[Drawing.Drawing2D.PixelOffsetMode]::HighQuality
                    } else {
                        $graphics.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
                        $graphics.PixelOffsetMode=[Drawing.Drawing2D.PixelOffsetMode]::Half
                    }
                    $width=[Math]::Max(1,[int]($source.Width*$scale))
                    $height=[Math]::Max(1,[int]($source.Height*$scale))
                    $x=[int][Math]::Floor(($size-$width)/2)
                    $y=[int][Math]::Floor(($size-$height)/2)
                    $graphics.DrawImage($source,$x,$y,$width,$height)
                } finally { $graphics.Dispose() }
                # Match the NESW tile radius and smooth just the transparent corners.
                $radius=$size/8.0
                $corner=[int][Math]::Ceiling($radius)
                for($y=0;$y -lt $corner;$y++){
                    for($x=0;$x -lt $corner;$x++){
                        $dx=$radius-$x-0.5
                        $dy=$radius-$y-0.5
                        $coverage=[Math]::Max(0,[Math]::Min(1,$radius+0.5-[Math]::Sqrt($dx*$dx+$dy*$dy)))
                        if($coverage -ge 1){continue}
                        foreach($px in @($x,($size-1-$x))){
                            foreach($py in @($y,($size-1-$y))){
                                $color=$bitmap.GetPixel($px,$py)
                                $bitmap.SetPixel($px,$py,[Drawing.Color]::FromArgb([int]($color.A*$coverage),$color))
                            }
                        }
                    }
                }
                $bitmap.Save((Join-Path $env:SNOWYDAY_ICON_OUTPUT "$size.png"),[Drawing.Imaging.ImageFormat]::Png)
            } finally { $bitmap.Dispose() }
        }
    } finally { $source.Dispose() }
    """
    with tempfile.TemporaryDirectory(dir=BUILD) as output:
        subprocess.run(['powershell.exe','-NoProfile','-Command',script],check=True,
                       env={**os.environ,'SNOWYDAY_ICON_SOURCE':str(source.resolve()),
                            'SNOWYDAY_ICON_SIZES':','.join(map(str,sizes)),'SNOWYDAY_ICON_OUTPUT':output})
        write_icon(path,[(size,(Path(output)/f'{size}.png').read_bytes()) for size in sizes])


def bake_logo(path):
    # Decode the design PNG once at build time using Windows' bitmap decoder.
    script = """
    $ErrorActionPreference='Stop'
    Add-Type -AssemblyName System.Drawing
    $bitmap=[Drawing.Bitmap]::new($env:SNOWYDAY_LOGO_SOURCE)
    try {
        for($y=0;$y -lt $bitmap.Height;$y++){
            -join $(for($x=0;$x -lt $bitmap.Width;$x++){
                $pixel=$bitmap.GetPixel($x,$y)
                if($pixel.A -gt 0 -and $pixel.R -lt 128){'1'}else{'0'}
            })
        }
    } finally { $bitmap.Dispose() }
    """
    rows=subprocess.check_output(['powershell.exe','-NoProfile','-Command',script],
        env={**os.environ,'SNOWYDAY_LOGO_SOURCE':str(path.resolve())},text=True).splitlines()
    width,height=len(rows[0]),len(rows)
    runs=[f'M{m.start()} {y}h{len(m[0])}v1h-{len(m[0])}z' for y,row in enumerate(rows) for m in re.finditer('1+',row)]
    return f'<svg class="wordmark" aria-hidden="true" viewBox="0 0 {width} {height}" width="{width*6}" height="{height*6}" shape-rendering="crispEdges"><path fill="#f3f3f3" d="{"".join(runs)}"/></svg>'


def verify_runtime(runtime):
    # Test the files that will ship, with no fallback to the developer's tools.
    env = {k:v for k,v in os.environ.items() if not k.startswith(('SNOWYDAY_', 'PYTHON'))}
    env['PYTHONIOENCODING']='utf-8'
    env['SNOWYDAY_DATA_DIR']=str(runtime)
    result = subprocess.run([str(runtime/'python/python.exe'), '-B',
                             str(runtime/'editor/package_selftest.py')],
                            cwd=runtime, env=env, capture_output=True, timeout=240,
                            text=True, encoding='utf-8', errors='replace')
    if result.returncode or 'PASS: 6702 boot frames' not in result.stdout:
        raise RuntimeError('Package validation failed.\n'+result.stdout+result.stderr)
    print('Verified packaged runtime including 6702 streamed boot frames.',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python-home',type=Path,default=Path(sys.executable).parent)
    parser.add_argument('--electron-dist',type=Path,required=True,help='Extracted official Electron Windows x64 distribution')
    parser.add_argument('--rcedit',type=Path,help='Path to rcedit-x64.exe for Windows executable branding')
    parser.add_argument('--branded-electron',type=Path,help='Reuse a previously branded executable from the same Electron release')
    parser.add_argument('--v3-image','--stock-image',type=Path,default=Path(os.environ.get('SNOWYDAY_V3_IMAGE') or os.environ.get('SNOWYDAY_STOCK_IMAGE') or ROOT/'firmware/ECHO NANO V3.0.0/NANOV300.IMG'),help='Verified ECHO NANO V3.0.0 firmware base')
    parser.add_argument('--makensis',type=Path,help='Build an installer with the supplied NSIS compiler')
    parser.add_argument('--nanite-dir',type=Path,default=Path(os.environ.get('SNOWYDAY_FIRMWARE_TOOLS') or ROOT/'nanitecfw-main'))
    parser.add_argument('--logo',type=Path,help='Original PNG wordmark for this build')
    parser.add_argument('--icon',type=Path,help='PNG for the Windows executable icon')
    parser.add_argument('--output-name',help='EXE filename inside the output directory')
    parser.add_argument('--dist-dir',type=Path,default=DIST,help='Local build output directory')
    args=parser.parse_args()
    destination_dir=args.dist_dir.resolve()
    if not args.v3_image.is_file():
        parser.error('Provide the official ECHO NANO V3.0.0 image with --v3-image')
    app_package=ROOT/'electron'
    app_info=json.loads((app_package/'package.json').read_text(encoding='utf-8'))
    product=app_info['productName']
    installer=(BUILD_SCRIPTS/'SNOWYDAY.nsi').read_text(encoding='utf-8')
    if product != 'SNOWYDAY' or '!define STUDIO "SNOWYDAY"' not in installer.splitlines():
        raise ValueError('The display name must always be SNOWYDAY.')
    links=re.findall(r'^\s*CreateShortCut\s+"([^"]+)"',installer,re.I|re.M)
    if links != [r'${DIR}\${STUDIO}.lnk']:
        raise ValueError('The installer must create only SNOWYDAY shortcuts.')
    version=app_info['version']
    args.output_name=args.output_name or (f'{product}.Setup.{version}.exe' if args.makensis else f'{product}.Portable.{version}.exe')
    if Path(args.output_name).name != args.output_name or not args.output_name.lower().endswith('.exe'):
        raise ValueError('Output must be an EXE filename')
    BUILD.mkdir(parents=True,exist_ok=True);destination_dir.mkdir(parents=True,exist_ok=True)
    electron=args.electron_dist/'electron.exe'
    if not electron.is_file() or not (args.electron_dist/'resources/default_app.asar').is_file():
        raise ValueError('Expected an extracted Electron distribution')
    with electron.open('rb') as executable:
        executable.seek(0x3c)
        executable.seek(struct.unpack('<I',executable.read(4))[0])
        if executable.read(6)!=b'PE\0\0\x64\x86':
            raise ValueError('Electron must be a Windows x64 build')
    electron_version=(args.electron_dist/'version').read_text(encoding='utf-8').strip()
    for name in ('build_controls_v8.py','rknano_fw.py'):
        tool=args.nanite_dir/'tools'/name
        if not tool.is_file():raise FileNotFoundError(tool)
    branding=ROOT/'assets/branding'
    args.logo=args.logo or branding/'snowyday_logo.png'
    args.icon=args.icon or branding/'desktop_icon.png'
    wordmark=bake_logo(args.logo)
    icon=BUILD/'snowyday.ico'
    png_icon_file(args.icon,icon)
    cache=Path.home()/'AppData/Local/electron-builder/Cache/winCodeSign'
    rcedit=args.rcedit or next(iter(sorted(cache.glob('*/rcedit-x64.exe'))),None)
    branded=args.branded_electron or BUILD/'SNOWYDAY.exe'
    if not args.branded_electron:
        if rcedit is None or not rcedit.is_file():
            parser.error('Pass --rcedit with the path to rcedit-x64.exe')
        shutil.copyfile(electron,branded)
        run([rcedit,branded,'--set-icon',icon,
             '--set-version-string','FileDescription',product,
             '--set-version-string','ProductName',product,
             '--set-version-string','CompanyName','heirofplums',
             '--set-version-string','InternalName',product,
             '--set-version-string','OriginalFilename',branded.name,
             '--set-file-version',version,'--set-product-version',version])
    common=[CSC,'/nologo','/optimize+','/platform:x64','/r:System.dll','/r:System.Core.dll','/r:System.Drawing.dll','/r:System.Windows.Forms.dll']
    stdlib=BUILD/'python313.zip'
    with zipfile.ZipFile(stdlib,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for file in sorted((args.python_home/'Lib').rglob('*')):
            relative=file.relative_to(args.python_home/'Lib')
            if not file.is_file() or any(p in ('site-packages','test','tests','__pycache__','idlelib','tkinter','ensurepip','turtledemo') for p in relative.parts):continue
            if file.suffix in ('.py','.txt','.json','.pem','.pickle'):archive.write(file,relative.as_posix())
    payload=BUILD/'payload.zip'
    files={}
    def add(source,destination):files[destination]=source
    def tree(source,destination):
        for file in source.rglob('*'):
            if file.is_file() and '__pycache__' not in file.parts and file.suffix not in ('.pyc','.pyo'):
                add(file,destination+'/'+file.relative_to(source).as_posix())
    tree(args.electron_dist,'electron')
    files.pop('electron/electron.exe')
    files.pop('electron/resources/default_app.asar')
    add(branded,'electron/SNOWYDAY.exe')
    tree(app_package,'electron/resources/app')
    add(icon,'electron/resources/app/snowyday.ico')
    for name in ('python.exe','python3.dll','python313.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt'):add(args.python_home/name,'python/'+name)
    add(stdlib,'python/python313.zip')
    for file in (args.python_home/'DLLs').iterdir():
        if file.suffix in ('.pyd','.dll') and not any(part in file.name.lower() for part in ('tk','tcl','_test')):add(file,'python/DLLs/'+file.name)
    add(ROOT/'core/snowyday-core.exe','core/snowyday-core.exe')
    for name in ('server.py','native_engine.py','menu_layout.py','firmware.py','boot.py','configuration.py','control_configuration.py',
                 'verify_configuration.py','verify_candidate.py','package_selftest.py',
                 'uac_v3.py','verify_uac.py','native_v3.py','build_variant.py',
                 'external_boot.py','verify_external_boot.py','screensaver.py',
                 'saver_settings.py','saver_runtime.py','gapless_audio.py',
                 'gapless_cue.py','gapless_flac.py','gapless_mp3.py',
                 'gapless_codecs.py','gapless_v3.py','verify_gapless.py',
                 'library_v3.py','library_text.py','player_text.py','playback_v3.py',
                 'verify_music.py','notice_v3.py','power_press.py','shutdown_scanner.py',
                 'softlock.py','softlock_volume.py','scan/symbols.py','scan/refresh.bin','scan/LICENSE'):
        add(EDITOR/name,'editor/'+name)
    tree(EDITOR/'web','editor/web')
    files.pop('editor/web/snowyday-logo.svg',None)
    page=(EDITOR/'web/index.html').read_text(encoding='utf-8')
    page=re.sub(r'<svg class="wordmark".*?</svg>',lambda _:wordmark,page,count=1,flags=re.S)
    page=page.replace('<body>','<body>\n<div id="studio-splash" aria-hidden="true">'+wordmark+'</div>',1)
    (BUILD/'variant-index.html').write_text(page,encoding='utf-8')
    add(BUILD/'variant-index.html','editor/web/index.html')
    for name in ('build_controls_v8.py','rknano_fw.py'):
        add(args.nanite_dir/'tools'/name,'nanitecfw-main/tools/'+name)
    tree(ROOT/'firmware/analysis/python-deps','firmware/analysis/python-deps')
    if hashlib.sha256(args.v3_image.read_bytes()).hexdigest() != '5970e2653fc098c6e85601f1a5701140fe9c23c2e58a2d022af749c86e342780':
        raise ValueError('Unexpected ECHO NANO V3.0.0 source')
    add(args.v3_image,'firmware/ECHO NANO V3.0.0/NANOV300.IMG')
    notices=BUILD_SCRIPTS/'THIRD-PARTY-NOTICES.txt'
    add(notices,notices.name)
    license=args.nanite_dir/'LICENSE'
    if license.is_file():add(license,'nanitecfw-main/LICENSE')
    output=destination_dir/args.output_name
    pth='.\npython313.zip\nDLLs\n../editor\n../nanitecfw-main\nimport site\n'
    if args.makensis:
        nsis_cache=args.makensis.resolve().parent
        if nsis_cache.name.lower()=='bin':
            nsis_cache=nsis_cache.parent
        plugins=next((dll.parent for dll in sorted(nsis_cache.parent.glob(
            'nsis-resources-*/plugins/x86-unicode/SpiderBanner.dll'))),None)
        if plugins is None:
            raise FileNotFoundError('The electron-builder NSIS cache is missing SpiderBanner.dll')
        close_studio=BUILD/'CloseInstalledStudio.exe'
        run([CSC,'/nologo','/optimize+','/platform:x64','/target:winexe',
             '/out:'+str(close_studio),BUILD_SCRIPTS/'CloseInstalledStudio.cs'])
        with tempfile.TemporaryDirectory(prefix='installer-',dir=BUILD) as folder:
            staging=Path(folder)
            for name,file in files.items():
                destination=staging/name
                destination.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(file,destination)
            (staging/'python/python313._pth').write_text(pth,encoding='ascii')
            verify_runtime(staging)
            run([args.makensis,'/V2',f'/DSTAGING={staging}',f'/DOUTPUT={output}',
                 f'/DICON={icon}',f'/DVERSION={version}',f'/DPLUGINS={plugins}',
                 f'/DCLOSE_STUDIO={close_studio}',BUILD_SCRIPTS/'SNOWYDAY.nsi'])
    else:
        with zipfile.ZipFile(payload,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            for name,file in sorted(files.items()):archive.write(file,name)
            archive.writestr('python/python313._pth',pth)
        with tempfile.TemporaryDirectory(prefix='verify-portable-',dir=BUILD) as folder:
            with zipfile.ZipFile(payload) as archive:
                for member in archive.namelist():
                    if not member.startswith('electron/'):
                        archive.extract(member,folder)
            verify_runtime(Path(folder))
        version_file=BUILD/'PortableVersion.cs'
        version_file.write_text(f'[assembly: System.Reflection.AssemblyVersion("{version}.0")]\n'
                                f'[assembly: System.Reflection.AssemblyFileVersion("{version}.0")]\n',encoding='ascii')
        run(common+['/target:winexe','/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll','/win32manifest:'+str(BUILD_SCRIPTS/'app.manifest'),'/win32icon:'+str(icon),'/resource:'+str(payload)+',snowyday.payload','/out:'+str(output),BUILD_SCRIPTS/'PortableLauncher.cs',version_file])
    with output.open('rb') as executable:
        digest=hashlib.file_digest(executable,'sha256').hexdigest()
    manifest=dict(file=output.name,bytes=output.stat().st_size,sha256=digest,
                  platform='Windows x64',python='3.13 bundled',ui='Electron with bundled Chromium',
                  electronVersion=electron_version,signed=False,
                  package='NSIS installer' if args.makensis else 'portable executable',
                  stockFirmware='bundled')
    manifest['longBootAnimations']='automatic'
    manifest['firmwareBase']='3.0.0'
    manifest['engine']='snowyday-core (C)'
    manifest['engineSha256']=hashlib.sha256((ROOT/'core/snowyday-core.exe').read_bytes()).hexdigest()
    manifest['version']=version
    if args.logo:manifest['logo']=dict(file=args.logo.name,sha256=hashlib.sha256(args.logo.read_bytes()).hexdigest())
    if args.icon:manifest['icon']=dict(file=args.icon.name,sha256=hashlib.sha256(args.icon.read_bytes()).hexdigest())
    (destination_dir/(output.stem+'-manifest.json')).write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    dist_notices=destination_dir/notices.name
    if not args.makensis and (not dist_notices.exists() or dist_notices.read_bytes()!=notices.read_bytes()):
        shutil.copyfile(notices,dist_notices)
    print(json.dumps(manifest,indent=2),flush=True)


if __name__=='__main__':main()
