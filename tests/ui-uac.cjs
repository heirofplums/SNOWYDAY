// Offline renderer test against the real validation and build code. No USB access.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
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
  await page.addInitScript(()=>{
   window.snowydayDesktop={command(){}, onMessage(listener){window.studioNotify=listener;}};
  });
  const html=python('sys.stdout.buffer.write(server.studio_page())');
  let saved=JSON.parse(python('print(json.dumps(server.saved_project()))')), job, builds=0;
  let holdSave,failSave=false;
  const shuffleIcon=python('print(firmware.SHUFFLE_ICON)').trim();
  const screensaverDefault=JSON.parse(python('print(json.dumps(server.screensaver.default_frames()))'));
  const assets=JSON.parse(python('im=firmware.stock_image();print(json.dumps([dict(a,pixels=firmware.pixels(im,a)) for a in firmware.asset_table(im)]))'));
  await page.route('**/*',async route=>{
   const url=new URL(route.request().url()), p=url.pathname;
   if(url.hostname!=='snowyday.test')return route.abort();
   if(p==='/')return route.fulfill({body:html,contentType:'text/html; charset=utf-8'});
   if(p==='/api/state')return route.fulfill({json:{token:'test',desktop:true,project:saved,assets,shuffleIcon,screensaverDefault}});
   if(p.startsWith('/api/assets/'))return route.fulfill({json:assets[+p.split('/').pop()]});
   if(p==='/api/project'){
    if(holdSave){const barrier=holdSave;holdSave=null;await barrier;}
    if(failSave){failSave=false;return route.fulfill({status:400,json:{error:'Save failed'}});}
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
  // innerText reflects the rendered capitalization. textContent retains the
  // original strings used by the editor, including mixed-case captions.
  const visibleText=selector=>page.locator(selector).innerText();
  await tab('buttons');
  assert.deepEqual(await page.locator('[data-tab] span').allInnerTexts(),['MENUS','BUTTONS','SCREEN','FUNCTIONS']);
  assert.equal(await visibleText('[data-layout="original"] small'),'USE THE OFFICIAL PLAYER CONTROLS.');
  const background=el=>el.evaluate(node=>getComputedStyle(node).backgroundColor);
  const original=page.locator('[data-layout="original"]');
  const inactiveEnv=page.locator('[data-environment][aria-pressed=false]').first();
  const idleColor=await background(original);
  assert.equal(idleColor,'rgba(255, 255, 255, 0.04)');
  await original.hover();
  const hoverColor=await background(original);
  assert.notEqual(hoverColor,idleColor);
  await inactiveEnv.hover();
  assert.equal(await background(inactiveEnv),hoverColor);
  await page.mouse.move(0,0);
  assert.equal(await background(inactiveEnv),idleColor);
  await page.click('#project-menu');
  assert.equal(await visibleText('#dialog h2'),'YOUR WORKSPACE, SAVED');
  assert.equal(await visibleText('#import-project'),'OPEN PROJECT');
  for(const width of [650,1300]){
   await page.setViewportSize({width,height:760});
   const [close,folder,field]=await page.evaluate(()=>['stop-companion','open-builds','save-project-name']
    .map(id=>document.getElementById(id).getBoundingClientRect().toJSON()));
   assert.equal(close.left,field.left);
   assert.equal(folder.right,field.right);
   assert.equal(close.top,folder.top);
   assert.ok(folder.left-close.right>=32,'Keep project actions separated at '+width+'px');
  }
  await page.locator('#dialog').screenshot({path:path.join(out,'project.png')});
  await page.locator('#dialog .close').click();
  for(const [width,height] of [[1462,980],[960,660]]){
   await page.setViewportSize({width,height});
   for(const key of ['power','select','knob','rocker']){
    await page.click('[data-hotspot="'+key+'"]');
    const panel=await page.locator('.has-assignments').evaluate(container=>{
     const headings=[...container.querySelectorAll('.section-label')];
     const tabs=container.querySelector('.environment-tabs');
     const actions=container.querySelector('.key-actions legend');
     return {
      first:container.firstElementChild.innerText,
      names:headings.map(el=>el.innerText),
      styles:headings.map(el=>{
       const {fontFamily,fontSize,fontWeight,color}=getComputedStyle(el);
       return [el.getBoundingClientRect().left,fontFamily,fontSize,fontWeight,color];
      }),
      gap:actions.getBoundingClientRect().top-tabs.getBoundingClientRect().bottom,
      buttons:[...tabs.children].map(el=>getComputedStyle(el).backgroundColor),
      overflow:container.scrollWidth-container.clientWidth
     };
    });
    assert.equal(panel.first,'CONTROL LAYOUT');
    assert.deepEqual(panel.names,['CONTROL LAYOUT','ENVIRONMENT','KEY ACTIONS']);
    for(const style of panel.styles)assert.deepEqual(style,panel.styles[0]);
    assert.ok(panel.gap>=24 && panel.overflow===0,JSON.stringify(panel));
    assert.equal(panel.buttons.filter(color=>color===idleColor).length,3);
    assert.equal(panel.buttons.filter(color=>color==='rgb(221, 221, 221)').length,1);
   }
   await page.mouse.move(0,0);
   await page.screenshot({path:path.join(out,'key-actions-'+width+'.png'),animations:'disabled'});
  }
  await page.setViewportSize({width:1300,height:760});
  const widths=[];
  for(const key of ['select','knob','rocker']){
   await page.click('[data-hotspot="'+key+'"]');
   for(const env of ['menu','playback','scroll','confirm']){
    await page.click('[data-environment="'+env+'"]');
    widths.push(...await page.locator('[data-binding]').evaluateAll(nodes=>nodes.map(n=>[n.offsetWidth,n.offsetHeight])));
    if(key==='rocker'&&env!=='playback'){
     const up=page.locator('[data-binding="up_press"]');
     const down=page.locator('[data-binding="down_press"]');
     if(env==='scroll'){
      await up.selectOption('NEXT OPTION');
      await down.selectOption('PREVIOUS OPTION');
      await page.click('[data-environment="menu"]');
      await page.click('[data-environment="scroll"]');
      assert.equal(await up.inputValue(),'NEXT OPTION');
      assert.equal(await down.inputValue(),'PREVIOUS OPTION');
      assert.equal(await up.locator('option[value$=" ITEM"]').count(),0);
      await up.selectOption('SELECT');
      await down.selectOption('BACK');
      await page.evaluate(()=>window.snowydayFlushProject());
      assert.equal(saved.configuration.bindings.rocker.scroll.up_press,'SELECT');
      assert.equal(saved.configuration.bindings.rocker.scroll.down_press,'BACK');
      assert.equal(await up.locator('option:checked').textContent(),'SELECT');
      assert.equal(await down.locator('option:checked').textContent(),'BACK');
      await page.screenshot({path:path.join(out,'scroll-items.png')});
      continue;
     }
     assert.equal(await up.locator('option:checked').textContent(),'DEFAULT · NEXT');
     assert.equal(await down.locator('option:checked').textContent(),'DEFAULT · PREVIOUS');
     const pair=env==='confirm'?'OPTION':'ITEM';
     assert.deepEqual((await up.locator('option').allTextContents()).filter(v=>/ (ITEM|OPTION)$/.test(v)),
                      ['PREVIOUS '+pair,'NEXT '+pair]);
    }
   }
  }
  assert.ok(widths.every(([w,h])=>w===widths[0][0]&&h===42),JSON.stringify(widths));
  await page.screenshot({path:path.join(out,'rocker.png')});
  await page.click('[data-hotspot="select"]');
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
  assert.equal(await page.locator('[data-menu-pick="5"]').count(),0);
  const home=page.locator('#inspector #menu-home');
  const pick=i=>page.locator('[data-menu-pick="'+i+'"]');
  const marker=page.locator('.menu-carousel .home-marker');
  const checked=()=>page.locator('[data-menu-pick][aria-current=true]').evaluateAll(nodes=>nodes.map(n=>Number(n.dataset.menuPick)));
  assert.equal(await page.locator('.menu-carousel [role=checkbox]').count(),0);
  assert.equal(await home.getAttribute('aria-checked'),'false');
  assert.deepEqual(await checked(),[2]);
  assert.equal(await page.locator('#home-name').textContent(),'MUSIC PLAYBACK');
  await page.evaluate(()=>window.snowydayFlushProject());
  let release;
  holdSave=new Promise(resolve=>{release=resolve;});
  const pending=page.waitForRequest(r=>r.url().endsWith('/api/project'));
  await home.click();
  await home.click();
  await pending;
  assert.deepEqual(await checked(),[0]);
  assert.equal(await home.getAttribute('aria-checked'),'true');
  await pick(4).click();
  assert.deepEqual(await checked(),[0]);
  assert.equal(await home.getAttribute('aria-checked'),'false');
  await home.click();
  assert.deepEqual(await checked(),[4]);
  assert.ok(await marker.evaluate(m=>m.getAnimations().some(a=>a.effect.getTiming().duration===360)));
  await pick(1).dblclick();
  assert.equal(await home.getAttribute('aria-checked'),'true');
  assert.ok(await marker.evaluate(m=>m.getAnimations().some(a=>a.effect.getTiming().duration===360)));
  await page.keyboard.press('Control+s');
  assert.notEqual(await page.locator('#toast').textContent(),'PROJECT SAVED');
  release();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent==='PROJECT SAVED');
  assert.equal(saved.configuration.home,1);
  await tab('buttons');
  await tab('screen');
  await tab('menus');
  assert.equal(await page.locator('#home-name').textContent(),'MEDIA LIBRARY');
  await marker.evaluate(m=>Promise.all(m.getAnimations().map(a=>a.finished)));
  assert.deepEqual(await checked(),[1]);
  assert.equal(await marker.evaluate(m=>m.parentNode.dataset.menuDrag),'1');
  assert.equal(await marker.evaluate(m=>getComputedStyle(m).pointerEvents),'none');
  await page.screenshot({path:path.join(out,'home.png')});
  await pick(1).dblclick();
  await home.press('Space');
  assert.deepEqual(await checked(),[1]);
  await pick(0).click();
  const cardBorder=()=>pick(0).evaluate(b=>getComputedStyle(b.parentElement).borderTopColor);
  assert.notEqual(await cardBorder(),'rgba(0, 0, 0, 0)');
  await page.locator('#menu-workspace').click({position:{x:12,y:10}});
  assert.equal(await cardBorder(),'rgba(0, 0, 0, 0)');
  assert.deepEqual(await checked(),[1]);
  assert.equal(await home.getAttribute('aria-checked'),'false');
  assert.equal(await marker.count(),1);
  await home.press('Space');
  assert.deepEqual(await checked(),[0]);
  await page.locator('#project-name').fill('WINTER HOME');
  await page.keyboard.press('Control+s');
  await page.waitForFunction(()=>document.querySelector('#toast').textContent==='PROJECT SAVED'&&document.querySelector('#toast').matches(':popover-open'));
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.name,'WINTER HOME');
  failSave=true;
  await page.keyboard.press('Control+s');
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('SAVE FAILED'));
  await page.keyboard.press('Control+s');
  await page.waitForFunction(()=>document.querySelector('#toast').textContent==='PROJECT SAVED');
  await tab('functions');
  assert.equal(await page.locator('[data-feature-switch="memory"]').getAttribute('aria-checked'),'false');
  assert.match(await page.locator('#inspector').innerText(),/FILE BROWSER/);
  await page.click('[data-feature-switch="memory"]');
  await tab('menus');
  assert.deepEqual(await checked(),[0]);
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.features.memory,true);
  assert.equal(saved.configuration.home,0);
  await page.click('#add-menu');
  const sizes=await page.locator('[data-restore-menu]').evaluateAll(nodes=>nodes.map(n=>[n.offsetWidth,n.offsetHeight]));
  assert.equal(sizes.length,6);
  assert.ok(sizes.every(([w,h])=>w===sizes[0][0]&&h===44));
  await page.screenshot({path:path.join(out,'add-menu.png')});
  await page.click('[data-restore-menu="5"]');
  await home.click();
  assert.deepEqual(await checked(),[5]);
  await page.click('#edit-menu-icon');
  assert.equal(await page.locator('#pixel-canvas').getAttribute('width'),'20');
  assert.equal(await page.locator('#pixel-canvas').getAttribute('height'),'16');
  await page.click('#pixel-invert');
  await page.keyboard.press('Control+s');
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.ok(await page.locator('#pixel-canvas').isVisible());
  assert.equal(saved.shuffleIcon,[...shuffleIcon].map(x=>x==='1'?'0':'1').join(''));
  await page.click('#pixel-save');
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.shuffleIcon,[...shuffleIcon].map(x=>x==='1'?'0':'1').join(''));
  await page.click('[data-menu-remove="5"]');
  assert.deepEqual(await checked(),[2]);
  await page.click('#add-menu');
  await page.click('[data-restore-menu="5"]');
  await page.click('#edit-menu-icon');
  await page.click('#pixel-original');
  await page.click('#pixel-save');
  await pick(0).dblclick();
  await page.locator('[data-menu-drag="0"]').dragTo(page.locator('[data-menu-drag="3"]'));
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.configuration.home,0);
  assert.equal(saved.configuration.order[3],0);
  assert.equal(saved.features.memory,false);
  await page.reload();
  await tab('menus');
  assert.deepEqual(await checked(),[0]);
  assert.equal(await marker.evaluate(m=>m.parentNode.dataset.menuDrag),'0');
  await page.click('[data-menu-pick="5"]');
  await page.screenshot({path:path.join(out,'shuffle.png')});
  await page.click('[data-menu-pick="1"]');
  await page.locator('[data-menu-feature="9"]').uncheck();
  await page.click('[data-menu-pick="2"]');
  assert.ok(await page.locator('[data-menu-feature="9"]').isChecked());
  await page.locator('[data-menu-feature="8"]').uncheck();
  await tab('functions');
  assert.equal(await visibleText('.function-heading h2'),'YOUR FUNCTIONS');
  assert.equal(await visibleText('#inspector h2'),'TAB MEMORY');
  assert.equal(await page.locator('#function-art').count(),0);
  assert.ok(await page.locator('#add-function').isHidden());
  const cards=await page.locator('[data-function-detail]').evaluateAll(buttons=>buttons.map(button=>{
   const label=button.querySelector('strong'),detail=button.querySelector('small');
   return {
    name:label.innerText,description:detail.innerText,
    fonts:[label,detail].map(node=>{
     const {fontFamily,fontSize,fontWeight,lineHeight}=getComputedStyle(node);
     return {fontFamily,fontSize,fontWeight,lineHeight};
    })
   };
  }));
  assert.deepEqual(cards.map(card=>card.name),[
   'TAB MEMORY','SKIP INTRO','KNOB DIRECTION','SHORTER SCREEN LABEL',
   'GAPLESS PLAYBACK','TRIM SILENCE','UAC CHARGING MODE','POWER SAVING',
   'AUTO REFRESH','SCREENSAVER','SCREEN SOFTLOCK','WIDE MENUS'
  ]);
  for(const {name,description,fonts} of cards){
   assert.deepEqual(fonts,cards[0].fonts,name+' should match the other function cards');
   assert.match(description,/[A-Z]/,name+' should have a description');
   assert.equal(description,description.toUpperCase(),name+' should have an uppercase description');
  }
  assert.equal(await page.locator('[data-function-detail="knob"] small').textContent(),'Reverse knob direction');
  const pane=page.locator('.function-scroll');
  const firstSwitch=page.locator('#inspector [data-toggle]').first();
  for(const width of [1462,960]){
   await page.setViewportSize({width,height:760});
   await page.click('[data-function-detail="memory"]');
   const anchor=await firstSwitch.boundingBox();
   assert.ok(anchor);
   for(const card of await page.locator('[data-function-detail]').all()){
    await card.click();
    if(await firstSwitch.count())assert.deepEqual(await firstSwitch.boundingBox(),anchor,await card.innerText());
   }
   await page.click('[data-function-detail="labels"]');
   assert.equal(await page.locator('#inspector .description').count(),0);
   await page.click('[data-function-detail="memory"]');
  }
  for(const [width,height,columns] of [[1920,1080,4],[1366,768,4],[1300,760,4],[1101,660,4],[800,660,1],[960,660,2]]){
   await page.setViewportSize({width,height});
   const layout=await pane.evaluate(el=>{
    const list=el.firstElementChild;
    return {
     columns:getComputedStyle(list).gridTemplateColumns.split(' ').length,
     rows:new Set([...list.children].map(c=>c.offsetTop)).size,
     clipped:[...list.children].some(c=>c.scrollHeight>c.clientHeight||c.scrollWidth>c.clientWidth),
     scroll:el.scrollHeight-el.clientHeight,
     width:list.offsetWidth,overflow:el.scrollWidth-el.clientWidth,
     cards:[...list.children].map(c=>[c.offsetWidth,c.offsetHeight])
    };
   });
   assert.equal(layout.columns,columns);
   assert.ok(layout.width<=1160 && layout.overflow===0 && !layout.clipped);
   if(columns===4){
    assert.equal(layout.rows,3);
    assert.equal(layout.scroll,0);
   }
   assert.ok(layout.cards.every(([w,h])=>Math.abs(w-layout.cards[0][0])<=1 &&
    Math.abs(h-layout.cards[0][1])<=1 && h>=Math.round(Math.max(74,height*.105))));
  }
  const fixedPositions=()=>page.evaluate(()=>['.function-heading','.function-scroll','#functions','#inspector']
   .map(s=>document.querySelector(s).getBoundingClientRect().top));
  const positions=await fixedPositions();
  await pane.hover();
  await page.mouse.wheel(0,1200);
  await page.waitForFunction(()=>{
   const el=document.querySelector('.function-scroll');
   return el.scrollTop>0 && el.scrollHeight-el.clientHeight-el.scrollTop<=1;
  });
  const scrollTop=await pane.evaluate(el=>el.scrollTop);
  assert.deepEqual(await fixedPositions(),positions);
  const refresh=page.locator('[data-feature-switch="autoRefresh"]');
  assert.equal(await refresh.getAttribute('aria-checked'),'false');
  await refresh.click();
  await page.click('[data-function-detail="refresh"]');
  assert.equal(await pane.evaluate(el=>el.scrollTop),scrollTop);
  const detail=page.locator('[data-toggle="autoRefresh"]');
  assert.equal(await detail.getAttribute('aria-checked'),'true');
  assert.equal(await visibleText('#inspector h2'),'AUTO REFRESH');
  assert.match(await page.locator('#inspector').innerText(),/USB STORAGE DISCONNECTS/);
  assert.deepEqual(await page.locator('#refresh-source option').allInnerTexts(),['TF CARD','INTERNAL FLASH']);
  assert.equal(await page.inputValue('#refresh-source'),'tf');
  await page.selectOption('#refresh-source','flash');
  await detail.click();
  assert.equal(await refresh.getAttribute('aria-checked'),'false');
  assert.ok(await page.isDisabled('#refresh-source'));
  await detail.click();
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.autoRefresh,true);
  assert.equal(saved.refreshSource,'flash');
  await page.setViewportSize({width:1300,height:760});
  await page.screenshot({path:path.join(out,'auto-refresh.png')});
  await page.click('[data-function-detail="energy"]');
  assert.doesNotMatch(await visibleText('#inspector'),/PLAYBACK & CONTROLS/);
  assert.equal(await visibleText('.setting-row:has([data-toggle="wheelPolling"]) small'),'SAMPLE WHEEL EVERY 1 MS INSTEAD OF 0.4 MS.');
  assert.equal(await visibleText('.setting-row:has([data-toggle="decoderClocks"]) small'),'REDUCE CLOCK REQUESTS FOR SUPPORTED AUDIO FORMATS.');
  for(const option of ['decoderClocks','idleSleep','wheelPolling']){
    const btn=page.locator('[data-toggle="'+option+'"]');
    assert.equal(await btn.getAttribute('aria-checked'),'false');
    const before=await btn.boundingBox();
    await btn.click();
    assert.deepEqual(await btn.boundingBox(),before);
  }
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.shuffleIcon,shuffleIcon);
  assert.deepEqual(saved.powerSaving,{decoderClocks:true,idleSleep:true,wheelPolling:true});
  await page.screenshot({path:path.join(out,'energy.png')});
  const gapSwitch=page.locator('[data-feature-switch="gaplessPlayback"]');
  const trimSwitch=page.locator('[data-feature-switch="trimSilence"]');
  const trimDetail=page.locator('[data-toggle="trimSilence"]');
  assert.equal(await trimSwitch.getAttribute('aria-checked'),'false');
  await trimSwitch.click();
  await page.click('[data-function-detail="trim"]');
  assert.equal(await trimDetail.getAttribute('aria-checked'),'true');
  assert.equal(await gapSwitch.getAttribute('aria-checked'),'false');
  await trimDetail.click();
  assert.equal(await trimSwitch.getAttribute('aria-checked'),'false');
  await trimDetail.click();
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.trimSilence,true);
  assert.equal(saved.gaplessPlayback,false);
  await page.screenshot({path:path.join(out,'trim-silence.png')});
  const saverSwitch=page.locator('[data-feature-switch="screensaver"]');
  const saverSettings=page.locator('[data-linked-function="screensaver"]');
  await page.click('[data-function-detail="screensaver"]');
  assert.equal(await saverSwitch.getAttribute('aria-checked'),'false');
  assert.ok(await page.isDisabled('#screensaver-brightness'));
  await saverSwitch.click();
  assert.equal(await page.inputValue('#screensaver-brightness'),'3');
  await page.selectOption('#screensaver-brightness','4');
  await page.evaluate(()=>window.snowydayFlushProject());
  await page.screenshot({path:path.join(out,'saver-functions.png')});
  await tab('menus');
  await page.click('[data-menu-pick="4"]');
  assert.ok(await saverSettings.isChecked());
  await saverSettings.uncheck();
  await tab('functions');
  assert.equal(await saverSwitch.getAttribute('aria-checked'),'false');
  await tab('screen');
  await page.selectOption('#asset-select','screensaver');
  await page.click('[data-toggle="screensaver"]');
  assert.equal(await page.inputValue('#screensaver-brightness'),'4');
  await page.evaluate(()=>window.snowydayFlushProject());
  const beforeSaver=saved;
  assert.equal(saved.screensaver,true);
  assert.equal(saved.screensaverBrightness,4);
  const softlock=page.locator('[data-feature-switch="screenSoftlock"]');
  const softlockDetail=page.locator('[data-toggle="screenSoftlock"]');
  const mode=name=>page.locator('[data-softlock-mode="'+name+'"]');
  const action=name=>page.locator('[data-softlock-action="'+name+'"]');
  const openSoftlock=async()=>{await tab('functions');await page.click('[data-function-detail="softlock"]');};
  const projectHash=()=>python('print(firmware.project_hash(firmware.validate_project(json.load(sys.stdin))))',saved).trim();
  const standardHash=projectHash();
  await openSoftlock();
  assert.equal(await softlock.getAttribute('aria-checked'),'false');
  assert.ok(await mode('wake').isDisabled());
  await softlockDetail.click();
  assert.equal(await softlock.getAttribute('aria-checked'),'true');
  assert.equal(await mode('selected').getAttribute('aria-pressed'),'true');
  assert.ok(await action('volume').isChecked() && await action('playPause').isChecked());
  assert.equal(await action('tracks').isChecked(),false);
  await action('volume').uncheck();
  assert.ok(await page.isHidden('#volume-feedback'));
  await action('tracks').check();
  await mode('wake').click();
  assert.equal(await page.locator('[data-softlock-action]').count(),0);
  await softlock.click();
  assert.equal(await softlockDetail.getAttribute('aria-checked'),'false');
  await softlock.click();
  assert.equal(await mode('wake').getAttribute('aria-pressed'),'true');
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.deepEqual(saved.screenSoftlock,{mode:'wake',volume:false,playPause:true,tracks:true});
  await page.reload();
  await openSoftlock();
  assert.equal(await mode('wake').getAttribute('aria-pressed'),'true');
  await mode('selected').click();
  assert.equal(await action('volume').isChecked(),false);
  assert.ok(await action('tracks').isChecked());
  await action('volume').check();
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.deepEqual(saved.screenSoftlock,{mode:'selected',volume:true,playPause:true,tracks:true});
  assert.deepEqual({...saved,screenSoftlock:beforeSaver.screenSoftlock},beforeSaver);
  const selectedHash=projectHash();
  assert.notEqual(selectedHash,standardHash);
  await mode('wake').click();
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.notEqual(projectHash(),selectedHash);
  await mode('selected').click();
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(projectHash(),selectedHash);
  await page.screenshot({path:path.join(out,'screen-softlock.png')});
  await tab('screen');
  await page.selectOption('#asset-select','screensaver');
  await assertCaption('Default');
  async function assertCaption(label) {
   await page.waitForFunction(expected=>document.querySelector('.resource-caption span:last-child')?.textContent===expected,label);
   assert.equal(await visibleText('.resource-caption span:last-child'),label.toUpperCase());
  }
  await page.screenshot({path:path.join(out,'saver-screen.png')});
  await page.click('#edit-asset');
  assert.equal(await page.locator('#restore-animation').count(),0);
  assert.equal(await page.textContent('.playback-settings span'),'84 FRAMES');
  assert.equal(await page.inputValue('#preview-fps'),'20');
  await page.locator('[data-asset="-65536"]').dblclick();
  await page.waitForSelector('#pixel-canvas');
  assert.equal(await page.locator('#pixel-original').count(),0);
  await page.click('#pixel-invert');
  await page.click('#pixel-save');
  await page.evaluate(()=>window.snowydayFlushProject());
  const inverted=[...screensaverDefault[0]].map(bit=>bit==='1'?'0':'1').join('');
  assert.equal(saved.screensaverFrames[0],inverted);
  assert.deepEqual(saved.screensaverFrames.slice(1),screensaverDefault.slice(1));
  await page.locator('#dialog .close').click();
  await assertCaption('Custom');
  await page.click('#edit-asset');
  await page.click('[data-asset="-65536"]');
  await page.keyboard.press('Control+c');
  await page.click('#select-all-frames');
  await page.click('#clear-frames');
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.deepEqual(saved.screensaverFrames,[]);
  await page.keyboard.press('Control+v');
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.deepEqual(saved.screensaverFrames,[inverted]);
  await page.keyboard.press('Control+z');
  await page.click('#fps-up');
  await page.click('#default-animation');
  assert.equal(await page.locator('#restore-animation').count(),0);
  assert.equal(await page.textContent('.playback-settings span'),'84 FRAMES');
  assert.equal(await page.inputValue('#preview-fps'),'20');
  await page.keyboard.press('Control+z');
  assert.equal(await page.textContent('.playback-settings span'),'0 FRAMES');
  await page.keyboard.press('Control+y');
  assert.equal(await page.textContent('.playback-settings span'),'84 FRAMES');
  await page.click('#fps-down');
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.deepEqual(saved.screensaverFrames,screensaverDefault);
  assert.equal(saved.animationFps.screensaver,19);
  assert.deepEqual(saved.intro,beforeSaver.intro);
  assert.deepEqual(saved.shutdownFrames,beforeSaver.shutdownFrames);
  await page.locator('#dialog .close').click();
  await assertCaption('Default');
  await page.reload();
  await tab('menus');
  await page.click('[data-menu-pick="4"]');
  assert.ok(await saverSettings.isChecked());
  await page.screenshot({path:path.join(out,'saver-settings.png')});
  const item=page.locator('[data-menu-feature="2"]');
  assert.ok(await item.isEnabled());
  assert.ok(!(await item.isChecked()));
  await item.check();
  await tab('functions');
  assert.equal(await page.locator('[data-feature-switch="uacInSettings"]').getAttribute('aria-checked'),'true');
  await tab('menus');
  await item.uncheck();
  await page.click('[data-menu-pick="3"]');
  const gapItem=page.locator('[data-menu-feature="6"]');
  assert.ok(await gapItem.isEnabled());
  assert.ok(!(await gapItem.isChecked()));
  await gapItem.check();
  await tab('functions');
  assert.equal(await gapSwitch.getAttribute('aria-checked'),'true');
  await page.click('[data-function-detail="gapless"]');
  const gapDetail=page.locator('[data-toggle="gaplessPlayback"]');
  assert.equal(await gapDetail.getAttribute('aria-checked'),'true');
  await gapDetail.click();
  assert.equal(await gapSwitch.getAttribute('aria-checked'),'false');
  await tab('menus');
  assert.ok(!(await gapItem.isChecked()));
  await tab('functions');
  await gapSwitch.click();
  await tab('menus');
  assert.ok(await gapItem.isChecked());
  await gapItem.uncheck();
  await tab('functions');
  assert.equal(await gapSwitch.getAttribute('aria-checked'),'false');
  await gapSwitch.click();
  await tab('menus');
  await page.click('[data-menu-pick="3"]');
  assert.ok(await gapItem.isChecked());
  await page.locator('[data-menu-feature="6"]').scrollIntoViewIfNeeded();
  await page.screenshot({path:path.join(out,'menus.png')});
  await page.click('[data-menu-remove="3"]');
  await tab('functions');
  assert.equal(await gapSwitch.getAttribute('aria-checked'),'false');
  assert.equal(await trimSwitch.getAttribute('aria-checked'),'true');
  await gapSwitch.click();
  await tab('menus');
  await page.click('[data-menu-pick="3"]');
  assert.ok(await gapItem.isChecked());
  await tab('functions');
  assert.ok(await page.locator('[data-feature-switch="memory"]').isVisible());
  await page.click('[data-function-detail="uac"]');
  assert.equal(await visibleText('[data-function-detail="uac"] small'),'MOVES SELECTION TO SETTINGS');
  const toggle = page.locator('[data-feature-switch="uacInSettings"]');
  await toggle.waitFor();
  assert.equal(await toggle.getAttribute('aria-checked'),'false');
  await toggle.click();
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.uacInSettings,true);
  assert.equal(saved.gaplessPlayback,true);
  assert.equal(saved.configuration.menus[3].features[6],true);
  assert.equal(saved.configuration.bindings.select.playback.double,'REPEAT MODE');
  assert.equal(saved.configuration.bindings.select.playback.hold,favorite);
  assert.equal(saved.configuration.menus[4].features[2],true);
  await page.reload();
  await tab('menus');
  await page.click('[data-menu-pick="4"]');
  assert.ok(await item.isEnabled());
  assert.ok(await item.isChecked());
  await page.click('[data-menu-pick="3"]');
  assert.ok(await gapItem.isChecked());
  await page.click('[data-menu-pick="4"]');
  await item.click();
  assert.ok(await item.isEnabled());
  assert.ok(!(await item.isChecked()));
  await tab('functions');
  assert.equal(await toggle.getAttribute('aria-checked'),'false');
  assert.equal(await trimSwitch.getAttribute('aria-checked'),'true');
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
   assert.equal(job.manifest.gaplessPlayback,true);
   assert.equal(job.manifest.trimSilence,true);
   assert.equal(job.manifest.screensaver,true);
   assert.equal(job.manifest.screensaverBrightness,4);
   assert.equal(job.manifest.screensaverFrameCount,84);
   assert.deepEqual(job.manifest.screenSoftlock,saved.screenSoftlock);
   assert.equal(job.manifest.projectHash,projectHash());
   assert.equal(job.manifest.screensaverFps,19);
   assert.equal(job.manifest.autoRefresh,true);
   assert.equal(job.manifest.refreshSource,'flash');
   assert.equal(job.manifest.shuffle,true);
   assert.equal(job.manifest.configuration.home,0);
   assert.equal(job.manifest.powerSaving.wheelPolling,true);
   assert.equal(job.manifest.configuration.menus[1].features[9],false);
   assert.equal(job.manifest.configuration.menus[2].features[8],false);
   assert.ok(fs.existsSync(path.join(out,job.id,'NANOV300.IMG')));
   await page.locator('#dialog .close').click();
   if(location==='System Settings'){
    assert.ok(await page.isEnabled('#upload'));
    await page.click('[data-function-detail="softlock"]');
    await mode('wake').click();
    assert.ok(await page.isDisabled('#upload'));
    await toggle.click();
    await page.evaluate(()=>window.snowydayFlushProject());
    assert.equal(saved.screenSoftlock.mode,'wake');
   }
  }
  assert.equal(await toggle.getAttribute('aria-checked'),'false');
  await trimSwitch.click();
  assert.equal(await gapSwitch.getAttribute('aria-checked'),'true');
  await gapSwitch.click();
  await page.evaluate(()=>window.snowydayFlushProject());
  assert.equal(saved.trimSilence,false);
  assert.equal(saved.configuration.menus[3].features[6],false);
  // DEFAULT restores the two studio sequences independently of FiiO's originals.
  saved.intro={replace:true,skip:true,key:'VOLUME',knob:true,frames:['0'.repeat(4096)]};
  saved.shutdownFrames=['1'.repeat(4096)];
  saved.animationFps={boot:24,shutdown:12};
  await page.reload();
  await tab('screen');
  const flush=()=>page.evaluate(()=>window.snowydayFlushProject());
  for(const [key,id,hash] of [
   ['boot','204','fec94ed729bfbda5e59824d67f702080a9c9932c9479290ddceaad249348c404'],
   ['shutdown','1','18d0f011f1c253659e0695a6b3bb996157f92c7600ab1e458baa1863bb413db9']
  ]){
   const boot=key==='boot', other=boot?'shutdown':'boot';
   const before=saved;
   const checkDefault=async()=>{
    await flush();
    const frames=boot?saved.intro.frames:saved.shutdownFrames;
    assert.equal(frames.length,30);
    assert.equal(createHash('sha256').update(frames.join('')).digest('hex'),hash);
    assert.equal(await page.inputValue('#preview-fps'),'20');
    assert.equal(saved.animationFps[key],20);
    assert.equal(saved.animationFps[other],before.animationFps[other]);
    assert.deepEqual(saved.intro,{...before.intro,frames:boot?frames:before.intro.frames});
    if(boot)assert.deepEqual(saved.shutdownFrames,before.shutdownFrames);
   };
   await page.selectOption('#asset-select',id);
   await page.click('#edit-asset');
   await page.getByRole('button',{name:'DEFAULT',exact:true}).click();
   await checkDefault();
   await page.keyboard.press('Control+z');
   await flush();
   assert.deepEqual(saved.intro,before.intro);
   assert.deepEqual(saved.shutdownFrames,before.shutdownFrames);
   assert.deepEqual(saved.animationFps,before.animationFps);
   await page.keyboard.press('Control+y');
   await checkDefault();
   await page.click('#restore-animation');
   await flush();
   assert.equal(saved.animationFps?.[key],undefined);
   assert.equal(await page.inputValue('#preview-fps'),'40');
   assert.equal(await page.textContent('.playback-settings span'),boot?'36 FRAMES':'1 FRAME');
   if(boot)assert.deepEqual(saved.intro,{...before.intro,frames:[],replace:false});
   else assert.equal(saved.shutdownFrames,undefined);
   if(boot){
    // Leave the custom boot in place while exercising shutdown.
    await page.keyboard.press('Control+z');
    await checkDefault();
   }else{
    assert.deepEqual(saved.intro,before.intro);
    assert.equal(saved.animationFps.boot,20);
   }
   await page.locator('#dialog .close').click();
  }
  delete saved.animationFps;
  saved.intro={replace:true,skip:true,key:'SELECT',knob:false,
   frames:Array.from({length:512},(_,i)=>i.toString(2).padStart(4096,'0'))};
  await page.reload();
  await page.click('#generate',{timeout:60000});
  await page.waitForSelector('.downloads a[href$="SNOWBOOT.BIN?paired=1"]',{timeout:60000});
  assert.match(await page.locator('#dialog').innerText(),/EITHER DOWNLOAD SAVES BOTH FILES/);
  for(const [event,expected] of [
   [{type:'download-complete',name:'SNOWYDAY-x1ydpq\\NANOV300.IMG'},'SAVED TO DOWNLOADS · NANOV300.IMG'],
   [{type:'download-complete',paired:true},'SAVED TO DOWNLOADS · NANOV300.IMG + SNOWBOOT.BIN'],
   [{type:'download-failed',reason:'locked'},'FILE IN USE · CLOSE IT AND TRY AGAIN'],
   [{type:'download-failed',reason:'failed'},'DOWNLOAD FAILED · TRY AGAIN']
  ]){
   await page.evaluate(message=>window.studioNotify(message),event);
   assert.equal(await page.locator('#toast').textContent(),expected);
  }
  assert.equal(job.manifest.gaplessPlayback,false);
  assert.equal(job.manifest.trimSilence,false);
  assert.equal(job.manifest.externalBoot.frames,512);
  assert.equal(fs.statSync(path.join(out,job.id,'SNOWBOOT.BIN')).size,513*512);
  assert.equal(await page.locator('.downloads a[href$="NANOV300.IMG?paired=1"]').count(),1);
  assert.match(await page.locator('#dialog').innerText(),/USB UPLOAD COPIES BOTH/);
  await page.screenshot({path:path.join(out,'long-boot.png')});
  assert.deepEqual(errors,[]);
  console.log('PASS  Unified Functions, adaptive menus, playback-only Favorite, save/load, animation defaults and automatic paired downloads');
 } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
