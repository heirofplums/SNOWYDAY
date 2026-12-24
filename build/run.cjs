// Local-only Windows build entry points. No publishing or installation.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { version, productName } = require('../electron/package.json');
const root = path.dirname(__dirname);
const env = { ...process.env, PYTHONIOENCODING: 'utf-8' };
const target = process.argv[2];
const py = env.SNOWYDAY_PYTHON || 'python';
const at = (...parts) => path.resolve(root, ...parts);
const cache = path.join(os.homedir(), 'AppData/Local/electron-builder/Cache');
const resolveInput = (key, ...locations) => {
  const file = env[key] || locations.find(fs.existsSync);
  if (!file || !fs.existsSync(at(file))) throw new Error('Set ' + key + ' to an existing local path.');
  return at(file);
};
function run(file, ...args) {
  const result = spawnSync(file, args, { cwd: root, env, stdio: 'inherit', windowsHide: true });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status || 1);
}
if (target === 'start') {
  run(at('dist', productName + '.Portable.' + version + '.exe'));
  process.exit(0);
}
env.SNOWYDAY_V3_IMAGE = resolveInput('SNOWYDAY_V3_IMAGE',
  at('firmware/ECHO NANO V3.0.0/NANOV300.IMG'));
env.SNOWYDAY_FIRMWARE_TOOLS = resolveInput('SNOWYDAY_FIRMWARE_TOOLS',
  at('nanitecfw-main'));
if (target === 'dev') {
  run(py, 'src/server.py');
} else if (target === 'test') {
  run(py, '-m', 'unittest', 'discover', '-s', 'tests');
  run(py, 'src/package_selftest.py');
  run(process.execPath, '--test', 'tests/firmware-download.cjs');
} else if (['portable', 'all', 'core'].includes(target)) {
  run(py, 'build/build_core.py');
  if (target !== 'core') {
    const electron = resolveInput('SNOWYDAY_ELECTRON_DIST',
      at('.build/electron-v45.6.1-win32-x64'));
    const args = ['build/build_exe.py', '--electron-dist', electron];
    if (env.SNOWYDAY_RCEDIT) args.push('--rcedit', at(env.SNOWYDAY_RCEDIT));
    run(py, ...args);
    if (target === 'all') run(py, ...args, '--makensis',
      resolveInput('SNOWYDAY_MAKENSIS', path.join(cache, 'nsis/nsis-3.0.4.1/makensis.exe')));
  }
} else {
  throw new Error('Choose start, dev, core, portable, all or test.');
}
