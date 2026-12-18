// node --test tests/firmware-download.cjs
// No user Downloads, editor profile or USB devices are touched.
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');
const { firmwareRequest, saveFirmware } = require('../electron/firmware-download.cjs');

const IMAGE = 'NANOV300.IMG', BOOT = 'SNOWBOOT.BIN';
const origin = 'http://127.0.0.1:5151', id = '20261218-145919-012ab9';
const url = origin + '/download/' + id + '/';
const sha = data => createHash('sha256').update(data).digest('hex');

async function fixture(t, paired = true) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'snowyday-download-'));
  t.after(() => fs.rm(root, { recursive:true, force:true }));
  const dir = path.join(root, '다운로드');
  const source = path.join(root, id);
  const target = name => path.join(dir, name);
  const read = name => fs.readFile(target(name), 'utf8');
  const names = async () => (await fs.readdir(dir)).sort();
  await fs.mkdir(source);
  await fs.mkdir(dir);
  const manifest = { id, filename:IMAGE, size:3, sha256:sha('new') };
  await fs.writeFile(path.join(source, IMAGE), 'new');
  if (paired) {
    manifest.externalBoot = { file:BOOT, bytes:4, sha256:sha('boot') };
    await fs.writeFile(path.join(source, BOOT), 'boot');
  }
  t.mock.method(globalThis, 'fetch', async request => {
    assert.equal(request, origin + '/api/jobs/' + id);
    return Response.json({ status:'ready', manifest });
  });
  const logs = [];
  const save = filename => saveFirmware(firmwareRequest(origin, url + filename), root, dir, msg => logs.push(msg));
  return { source, target, read, names, save, logs };
}

test('only local, structured compiled image links select the overwrite path', () => {
  assert.deepEqual(firmwareRequest(origin, url + BOOT + '?paired=1'), { origin, id, name:BOOT });
  assert.equal(firmwareRequest(origin, url + 'manifest.json'), null);
  assert.equal(firmwareRequest(origin, url + '../' + IMAGE), null);
  assert.equal(firmwareRequest(origin, 'blob:' + origin + '/Export'), null);
  assert.equal(firmwareRequest(origin, (url + IMAGE).replace('5151','9090')), null);
});

test('single image replaces a previous build in Downloads without suffixes', async t => {
  const { target, read, names, save } = await fixture(t, false);
  await fs.writeFile(target(IMAGE), 'old');
  await fs.writeFile(target(BOOT), 'leave');
  for (let i=0; i<2; i++) {
    assert.deepEqual(await save(IMAGE), { name:IMAGE, paired:false });
    assert.deepEqual(await names(), [IMAGE, BOOT]);
    assert.equal(await read(IMAGE), 'new');
    assert.equal(await read(BOOT), 'leave');
  }
  await assert.rejects(save(BOOT), /Invalid download/);
});

test('either paired link updates both exact filenames and only reports a clean name', async t => {
  const { target, read, names, save } = await fixture(t);
  for (const name of [BOOT, IMAGE]) {
    await fs.writeFile(target(IMAGE), 'previous');
    await fs.writeFile(target(BOOT), 'previous');
    assert.deepEqual(await save(name + '?paired=1'), { name:IMAGE, paired:true });
    assert.equal(await read(IMAGE), 'new');
    assert.equal(await read(BOOT), 'boot');
    assert.deepEqual(await names(), [IMAGE, BOOT]);
  }
});

test('verification failure preserves the existing files', async t => {
  const { source, target, read, names, save } = await fixture(t);
  await fs.writeFile(target(IMAGE), 'old');
  await fs.writeFile(target(BOOT), 'prior');
  await fs.writeFile(path.join(source, BOOT), 'fake');
  await assert.rejects(save(IMAGE), /verification/);
  assert.equal(await read(IMAGE), 'old');
  assert.equal(await read(BOOT), 'prior');
  assert.deepEqual(await names(), [IMAGE, BOOT]);
});

for (const previous of [false,true]) {
  test('locked image preserves the original state, existing animation = ' + previous, async t => {
    const { target, read, names, save } = await fixture(t);
    await fs.writeFile(target(IMAGE), 'old');
    if (previous) await fs.writeFile(target(BOOT), 'prior');
    const rename = fs.rename;
    t.mock.method(fs, 'rename', async (from, to) => {
      if (to === target(IMAGE)) throw Object.assign(new Error('Locked'), { code:'EBUSY' });
      return rename(from, to);
    });
    await assert.rejects(save(IMAGE), { code:'EBUSY' });
    assert.equal(await read(IMAGE), 'old');
    if (previous) assert.equal(await read(BOOT), 'prior');
    assert.deepEqual(await names(), previous ? [IMAGE, BOOT] : [IMAGE]);
  });
}

test('rollback failure leaves a logged recovery copy', async t => {
  const { target, read, names, save, logs } = await fixture(t);
  await fs.writeFile(target(IMAGE), 'old');
  await fs.writeFile(target(BOOT), 'prior');
  const rename = fs.rename;
  t.mock.method(fs, 'rename', async (from, to) => {
    if (path.basename(from) === BOOT) return rename(from, to);
    throw Object.assign(new Error('Locked'), { code:'EBUSY' });
  });
  await assert.rejects(save(IMAGE), { code:'EBUSY' });
  assert.equal(await read(IMAGE), 'old');
  const stage = (await names()).find(name => name.startsWith('.snowyday-'));
  assert.ok(stage && logs.some(msg => msg.includes(target(stage))));
  assert.equal(await read(path.join(stage, 'previous-' + BOOT)), 'prior');
});
