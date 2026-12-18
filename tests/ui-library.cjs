// Offline artwork library regression. All project and build paths are temporary.
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const root = path.join(__dirname, '../src');
const output = path.join(__dirname, 'output');
fs.mkdirSync(output,{recursive:true});
const out = fs.mkdtempSync(path.join(output, 'library-check-'));
function python(code, data = {}) {
  return execFileSync('python', ['-B', '-c', 'import json,sys,server,firmware\n' + code], {
    input: JSON.stringify(data), cwd: root, encoding: 'utf8', maxBuffer: 4 * 1024 * 1024,
    env: {...process.env, PYTHONIOENCODING: 'utf-8', SNOWYDAY_DESKTOP: '1',
      SNOWYDAY_DATA_DIR: out, SNOWYDAY_BASE_DATA_DIR: out, SNOWYDAY_OUTPUT_DIR: out}
  });
}
const invert = pixels => pixels.replace(/[01]/g, value => value === '0' ? '1' : '0');
const range = (first, last) => Array.from({length: last-first+1}, (_,i) => first+i);
const fixed = {heart: range(167,203), loading: range(96,99)};

(async () => {
  const html = python('sys.stdout.buffer.write(server.studio_page())');
  const state = JSON.parse(python(`
im = firmware.stock_image()
rows = firmware.asset_table(im)
print(json.dumps(dict(project=server.saved_project(), assets=rows, token='test', desktop=True,
      shuffleIcon=firmware.SHUFFLE_ICON, screensaverDefault=server.screensaver.default_frames(),
      pixels=[firmware.pixels(im,row) for row in rows])))
`));
  const {pixels, assets, ...ui} = state;
  // The inventory endpoint omits file offsets and sizes. Only per-item
  // requests return a complete descriptor and the source pixels.
  ui.assets = assets.map(({offset, size, ...entry})=>entry);
  const browser = await chromium.launch({headless:true,
    executablePath: process.env.SNOWYDAY_CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe'});
  try {
    const page = await browser.newPage({viewport: {width: 1366, height: 768}});
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on('pageerror', error => errors.push(String(error)));
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.hostname !== 'snowyday.test') return route.abort();
      const p = url.pathname;
      if (p === '/') return route.fulfill({body:html,contentType:'text/html; charset=utf-8'});
      if (p === '/api/state') return route.fulfill({json:ui});
      if (p.startsWith('/api/assets/')) {
        const id = +p.split('/').pop();
        return route.fulfill({json:{...assets[id], pixels:pixels[id]}});
      }
      if (p === '/api/project') {
        ui.project = route.request().postDataJSON();
        return route.fulfill({json:{saved:true}});
      }
      const file = path.join(root, 'web', path.basename(p));
      return fs.existsSync(file) ? route.fulfill({path:file}) : route.abort();
    });
    const persist = async () => {
      await page.evaluate(() => window.snowydayFlushProject());
      ui.project = JSON.parse(python('server.save_project(json.load(sys.stdin))\nprint(json.dumps(server.saved_project()))', ui.project));
    };
    const open = async key => {
      await page.click('#browse-assets');
      // Click the picture itself. A working EDIT caption alone is insufficient.
      await page.click(`[data-edit-animation="${key}"] canvas`);
      await page.locator('#sequence-preview').waitFor();
      assert.match(await page.innerText('#dialog h2'), new RegExp(key, 'i'));
      await page.locator('#apply-artwork:enabled').waitFor();
    };
    const readCanvas = canvas => {
      const data = canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
      let bits = '';
      for (let i=0; i<data.length; i+=4) bits += data[i]>127 ? '0' : '1';
      return bits;
    };
    const close = () => page.click('#dialog .close');
    await page.goto('http://snowyday.test/');
    await page.click('[data-tab="screen"]');
    for (const key of ['boot', 'shutdown', 'screensaver']) {
      await open(key);
      await page.locator('.frame-card [data-asset]').first().dblclick();
      await page.click('#pixel-cancel');
      await page.locator('#sequence-preview').waitFor();
      await close();
    }
    for (const [key, ids] of Object.entries(fixed)) {
      await open(key);
      const tile = id => page.locator(`.frame-card [data-asset="${id}"]`);
      assert.equal(await page.locator('.frame-card').count(), ids.length);
      assert.equal(await page.locator('#default-animation,#add-frame,#append-import').count(), 0);
      await tile(ids[0]).click();
      assert.equal(await tile(ids[0]).getAttribute('aria-pressed'), 'true');
      await tile(ids[0]).dblclick();
      assert.equal(await page.locator('#pixel-canvas').evaluate(readCanvas), pixels[ids[0]]);
      await page.click('#pixel-invert');
      await page.click('#pixel-save');
      await page.locator('#apply-artwork:enabled').waitFor();
      await persist();
      assert.equal(ui.project.assets[ids[0]], invert(pixels[ids[0]]));
      for (const id of ids.slice(1)) assert.equal(ui.project.assets[id], undefined);
      // Invert only the other frames. Applying globally would undo the first edit.
      await tile(ids[1]).click();
      await tile(ids.at(-1)).click({modifiers:['Shift']});
      assert.equal(await page.locator('.frame-card input:checked').count(), ids.length-1);
      await page.check('#frame-invert');
      const preview = await page.locator('#sequence-preview').elementHandle();
      await page.click('#apply-artwork');
      await preview.waitForElementState('hidden');
      await persist();
      for (const id of ids) assert.equal(ui.project.assets[id], invert(pixels[id]), 'Saved frame '+id);
      await page.reload();
      await page.click('[data-tab="screen"]');
      await open(key);
      await tile(ids.at(-1)).dblclick();
      assert.equal(await page.locator('#pixel-canvas').evaluate(readCanvas), invert(pixels[ids.at(-1)]));
      await page.click('#pixel-cancel');
      const original = ids.map(id=>invert(pixels[id]));
      const verifyOrder = async expected => {
        await page.locator('#apply-artwork:enabled').waitFor();
        await page.evaluate(()=>window.snowydayFlushProject());
        assert.equal(await page.locator('.frame-card').count(),ids.length);
        for (const [i,id] of ids.entries()) assert.equal(ui.project.assets[id],expected[i],key+' slot '+i);
        assert.equal(ui.project.shutdownFrames,undefined);
        assert.equal(ui.project.screensaverFrames,undefined);
      };
      const [a,b,c] = original;
      await verifyOrder(original);
      await tile(ids[0]).click();
      await tile(ids[2]).click({modifiers:['Shift']});
      assert.ok(await page.isDisabled('#preset-count'));
      assert.equal(await page.inputValue('#preset-count'),'3');
      await page.click('#reverse-frames');
      await verifyOrder([c,b,a,...original.slice(3)]);
      await page.click('#undo-frames');
      await verifyOrder(original);
      await tile(ids[0]).click();
      await page.keyboard.press('Control+c');
      await tile(ids[1]).click();
      await page.keyboard.press('Control+v');
      await verifyOrder([a,a,...original.slice(2)]);
      await page.keyboard.press('Control+z');
      await verifyOrder(original);
      await tile(ids[0]).evaluate(el=>el.scrollIntoView({block:'center'}));
      await tile(ids[0]).dragTo(tile(ids[2]),{targetPosition:{x:124,y:44}});
      await verifyOrder([b,c,a,...original.slice(3)]);
      await page.click('#undo-frames');
      await verifyOrder(original);
      // An effect on two non-adjacent slots must leave the intervening slot intact.
      await tile(ids[0]).click();
      await tile(ids[2]).click({modifiers:['Control']});
      assert.equal(await page.inputValue('#preset-count'),'2');
      await page.selectOption('#preset-effect','Fade in');
      const current = await page.locator('#sequence-preview').elementHandle();
      await page.click('#apply-animation');
      await current.waitForElementState('hidden');
      await verifyOrder(['1'.repeat(4096),...original.slice(1)]);
      await page.click('#undo-frames');
      await verifyOrder(original);
      await page.click('#restore-animation');
      await page.evaluate(()=>window.snowydayFlushProject());
      for (const id of ids) assert.equal(ui.project.assets[id],undefined);
      await page.click('#undo-frames');
      await verifyOrder(original);
      await persist();
      console.log('PASS',key,'reverse, paste, drag, selected effect, restore and undo.');
      await close();
    }
    assert.deepEqual(Object.keys(ui.project.assets).map(Number), [...fixed.loading, ...fixed.heart]);
    await page.click('#browse-assets');
    const icons = await page.locator('#asset-grid [data-asset]').evaluateAll(nodes=>nodes.map(n=>n.dataset.asset));
    const expected = [0,...range(2,95),...range(100,166),...range(240,244),'shuffle'].map(String);
    assert.deepEqual(icons.slice().sort(),expected.sort());
    for (const id of icons) {
      if (!await page.isVisible('#asset-grid')) await page.click('#browse-assets');
      const asset = id==='shuffle' ? {width:20,height:16} : ui.assets[id];
      await page.click(`#asset-grid [data-asset="${id}"]`);
      const canvas = page.locator('#pixel-canvas');
      assert.deepEqual(await canvas.evaluate(c=>[c.width,c.height]),[asset.width,asset.height]);
      await page.click('#pixel-invert');
      await page.click('#pixel-save');
    }
    // The standalone SNOWSKY wordmark is not an extra boot frame.
    await open('boot');
    await page.click('#restore-animation');
    await page.evaluate(()=>window.snowydayFlushProject());
    assert.equal(ui.project.assets[0],invert(pixels[0]));
    await close();
    // The optional Shuffle icon is only written when its menu is enabled.
    await page.click('[data-tab="menus"]');
    await page.click('#add-menu');
    await page.click('[data-restore-menu="5"]');
    await persist();
    for (const id of icons) {
      if (id==='shuffle') assert.equal(ui.project.shuffleIcon,invert(ui.shuffleIcon));
      else assert.equal(ui.project.assets[id],invert(pixels[id]),'Edited icon '+id);
    }
    assert.deepEqual(errors,[]);
    console.log('PASS',icons.length,'standalone icons opened, edited and saved.',out);
    console.log(python(`
p = server.saved_project()
job = 'library'
server.JOBS[job] = dict(id=job)
server.build_job(job,p)
result = server.JOBS[job]
assert result['status']=='ready', result['message']
assert result['manifest']['shuffle']
image = firmware.Image(server.verified_output(job,result['manifest'],server.UPDATE_FILENAME))
rows = firmware.asset_table(image)
for i in (*range(96,100),*range(167,204)):
    assert (rows[i]['width'],rows[i]['height'])==(128,32)
    assert firmware.pixels(image,rows[i])==p['assets'][str(i)], i
for key,bits in firmware.compiled_assets(p,firmware.stock_image()).items():
    assert firmware.pixels(image,rows[int(key)])==bits, key
print('PASS Generated firmware includes all 41 HEART / LOADING frames and all edited bitmaps.')
`).trim());
  } finally {
    await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
