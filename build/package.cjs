// Only files explicitly staged here may ship. The same verified tree feeds both packages.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const hash = file => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const read = file => fs.readFileSync(file, 'utf8');
const copy = (from,to) => {
  fs.mkdirSync(path.dirname(to),{recursive:true});
  fs.copyFileSync(from,to);
};
const sizes = [16,20,22,24,28,32,40,48,64,96,128,256];
const webFiles = ['index.html','app.js','frame-import.js','style.css','mark.svg','project_icon.png',
  'upload_icon.png','device-buttons.svg','device-screen.svg','brand-glyphs.json'];
const firmwareHash = '5970e2653fc098c6e85601f1a5701140fe9c23c2e58a2d022af749c86e342780';

function ico(folder) {
  const header = Buffer.alloc(6 + 16*sizes.length);
  header.writeUInt16LE(1,2);
  header.writeUInt16LE(sizes.length,4);
  let offset = header.length;
  const data = sizes.map((size,i) => {
    const file = fs.readFileSync(path.join(folder,size+'.png'));
    assert.equal(file.readUInt32BE(16),size);
    assert.equal(file.readUInt32BE(20),size);
    const start = 6+16*i;
    header[start] = header[start+1] = size%256;
    header.writeUInt16LE(1,start+4);
    header.writeUInt16LE(32,start+6);
    header.writeUInt32LE(file.length,start+8);
    header.writeUInt32LE(offset,start+12);
    offset += file.length;
    return file;
  });
  return Buffer.concat([header, ...data]);
}

function logo(rows) {
  const width = rows[0].length;
  assert.ok(width && rows.every(row => row.length === width && /^[10]+$/.test(row)));
  const lines = rows.flatMap((row,y) => Array.from(row.matchAll(/1+/g),m =>
    'M'+m.index+' '+y+'h'+m[0].length+'v1h-'+m[0].length+'z'));
  return '<svg class="wordmark" aria-hidden="true" viewBox="0 0 '+width+' '+rows.length+
    '" width="'+width*6+'" height="'+rows.length*6+'" shape-rendering="crispEdges"><path fill="#f3f3f3" d="'+lines.join('')+'"/></svg>';
}

module.exports = ({ at, build, env, run, resolveInput, productName, version, cache, stock, dlls }) => {
  const icon = at('.build/snowyday.ico');
  const wordmark = at('assets/branding/snowyday_logo.png');
  const tile = at('assets/branding/desktop_icon.png');
  const web = at('.build/editor/web');
  const csc = resolveInput('SNOWYDAY_CSC',path.join(env.SystemRoot,'Microsoft.NET/Framework64/v4.0.30319/csc.exe'));
  const helper = at('.build/WindowsAssets.exe');
  const installer = read(at('build/SNOWYDAY.nsi'));
  const shortcuts = Array.from(installer.matchAll(/^\s*CreateShortCut\s+"([^"]+)"/gmi), m => m[1]);
  assert.match(installer,/^!define STUDIO "SNOWYDAY"\s*$/m);
  assert.ok(installer.includes('Name "${STUDIO}"') && installer.includes('"DisplayName" "${STUDIO}"'));
  assert.deepEqual(shortcuts, ['${DIR}\\${STUDIO}.lnk']);
  assert.ok(read(at('build/app.manifest')).includes('version="'+version+'.0"'));
  for (const dir of ['$DESKTOP','$SMPROGRAMS']) assert.ok(installer.includes('!insertmacro InstallLink "'+dir+'"'));

  function prepareWeb() {
    const output = at('.build/icon');
    fs.mkdirSync(output,{recursive:true});
    run(csc,['/nologo','/optimize+','/platform:x64','/target:exe','/r:System.Drawing.dll',
      '/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll','/out:'+helper,at('build/WindowsAssets.cs')]);
    const rows = run(helper,['art',tile,sizes.join(','),output,wordmark],
      {stdio:['ignore','pipe','inherit'],encoding:'utf8'}).stdout.trim().split(/\r?\n/);
    fs.writeFileSync(icon,ico(output));
    const mark = logo(rows);
    let page = read(at('src/web/index.html'));
    for (const side of ['buttons','screen']) {
      const svg = read(at('src/web/device-'+side+'.svg'));
      const view = /<svg\b[^>]*\bviewBox="([^"]+)"/.exec(svg)?.[1];
      const paths = svg.slice(svg.indexOf('>')+1,svg.lastIndexOf('</svg>'));
      const marker = '><!-- device-'+side+' -->';
      assert.ok(view && paths.includes('<path') && page.split(marker).length===2,'Missing device '+side+' view');
      page = page.replace(marker,()=>' viewBox="'+view+'">'+paths);
    }
    page = page.replace(/<svg class="wordmark"[\s\S]*?<\/svg>/,mark)
      .replace('<body>','<body>\n<div id="studio-splash" aria-hidden="true">'+mark+'</div>');
    assert.equal(page.split(mark).length,3,'Missing logo or splash screen');
    fs.mkdirSync(web,{recursive:true});
    fs.writeFileSync(path.join(web,'index.html'),page);
    for (const name of webFiles.slice(1)) copy(at('src/web',name),path.join(web,name));
  }

  function stage(root,electron,rcedit) {
    assert.equal(hash(env.SNOWYDAY_V3_IMAGE),firmwareHash,'Unexpected ECHO NANO V3.0.0 image');
    const electronVersion = read(path.join(electron,'version')).trim();
    const branded = path.join(root,'electron/SNOWYDAY.exe');
    const raw = path.join(electron,'electron.exe');
    const header = Buffer.alloc(1024);
    const fd = fs.openSync(raw,'r');
    try { fs.readSync(fd,header); } finally { fs.closeSync(fd); }
    assert.equal(header.readUInt16LE(header.readUInt32LE(0x3c)+4),0x8664,'Expected Windows x64 Electron');
    assert.ok(fs.existsSync(path.join(electron,'resources/default_app.asar')));
    // Avoid accidentally packaging a development app from a reused Electron directory.
    for (const entry of fs.readdirSync(electron,{withFileTypes:true})) {
      if (entry.name==='electron.exe' || entry.name==='resources') continue;
      if (!entry.isFile() && entry.name!=='locales') throw new Error('Unexpected Electron folder '+entry.name);
      fs.cpSync(path.join(electron,entry.name),path.join(root,'electron',entry.name),{recursive:true});
    }
    copy(raw,branded);
    run(rcedit,[branded,'--set-icon',icon,
      ...Object.entries({FileDescription:productName,ProductName:productName,CompanyName:'heirofplums',
        InternalName:productName,OriginalFilename:'SNOWYDAY.exe'}).flatMap(([key,value])=>['--set-version-string',key,value]),
      '--set-file-version',version,'--set-product-version',version]);
    for (const name of ['main.cjs','firmware-download.cjs','preload.cjs','package.json']) {
      copy(at('electron',name),path.join(root,'electron/resources/app',name));
    }
    copy(icon,path.join(root,'electron/resources/app/snowyday.ico'));
    for (const file of webFiles) copy(path.join(web,file),path.join(root,'editor/web',file));
    for (const [from,to] of Object.entries({'core/vendor/LICENSE':'cJSON.txt','core/vendor/unicorn-COPYING':'Unicorn.txt',
      'core/vendor/Visual-C-Runtime-2015-2022-License.docx':'Visual-C-Runtime.docx',
      'core/vendor/capstone-LICENSE.txt':'Capstone.txt','src/scan/LICENSE':'Scan.txt'})) copy(at(from),path.join(root,'licenses',to));
    copy(at('build/THIRD-PARTY-NOTICES.txt'),path.join(root,'THIRD-PARTY-NOTICES.txt'));
    const nativeFiles = {};
    for (const file of ['snowyday-core.exe',...dlls]) {
      const dest = path.join(root,'core',file);
      copy(at('core',file),dest);
      nativeFiles[file] = hash(dest);
    }
    copy(env.SNOWYDAY_V3_IMAGE,path.join(root,stock));
    for (const name of fs.readdirSync(root,{recursive:true})) {
      if (/(^|[\\/])python|\.py(c|d|o)?$/i.test(name)) throw new Error('Unexpected dependency '+name);
    }
    return {electronVersion,nativeFiles};
  }


  function bundle(electron,withSetup) {
    const find = (folder,suffix) => fs.existsSync(folder) ? fs.readdirSync(folder).sort().reverse().map(name=>path.join(folder,name,suffix))
      .find(file=>fs.existsSync(file)) : undefined;
    const rcedit = resolveInput('SNOWYDAY_RCEDIT',find(path.join(cache,'winCodeSign'),'rcedit-x64.exe') || at('.tools/rcedit-x64.exe'));
    const common = ['/nologo','/optimize+','/platform:x64','/target:winexe'];
    const dist = at('dist');
    const scratch = fs.mkdtempSync(path.join(build,'package-'));
    const root = path.join(scratch,'runtime');
    fs.mkdirSync(dist,{recursive:true});
    try {
      prepareWeb();
      const {electronVersion,nativeFiles} = stage(root,electron,rcedit);
      const isolated = Object.fromEntries(Object.entries(env).filter(([k])=>!/^SNOWYDAY_|^PYTHON|^PATH$/i.test(k)));
      isolated.PATH = path.join(env.SystemRoot,'System32');
      isolated.SNOWYDAY_V3_IMAGE = path.join(root,stock);
      run(path.join(root,'core/snowyday-core.exe'),['self-test'],{env:isolated,cwd:root,timeout:240000});
      run(process.execPath,['tests/native-service.cjs',root],{timeout:300000});
      const artifacts = [];
      function record(file,kind) {
        const name = path.basename(file);
        const asset = p=>({file:path.basename(p),sha256:hash(p)});
        const manifest = {file:name,bytes:fs.statSync(file).size,sha256:hash(file),version,platform:'Windows x64',
          runtime:'Native C service',ui:'Electron with bundled Chromium',electronVersion,signed:false,
          package:kind,stockFirmware:'bundled',longBootAnimations:'automatic',firmwareBase:'3.0.0',
          engine:'snowyday-core (C)',engineSha256:nativeFiles['snowyday-core.exe'],nativeFiles,logo:asset(wordmark),icon:asset(tile)};
        const metadata = file.slice(0,-4)+'-manifest.json';
        fs.writeFileSync(metadata,JSON.stringify(manifest,null,2)+'\n');
        artifacts.push(file,metadata);
      }
      const archive = path.join(scratch,'payload.zip');
      const revision = path.join(scratch,'PortableVersion.cs');
      const portable = path.join(scratch,'SNOWYDAY.Portable.'+version+'.exe');
      run(helper,['zip',root,archive]);
      fs.writeFileSync(revision,['AssemblyVersion','AssemblyFileVersion'].map(name=>
        '[assembly: System.Reflection.'+name+'("'+version+'.0")]\n').join(''));
      run(csc,[...common,'/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll',
        '/r:System.Windows.Forms.dll','/win32manifest:'+at('build/app.manifest'),'/win32icon:'+icon,
        '/resource:'+archive+',snowyday.payload','/out:'+portable,at('build/PortableLauncher.cs'),revision]);
      record(portable,'portable executable');
      if (withSetup) {
        const nsis = resolveInput('SNOWYDAY_MAKENSIS',path.join(cache,'nsis/nsis-3.0.4.1/makensis.exe'));
        const base = path.dirname(nsis);
        const plugin = find(path.dirname(path.basename(base).toLowerCase()==='bin'?path.dirname(base):base),
          'plugins/x86-unicode/SpiderBanner.dll');
        if (!plugin) throw new Error('Missing NSIS SpiderBanner.dll in the electron-builder cache.');
        const close = path.join(scratch,'CloseInstalledStudio.exe');
        run(csc,[...common,'/out:'+close,at('build/CloseInstalledStudio.cs')]);
        const setup = path.join(scratch,'SNOWYDAY.Setup.'+version+'.exe');
        run(nsis,['/V2','/DSTAGING='+root,'/DOUTPUT='+setup,'/DICON='+icon,'/DVERSION='+version,
          '/DPLUGINS='+path.dirname(plugin),'/DCLOSE_STUDIO='+close,at('build/SNOWYDAY.nsi')]);
        record(setup,'NSIS installer');
      }
      // Leave previous builds intact until all requested packages have succeeded.
      for (const file of artifacts) {
        const target = path.join(dist,path.basename(file));
        fs.renameSync(file,target);
        if (file.endsWith('.exe')) console.log('Built '+target);
      }
      copy(at('build/THIRD-PARTY-NOTICES.txt'),path.join(dist,'THIRD-PARTY-NOTICES.txt'));
      fs.writeFileSync(path.join(dist,'RELEASE_NOTES.md'),read(at('RELEASE_NOTES.md')).split(/\r?\n# SNOWYDAY /)[0].trimEnd()+'\n');
    } finally {
      // The only removable folder is the unique scratch directory created by this invocation.
      if (path.dirname(scratch)===build && path.basename(scratch).startsWith('package-'))
        fs.rmSync(scratch,{recursive:true,force:true,maxRetries:4});
    }
  }
  return {prepareWeb,bundle};
};
