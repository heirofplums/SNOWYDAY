// Local Windows builds. The app, compiler, installer and standard tests do not invoke Python.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { productName, version } = require('../electron/package.json');
const root = path.dirname(__dirname);
const at = (...parts) => path.resolve(root, ...parts);
const build = at('.build');
const env = { ...process.env, ZIG_GLOBAL_CACHE_DIR: at('.build/zig-cache'), ZIG_LOCAL_CACHE_DIR: at('.build/zig-local') };
const target = process.argv[2];
const cache = path.join(os.homedir(), 'AppData/Local/electron-builder/Cache');
const core = at('core/snowyday-core.exe');
const stock = 'firmware/ECHO NANO V3.0.0/NANOV300.IMG';
const dlls = ['unicorn.dll', 'capstone.dll', 'vcruntime140.dll'];
const resolveInput = (key, ...paths) => {
  const p = env[key] || paths.find(name => fs.existsSync(at(name)));
  if (!p || !fs.existsSync(at(p))) throw new Error('Set ' + key + ' to an existing local path.');
  return at(p);
};

function run(file, args, options = {}) {
  const result = spawnSync(file, args, { cwd: root, env, stdio: 'inherit', windowsHide: true, ...options });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(path.basename(file) + ' exited with ' + (result.status ?? result.signal));
  return result;
}

function compile() {
  const zig = env.SNOWYDAY_ZIG = resolveInput('SNOWYDAY_ZIG', '.tools/ziglang/zig.exe');
  const sdk = resolveInput('SNOWYDAY_NATIVE_SDK', '.tools/native', 'firmware/analysis/python-deps');
  const linker = at('.build/link');
  fs.mkdirSync(linker,{recursive:true});
  const lib = path.join(linker,'unicorn.lib');
  run(zig, ['dlltool', '-m', 'i386:x86-64', '-d', 'core/unicorn.def', '-l', lib]);
  const sources = ['engine','features','controls','art','animations','check_vm','bounds_check','verify',
    'feature_check','power_check','settings_check','playback_check','project','usb','service','vendor/cJSON'];
  const exe = path.join(linker,'snowyday-core.exe');
  run(zig, ['cc','-target','x86_64-windows.win10-gnu','-mcpu=baseline',
    '-std=c11','-Wall','-Wextra','-Werror','-O2','-s','-municode','-DCJSON_NESTING_LIMIT=64',
    '-Icore/v3','-I'+path.join(sdk, 'unicorn/include'),'-I'+path.join(sdk, 'capstone/include'),
    ...sources.map(unit => 'core/'+unit+'.c'), lib, '-lsetupapi','-lbcrypt','-lws2_32','-o',exe]);
  const paths = [path.join(sdk,'unicorn/lib/unicorn.dll'), path.join(sdk,'capstone/lib/capstone.dll'),
    resolveInput('SNOWYDAY_VC_RUNTIME', path.join(sdk,'vcruntime140.dll'), path.join(env.SystemRoot,'System32/vcruntime140.dll'))];
  function update(src,dest) {
    if (!fs.existsSync(dest) || !fs.readFileSync(src).equals(fs.readFileSync(dest))) fs.copyFileSync(src,dest);
  }
  for (const [i, dll] of dlls.entries()) update(paths[i], path.join(linker,dll));
  const revision = run(exe, ['--version'], { stdio:'pipe', encoding:'utf8' }).stdout.trim();
  assert.equal(revision, 'snowyday-core '+version+' SDC2');
  console.log(revision);
  for (const dll of dlls) update(path.join(linker,dll),at('core',dll));
  if (!fs.existsSync(core) || !fs.readFileSync(exe).equals(fs.readFileSync(core))) fs.renameSync(exe, core);
}

function reference(checkOnly) {
  // The old tools independently assemble and verify the pinned Thumb objects.
  const py = env.SNOWYDAY_PYTHON || 'python';
  env.PYTHONIOENCODING = 'utf-8';
  const out = at('.build/reference-objects');
  run(py, ['-B','build/freeze.py','--out',out]);
  for (const name of ['features.inc','controls.inc','animations.inc','labels.inc']) {
    const read = file => fs.readFileSync(file, 'utf8').replace(/\r\n/g,'\n');
    assert.ok(read(at(out,name)) === read(at('core/v3',name)), name+' differs from the reference assembler');
  }
  console.log('PASS: all four V3 object tables match the reference assembler.');
  if (checkOnly) return;
  const nsis = path.join(cache,'nsis/nsis-3.0.4.1/makensis.exe');
  if (!env.SNOWYDAY_MAKENSIS && fs.existsSync(nsis)) env.SNOWYDAY_MAKENSIS = nsis;
  run(py, ['-B', 'tests/native_packages.py', '.']);
  run(py, ['-B', '-m', 'unittest', 'discover', '-s', 'tests']);
}

function main() {
  assert.equal(productName, 'SNOWYDAY');
  assert.equal(version, require('../package.json').version);
  assert.match(version, /^\d+\.\d+\.\d+$/);
  if (target === 'start') return run(at('dist',productName+'.Portable.'+version+'.exe'),process.argv.slice(3));
  if (!['core','dev','portable','all','test','reference','check-objects'].includes(target)) throw new Error('Unknown build command');
  fs.mkdirSync(build,{recursive:true});
  if (target !== 'check-objects') compile();
  if (target === 'core') return;
  env.SNOWYDAY_V3_IMAGE = resolveInput('SNOWYDAY_V3_IMAGE', stock);
  if (target === 'reference' || target === 'check-objects') return reference(target === 'check-objects');
  const packaging = require('./package.cjs')({ at, build, env, run, resolveInput, productName, version, cache, stock, dlls });
  if (target === 'test') {
    run(core,['self-test']);
    run(process.execPath,['--test','tests/firmware-download.cjs','tests/native-service.cjs']);
    return;
  }
  const electron = resolveInput('SNOWYDAY_ELECTRON_DIST', '.build/electron-v45.6.1-win32-x64');
  if (target === 'dev') {
    packaging.prepareWeb();
    delete env.ELECTRON_RUN_AS_NODE;
    return run(path.join(electron,'electron.exe'), [at('electron'), ...process.argv.slice(3)]);
  }
  packaging.bundle(electron, target === 'all');
}
main();
