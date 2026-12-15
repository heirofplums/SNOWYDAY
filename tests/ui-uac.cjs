// Offline renderer test against the real validation and build code. No USB access.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
const root = path.join(__dirname, '../src');
const output = path.join(__dirname, 'output');
fs.mkdirSync(output,{recursive:true});
const out = fs.mkdtempSync(path.join(output, 'uac-check-'));
function python(source, input = {}) {
  return execFileSync('python', ['-B', '-c', 'import json,sys,server,firmware\n' + source], {
    cwd: root, maxBuffer:4194304, encoding:'utf8', input:JSON.stringify(input),
    env: {...process.env, PYTHONIOENCODING:'utf-8', SNOWYDAY_DESKTOP:'1',
      SNOWYDAY_BASE_DATA_DIR:out, SNOWYDAY_DATA_DIR:out, SNOWYDAY_OUTPUT_DIR:out}
  });
}
(async () => {
 const browser = await chromium.launch({headless:true, executablePath:process.env.SNOWYDAY_CHROME||'C:/Program Files/Google/Chrome/Application/chrome.exe'});
 try {
  const page = await browser.newPage({viewport:{width:1300,height:760}});
  page.setDefaultTimeout(10000);
  const errors=[];
  page.on('pageerror',e=>errors.push(String(e)));
  const html=python('sys.stdout.buffer.write(server.studio_page())');
  let saved=JSON.parse(python('print(json.dumps(server.saved_project()))')), job, builds=0;
  const assets=JSON.parse(python('im=firmware.stock_image();print(json.dumps([dict(a,pixels=firmware.pixels(im,a)) for a in firmware.asset_table(im)]))'));
  await page.route('**/*',async route=>{
   const url=new URL(route.request().url()), p=url.pathname;
   if(url.hostname!=='snowyday.test')return route.abort();
   if(p==='/')return route.fulfill({body:html,contentType:'text/html; charset=utf-8'});
   if(p==='/api/state')return route.fulfill({json:{token:'test',desktop:true,project:saved,assets}});
   if(p.startsWith('/api/assets/'))return route.fulfill({json:assets[+p.split('/').pop()]});
   if(p==='/api/project'){
    saved=JSON.parse(python('print(json.dumps(firmware.validate_project(json.load(sys.stdin))))',route.request().postDataJSON()));
    return route.fulfill({json:{saved:true}});
   }
   if(p==='/api/build'){
    const id='build-'+(++builds);
    job=JSON.parse(python("p=firmware.validate_project(json.load(sys.stdin))\nserver.JOBS['"+id+"']={'id':'"+id+"'}\nserver.build_job('"+id+"',p)\nprint(json.dumps(server.JOBS['"+id+"']))",route.request().postDataJSON()));
    assert.equal(job.status,'ready',job.message);
    return route.fulfill({json:{id}});
   }
   if(p.startsWith('/api/jobs/'))return route.fulfill({json:job});
   const file=path.join(root,'web',path.basename(p));
   if(fs.existsSync(file))return route.fulfill({path:file});
   return route.abort();
  });
  await page.goto('http://snowyday.test/');
  const tab=t=>page.click('[data-tab="'+t+'"]');
  await tab('buttons');
  assert.equal(await page.locator('[data-tab]').count(),4);
  assert.equal(await page.locator('#firmware-base').count(),0);
  const double=page.locator('[data-binding="double"]');
  const favorite='ADD TO FAVORITE';
  await page.click('[data-environment="playback"]');
  assert.equal(await double.inputValue(),'REPEAT MODE');
  await page.click('[data-hotspot="rocker"]');
  const previous=page.locator('[data-binding="down_double"]');
  assert.equal(await previous.inputValue(),favorite);
  await previous.selectOption('NONE');
  await page.click('[data-hotspot="select"]');
  await page.selectOption('[data-binding="hold"]',favorite);
  for(const env of ['menu','scroll','confirm']){
   await page.click('[data-environment="'+env+'"]');
   assert.ok(!(await page.locator('[data-binding] option').allTextContents()).includes(favorite));
   assert.ok(!(await double.locator('option').allTextContents()).includes(favorite));
  }
  await tab('menus');
  await page.click('[data-menu-pick="4"]');
  const item=page.locator('[data-menu-feature="2"]');
  assert.ok(await item.isDisabled());
  assert.ok(!(await item.isChecked()));
  await page.screenshot({path:path.join(out,'menus.png')});
  await tab('functions');
  assert.ok(await page.locator('[data-feature-switch="memory"]').isVisible());
  await page.click('[data-function-detail="uac"]');
  assert.match(await page.locator('#function-list').innerText(),/MOVES SELECTION TO SETTINGS/);
  const toggle = page.locator('[data-feature-switch="uacInSettings"]');
  await toggle.waitFor();
  assert.equal(await toggle.getAttribute('aria-checked'),'false');
  await toggle.click();
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.uacInSettings,true);
  assert.equal(saved.configuration.bindings.select.playback.double,'REPEAT MODE');
  assert.equal(saved.configuration.bindings.select.playback.hold,favorite);
  assert.equal(saved.configuration.menus[4].features[2],true);
  await page.reload();
  await tab('menus');
  await page.click('[data-menu-pick="4"]');
  assert.ok(await item.isEnabled());
  assert.ok(await item.isChecked());
  await item.click();
  assert.ok(await item.isDisabled());
  await tab('functions');
  assert.equal(await toggle.getAttribute('aria-checked'),'false');
  await toggle.click();
  await page.click('[data-function-detail="uac"]');
  await toggle.waitFor();
  assert.equal(await toggle.getAttribute('aria-checked'),'true');
  await page.waitForTimeout(350);
  await page.screenshot({path:path.join(out,'settings.png')});
  console.log(out);
  for(const location of ['System Settings','USB DAC']){
   await page.click('#generate',{timeout:60000});
   await page.waitForSelector('.downloads a[href$="NANOV300.IMG"]',{timeout:25000});
   assert.equal(job.manifest.uacLocation,location);
   assert.ok(fs.existsSync(path.join(out,job.id,'NANOV300.IMG')));
   await page.locator('#dialog .close').click();
   if(location==='System Settings') await toggle.click();
  }
  assert.equal(await toggle.getAttribute('aria-checked'),'false');
  saved.intro={replace:true,skip:true,key:'SELECT',knob:false,
   frames:Array.from({length:512},(_,i)=>i.toString(2).padStart(4096,'0'))};
  await page.reload();
  await page.click('#generate',{timeout:60000});
  await page.waitForSelector('.downloads a[href$="SNOWBOOT.BIN?paired=1"]',{timeout:60000});
  assert.equal(job.manifest.externalBoot.frames,512);
  assert.equal(fs.statSync(path.join(out,job.id,'SNOWBOOT.BIN')).size,513*512);
  assert.equal(await page.locator('.downloads a[href$="NANOV300.IMG?paired=1"]').count(),1);
  assert.match(await page.locator('#dialog').innerText(),/USB upload copies both/i);
  await page.screenshot({path:path.join(out,'long-boot.png')});
  assert.deepEqual(errors,[]);
  console.log('PASS  Unified Functions, adaptive menus, playback-only Favorite, save/load and automatic paired downloads');
 } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
