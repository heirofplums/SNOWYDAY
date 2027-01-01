// Start only the local C service, with no developer runtime on PATH. Exercise the
// same routes and paired download implementation as the desktop. No USB access.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { createHash } = require('node:crypto');
const { setTimeout: delay } = require('node:timers/promises');
const { saveFirmware } = require('../electron/firmware-download.cjs');

const root = path.resolve(__dirname,'..');
const runtime = path.resolve(process.argv[2] || root);
const packed = runtime !== root;
const stock = 'firmware/ECHO NANO V3.0.0/NANOV300.IMG';
const projects = process.env.SNOWYDAY_TEST_PROJECTS || path.join(root,'projects');
const imageName = 'NANOV300.IMG', bootName = 'SNOWBOOT.BIN';
const hash = b=>createHash('sha256').update(b).digest('hex');

async function service(profile, run) {
  const env = Object.fromEntries(Object.entries(process.env).filter(([k])=>!/^SNOWYDAY_|^PYTHON|^PATH$/i.test(k)));
  const builds = path.join(profile,'output');
  Object.assign(env, {
    PATH:path.join(process.env.SystemRoot,'System32'), SNOWYDAY_DESKTOP:'1',
    SNOWYDAY_V3_IMAGE:packed ? path.join(runtime,stock) : process.env.SNOWYDAY_V3_IMAGE || path.join(root,stock),
    SNOWYDAY_WEB:path.join(runtime,packed?'editor/web':'src/web'),
    SNOWYDAY_DATA_DIR:path.join(profile,'data'), SNOWYDAY_OUTPUT_DIR:builds,
    SNOWYDAY_PREVIOUS_DATA_DIR:path.join(profile,'previous'),
  });
  const child = spawn(path.join(runtime,'core/snowyday-core.exe'),['serve'],
    {env, cwd:runtime, windowsHide:true, stdio:['ignore','pipe','inherit']});
  const done = once(child,'exit');
  let token;
  try {
    const line = await Promise.race([once(child.stdout,'data',{signal:AbortSignal.timeout(20000)}).then(([b])=>b.toString().trim()),
      done.then(([code])=>'Service exited '+code)]);
    assert.match(line,/^SNOWYDAY http:\/\/127\.0\.0\.1:\d+$/);
    const origin = line.slice(9);
    async function request(route, value, expected=200) {
      const options = {headers:{Origin:origin}, signal:AbortSignal.timeout(60000),redirect:'error'};
      if (value !== undefined) Object.assign(options,{method:'POST',body:JSON.stringify(value),
        headers:{...options.headers,'Content-Type':'application/json','X-Snowyday-Token':token}});
      const r = await fetch(origin+route,options);
      if (r.status!==expected) throw new Error(route+' returned '+r.status+' '+(await r.text()).slice(0,250));
      return r;
    }
    const api = async (...args)=>(await request(...args)).json();
    token = (await api('/api/session')).token;
    assert.match(token,/^[\da-f]{64}$/);
    await run({origin,builds,api,request});
    await api('/api/shutdown',{});
    assert.equal((await Promise.race([done,delay(8000,[-1],{ref:false})]))[0],0);
  } finally {
    if (child.exitCode===null && child.signalCode===null) { child.kill(); await done; }
  }
}

// Decode the LCD columns independently from the compiler. Each set bit is black.
function pixels(bytes,offset,bits,label) {
  assert.equal(bits.length,4096);
  for (let i=0;i<4096;i++) {
    const x=i%128, y=i>>7;
    const bit=(bytes[offset+4*x+(y>>3)]>>(y&7))&1;
    if (49-bit!==bits.charCodeAt(i)) assert.fail(label+' pixel mismatch at '+x+','+y);
  }
}
async function build(ctx,project,profile,streamed) {
  const {api,origin,request,builds} = ctx;
  const {id}=await api('/api/build',project,202);
  assert.match(id,/^\d{8}-\d{6}-[a-f0-9]{6}$/);
  let job;
  for (let i=0;i<1900;i++) {
    job=await api('/api/jobs/'+id);
    if (job.status!=='building') break;
    await delay(100);
  }
  assert.equal(job.status,'ready',job.message);
  const m=job.manifest;
  assert.equal(m.engine,'snowyday-core '+require('../package.json').version);
  assert.deepEqual(await api('/download/'+id+'/manifest.json'),m);
  const log=await (await request('/download/'+id+'/TEST-RESULTS.txt')).text();
  assert.ok(log.includes('SNOWYDAY CORE '+require('../package.json').version+' / NATIVE CHECKS'));
  assert.match(log,/PASS: native checks completed/);
  const downloads=path.join(profile,'downloads-'+id);
  const result=await saveFirmware({origin,id,name:streamed?bootName:imageName},builds,downloads,console.error);
  assert.equal(result.paired,streamed);
  const image=fs.readFileSync(path.join(downloads,imageName));
  assert.equal(hash(image),m.sha256);
  const base=image.readUInt32LE(0x14c);
  let index=240;
  const {frames,key,skip,knob}=project.intro;
  if (streamed) {
    const data=fs.readFileSync(path.join(downloads,bootName));
    assert.equal(hash(data),m.externalBoot.sha256);
    assert.equal(data.length,(frames.length+1)*512);
    assert.equal(data.toString('ascii',0,4),'SDB1');
    assert.equal(data.readUInt32LE(4),frames.length);
    assert.equal(data.readUInt32LE(8),Math.round(1000/project.animationFps.boot));
    assert.equal(data[12],skip?(key==='VOLUME'?12:64):0);
    assert.equal(data[13],Number(Boolean(skip&&knob)));
    frames.forEach((frame,i)=>pixels(data,512*(i+1),frame,'Boot '+i));
  } else {
    assert.equal(m.externalBoot,undefined);
    assert.deepEqual(fs.readdirSync(downloads),[imageName]);
    await request('/download/'+id+'/'+bootName,undefined,404);
  }
  for (const frame of [...(streamed?[]:frames),...project.shutdownFrames]){
    const row=base+32+16*index++;
    assert.equal(image.readUInt32LE(row+8),512);
    pixels(image,base+image.readUInt32LE(row+12),frame,'Embedded '+(index-1));
  }
  console.log('PASS: '+frames.length+' boot + '+project.shutdownFrames.length+' shutdown. '+fs.readdirSync(downloads).join(' + '));
  return id;
}

test('SNOWYDAY native service, autosave, frame order and downloads',{timeout:275000},async()=>{
  fs.mkdirSync(path.join(root,'.build'),{recursive:true});
  const profile=fs.mkdtempSync(path.join(root,'.build','service-test-'));
  let lastId;
  try {
    const previous=path.join(profile,'previous');
    fs.mkdirSync(previous);
    fs.writeFileSync(path.join(previous,'updater-date.txt'),'20291231');
    await service(profile,async ctx=>{
      const {api,request}=ctx;
      const state=await api('/api/state');
      assert.equal(state.assets.length,245);
      if (packed) {
        const page=await (await request('/')).text();
        assert.ok(!page.includes('<!-- device-') && page.includes('id="studio-splash"'));
        assert.ok(page.includes('<title>SNOWYDAY</title>'));
      }
      const frames=['10','01','00','11'].map(s=>s.repeat(2048));
      const small={...state.project,name:'SNOWYDAY  ☃',wideMenus:true,
        intro:{skip:true,knob:true,replace:true,key:'VOLUME',frames},
        shutdownFrames:frames.toReversed(),animationFps:{boot:25,shutdown:20}};
      await api('/api/project',small);
      assert.deepEqual((await api('/api/state')).project.intro.frames,frames);
      await api('/api/build',{...small,shutdownControl:{...small.shutdownControl,key:'none'}},400);
      lastId=await build(ctx,small,profile,false);
      assert.equal((await api('/api/jobs/'+lastId)).manifest.updaterDate,'20300101');
      const legacy=path.join(profile,'Builds','older-build');
      fs.mkdirSync(legacy,{recursive:true});
      fs.writeFileSync(path.join(legacy,'manifest.json'),JSON.stringify({updaterDate:'20300227',rollbackDate:'20300228'}));
      lastId=await build(ctx,small,profile,false);
      assert.equal((await api('/api/jobs/'+lastId)).manifest.updaterDate,'20300301');
      for (const [file,boot,shutdown] of [['Boot-6528-previous',6528,60],['Boot-6702',6702,30]]) {
        const source=path.join(projects,file+'.snowyday');
        if (!fs.existsSync(source)) continue;
        const actual=JSON.parse(fs.readFileSync(source,'utf8'));
        assert.equal(actual.intro.frames.length,boot);
        assert.equal(actual.shutdownFrames.length,shutdown);
        lastId=await build(ctx,actual,profile,true);
      }
    });
    await service(profile,async ({api})=>{
      assert.equal((await api('/api/state')).project.name,'SNOWYDAY  ☃');
      await api('/api/jobs/'+lastId,undefined,404);
    });
    assert.equal(fs.readFileSync(path.join(profile,'previous/updater-date.txt'),'ascii'),'20291231');
  } finally {
    if (path.dirname(profile)===path.join(root,'.build') && path.basename(profile).startsWith('service-test-'))
      fs.rmSync(profile,{recursive:true,force:true,maxRetries:4});
  }
});
