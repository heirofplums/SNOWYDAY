// Isolated renderer test. Simulate an existing project and a completed build.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const web = path.resolve(__dirname, '../src/web');
const legacy = {
  schema: 1, name: 'MY ECHO NANO', accent: '#dedede',
  features: {controls:false, memory:false, hideFavorites:false, volumeDirection:false, shortLabel:true},
  assets: {'240':'01'.repeat(160)}
};

(async () => {
  const browser = await chromium.launch({
    headless:true,
    executablePath:process.env.SNOWYDAY_CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe'
  });
  try {
    const page = await browser.newPage({viewport:{width:1462,height:900}});
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    let saved = legacy;
    const builds = [];
    await page.addInitScript(() => { window.snowydayDesktop={onMessage(){},command(){}}; });
    await page.route('**/*', route => {
      const req = route.request();
      const { hostname, pathname } = new URL(req.url());
      if (hostname !== 'snowyday.test') return route.abort();
      if (pathname === '/api/state')
        return route.fulfill({json:{project:saved,desktop:true,assets:[],token:'test'}});
      if (pathname === '/api/project') {
        saved = req.postDataJSON();
        return route.fulfill({json:{saved:true}});
      }
      if (pathname === '/api/validate') return route.fulfill({json:req.postDataJSON()});
      if (pathname === '/api/build') {
        builds.push(req.postDataJSON());
        return route.fulfill({json:{id:'preview'}});
      }
      if (pathname === '/api/jobs/preview') return route.fulfill({json:{
        id:'preview',status:'ready',progress:100,message:'Ready',
        manifest:{size:1,assets:[],updaterDate:'20260101',sha256:'test'}
      }});
      const file = path.join(web, pathname === '/' ? 'index.html' : path.basename(pathname));
      return fs.existsSync(file) ? route.fulfill({path:file}) : route.abort();
    });
    const card = page.locator('[data-function-detail="wideMenus"]');
    const toggle = page.locator('[data-feature-switch="wideMenus"]');
    const inspector = page.locator('[data-toggle="wideMenus"]');
    const open = async () => {
      await page.goto('http://snowyday.test/');
      await page.click('[data-tab="functions"]');
      await card.click();
      assert.equal(await page.innerText('#inspector h2'),'WIDE MENUS');
    };
    const check = async enabled => {
      assert.equal(await toggle.getAttribute('aria-checked'), String(enabled));
      assert.equal(await inspector.getAttribute('aria-checked'), String(enabled));
      assert.ok(await toggle.isEnabled());
    };
    const flush = () => page.evaluate(() => window.snowydayFlushProject());
    await open();
    await check(false);
    await toggle.click();
    await check(true);
    await flush();
    assert.equal(saved.wideMenus, true);
    assert.deepEqual(saved.features,legacy.features);
    assert.deepEqual(saved.assets,legacy.assets);
    await open();
    await check(true);
    for (const width of [1462,1101,960]) {
      await page.setViewportSize({width,height:width===1462 ? 900 : 680});
      await card.scrollIntoViewIfNeeded();
      const layout = await page.locator('#function-list').evaluate(list => ({
        count:list.children.length, rows:new Set([...list.children].map(el=>el.offsetTop)).size,
        clipped:[...list.children].some(el=>el.scrollWidth>el.clientWidth||el.scrollHeight>el.clientHeight)
      }));
      assert.deepEqual(layout,{count:12,rows:width>1100?3:6,clipped:false});
      if (process.env.SNOWYDAY_SCREENSHOTS) {
        await page.screenshot({path:path.join(__dirname,'output',`wide-${width}.png`),animations:'disabled'});
      }
    }
    await page.click('#generate');
    await page.locator('#build-upload:enabled').waitFor();
    assert.equal(builds[0].wideMenus,true);
    await page.click('#dialog .close');
    assert.ok(await page.isEnabled('#upload'));
    await inspector.press('Space');
    await check(false);
    assert.ok(await page.isDisabled('#upload'));
    await flush();
    assert.equal(saved.wideMenus,false);
    await page.click('#generate');
    await page.locator('#build-upload:enabled').waitFor();
    assert.equal(builds[1].wideMenus,false);
    await page.click('#dialog .close');
    await toggle.click();
    await page.click('#project-menu');
    const [file] = await Promise.all([page.waitForEvent('download'),page.click('#export-project')]);
    const data = fs.readFileSync(await file.path());
    assert.equal(JSON.parse(data).wideMenus,true);
    const load = async buffer => {
      await page.locator('#project-file').setInputFiles({name:'test.snowyday',mimeType:'application/json',buffer});
      await page.locator('#dialog').waitFor({state:'hidden'});
    };
    await load(Buffer.from(JSON.stringify(legacy)));
    await check(false);
    await page.click('#project-menu');
    await load(data);
    await check(true);
    assert.deepEqual(errors,[]);
    console.log('PASS: Wide Menus layout, toggles, legacy projects, autosave, import/export and build invalidation.');
  } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
