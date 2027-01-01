const { app, BrowserWindow, Menu, dialog, ipcMain, nativeTheme, shell } = require('electron');
const { spawn, spawnSync } = require('node:child_process');
const { randomUUID } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const readline = require('node:readline');
const { setTimeout: delay } = require('node:timers/promises');
const { firmwareRequest, saveFirmware } = require('./firmware-download.cjs');

const development = !app.isPackaged;
const runtime = development ? path.resolve(__dirname, '..') : path.resolve(process.resourcesPath, '..', '..');
// Both v2 packages share one profile and one instance lock, separate from v1.
const profile = process.env.SNOWYDAY_V2_HOME || path.join(process.env.LOCALAPPDATA || app.getPath('appData'), 'SNOWYDAY 2');
const selfTest = process.argv.includes('--self-test');
const startupTest = process.argv.includes('--startup-test');
const builds = path.join(profile, 'SessionBuilds', randomUUID());
const log = message => fs.appendFileSync(path.join(profile, 'companion.log'), message + '\n');
const core = path.join(runtime, 'core', 'snowyday-core.exe');
const web = path.join(runtime, development ? '.build' : '', 'editor', 'web');
const icon = path.join(development ? path.join(runtime, '.build') : __dirname, 'snowyday.ico');
const stockImage = development && process.env.SNOWYDAY_V3_IMAGE ||
  path.join(runtime, 'firmware', 'ECHO NANO V3.0.0', 'NANOV300.IMG');
let win, worker, origin, token, stopping = false, canClose = false;
let reopenRequested = false;
let firmwareWrites = Promise.resolve();

const electronProfile = path.join(profile, 'Electron');
fs.mkdirSync(path.join(electronProfile, 'Crashpad'), { recursive: true });
app.setPath('userData', electronProfile);
app.setPath('sessionData', electronProfile);
app.setPath('crashDumps', path.join(electronProfile, 'Crashpad'));
app.setAppLogsPath(path.join(electronProfile, 'logs'));
app.setAppUserModelId('com.heirofplums.snowyday.v2');
nativeTheme.themeSource = 'dark';

function workerOptions(outputDir) {
  return {
    cwd: runtime, windowsHide: true,
    env: {
      ...process.env,
      SNOWYDAY_DATA_DIR: path.join(profile, 'data'),
      SNOWYDAY_PREVIOUS_DATA_DIR: path.basename(profile) === 'SNOWYDAY 2'
        ? path.join(profile, '..', 'SNOWYDAY', 'data') : '',
      SNOWYDAY_OUTPUT_DIR: outputDir,
      SNOWYDAY_WEB: web,
      SNOWYDAY_DESKTOP: '1',
      SNOWYDAY_V3_IMAGE: stockImage,
    },
  };
}

function startWorker() {
  return new Promise((resolve, reject) => {
    worker = spawn(core, ['serve'], workerOptions(builds));
    worker.stderr.on('data', data => log(data.toString()));
    worker.once('error', reject);
    worker.once('exit', code => reject(new Error('Firmware companion exited with code ' + code)));
    readline.createInterface({ input: worker.stdout }).on('line', line => {
      const match = /^SNOWYDAY (http:\/\/127\.0\.0\.1:\d+)$/.exec(line.trim());
      if (match) resolve(match[1]);
    });
  });
}

function notify(message) {
  if (win && !win.isDestroyed()) win.webContents.send('studio:message', message);
}

// Project and artwork exports still use numbered copies.
function reserveExport(name) {
  const directory = app.getPath('downloads');
  fs.mkdirSync(directory, { recursive: true });
  const basename = path.win32.basename(name) || 'SNOWYDAY';
  const { name: stem, ext } = path.parse(basename);
  for (let suffix = 0; ; suffix++) {
    const target = path.join(directory, suffix ? `${stem} (${suffix})${ext}` : stem + ext);
    try {
      fs.closeSync(fs.openSync(target, 'wx'));
      return target;
    } catch (error) {
      if (error.code !== 'EEXIST') throw error;
    }
  }
}

async function stopWorker() {
  if (worker && worker.exitCode === null && worker.signalCode === null) {
    const exited = new Promise(resolve => worker.once('exit', () => resolve(true)));
    if (!await Promise.race([exited, delay(3000, false)])) {
      worker.kill();
      await Promise.race([exited, delay(1000)]);
    }
  }
  fs.rmSync(builds, { recursive: true, force: true });
}

function focusStudio() {
  if (!win || win.isDestroyed()) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function cancelClose() {
  stopping = false;
  if (reopenRequested) focusStudio();
  reopenRequested = false;
}

async function closeStudio(event) {
  if (canClose) return;
  event.preventDefault();
  if (stopping) return;
  stopping = true;
  try {
    await firmwareWrites;
    if (origin && token && worker.exitCode === null) {
      // A long animation may still be writing when the window is closed.
      // Wait for the final project snapshot before shutting down the worker.
      try {
        await win.webContents.executeJavaScript('window.snowydayFlushProject?.()');
      } catch (error) {
        log('Project save failed: ' + error.message);
        const choice = await dialog.showMessageBox(win, {
          type: 'warning', message: 'PROJECT COULD NOT BE SAVED',
          buttons: ['KEEP EDITING', 'CLOSE WITHOUT SAVING'], defaultId: 0, cancelId: 0,
        });
        if (choice.response === 0) {
          cancelClose();
          return;
        }
      }
      const response = await fetch(origin + '/api/shutdown', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Snowyday-Token': token },
        body: '{}',
        signal: AbortSignal.timeout(3000),
      });
      if (response.status === 409) {
        notify({ type: 'close-blocked' });
        cancelClose();
        return;
      }
      if (!response.ok) throw new Error('Studio returned ' + response.status);
    }
  } catch (error) {
    log('Shutdown: ' + error.message);
    // A timeout is not confirmation that the service finished writing USB
    // files. Leave the active process and its recovery files intact.
    if (worker && worker.exitCode === null && worker.signalCode === null) {
      cancelClose();
      await dialog.showMessageBox(win, {
        type: 'warning', message: 'COULD NOT CONFIRM A SAFE CLOSE',
        detail: 'WAIT FOR ANY TRANSFER TO FINISH AND TRY AGAIN.',
        buttons: ['OK'],
      });
      return;
    }
  }
  try { await stopWorker(); }
  catch (error) { log('Session cleanup: ' + error.message); }
  canClose = true;
  win.close();
}

function toggleMaximize() {
  if (win.isMaximized()) win.unmaximize();
  else win.maximize();
}

async function openStudio() {
  if (!fs.existsSync(stockImage)) throw new Error('The verified firmware source is missing. Reinstall SNOWYDAY.');
  Menu.setApplicationMenu(null);
  win = new BrowserWindow({
    title: 'SNOWYDAY', width: 1460, height: 980, minWidth: 320, minHeight: 360,
    frame: false, show: !startupTest, backgroundColor: '#000000',
    icon,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      sandbox: true, contextIsolation: true, nodeIntegration: false, devTools: false,
    },
  });
  win.on('close', closeStudio);
  const contents = win.webContents;
  contents.setWindowOpenHandler(() => ({ action: 'deny' }));
  contents.on('will-navigate', (event, url) => {
    if (!origin || !url.startsWith(origin + '/')) event.preventDefault();
  });
  contents.session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  contents.session.setPermissionCheckHandler(() => false);
  contents.session.on('will-download', (event, item, source) => {
    if (source !== contents || stopping) { event.preventDefault(); return; }
    try {
      const request = firmwareRequest(origin, item.getURL());
      if (request) {
        // Chromium's choice of filename is irrelevant to an update. Only a
        // verified build from this session may replace the fixed player names.
        event.preventDefault();
        firmwareWrites = firmwareWrites.then(async () => {
          const result = await saveFirmware(request, builds, app.getPath('downloads'), log);
          notify({ type: 'download-complete', ...result });
        }).catch(error => {
          log('Firmware download: ' + error.message);
          const reason = ['EBUSY','EPERM','EACCES'].includes(error.code) ? 'locked' : 'failed';
          notify({ type: 'download-failed', reason });
        });
        return;
      }
      const destination = reserveExport(item.getFilename());
      item.setSavePath(destination);
      item.once('done', (_, state) => {
        if (state !== 'completed') {
          try { fs.rmSync(destination, { force: true }); } catch (error) { log(error.message); }
        }
        notify({ type: state === 'completed' ? 'download-complete' : 'download-failed', name: path.relative(app.getPath('downloads'), destination) });
      });
    } catch (error) {
      event.preventDefault();
      log('Download: ' + error.message);
      notify({ type: 'download-failed' });
    }
  });
  for (const event of ['maximize', 'unmaximize', 'restore'])
    win.on(event, () => notify({ type: 'window-state', maximized: win.isMaximized() }));
  ipcMain.on('studio:command', (event, command) => {
    if (!origin || event.sender !== contents || !event.senderFrame?.url.startsWith(origin + '/')) return;
    switch (command) {
      case 'close-studio':
      case 'window-close': win.close(); break;
      case 'window-minimize': win.minimize(); break;
      case 'window-maximize': toggleMaximize(); break;
      case 'open-builds':
        fs.mkdirSync(builds, { recursive: true });
        void shell.openPath(builds).then(error => { if (error) log(error); });
        break;
    }
  });
  origin = await Promise.race([startWorker(), delay(20000).then(() => { throw new Error('Firmware companion did not start'); })]);
  const response = await fetch(origin + '/api/session', { signal: AbortSignal.timeout(5000) });
  if (!response.ok) throw new Error('Firmware companion is unavailable');
  ({ token } = await response.json());
  await win.loadURL(origin + '/');
  for (let attempts = 0; attempts < 160; attempts++) {
    if (await contents.executeJavaScript('window.snowydayReady === true')) break;
    if (attempts === 159) throw new Error('Studio resources did not finish loading');
    await delay(125);
  }
  if (startupTest) {
    const error = await contents.executeJavaScript('window.snowydayStartupError || null');
    if (error) throw new Error(error);
    const waitForWindowState = async expected => {
      for (let attempts = 0; attempts < 40; attempts++) {
        if (win.isMaximized() === expected && await contents.executeJavaScript(
          `document.body.classList.contains('maximized') === ${expected}`)) return;
        await delay(50);
      }
      throw new Error('Window maximize or restore failed');
    };
    win.show();
    toggleMaximize();
    await waitForWindowState(true);
    toggleMaximize();
    await waitForWindowState(false);
    fs.writeFileSync(path.join(profile, 'startup-test.txt'),
      `PASS: studio opened, maximize and restore verified. Electron ${process.versions.electron}, Chromium ${process.versions.chrome}\n`);
    win.close();
  }
}

if (selfTest) {
  const result = spawnSync(core, ['self-test'],
    { ...workerOptions(path.join(profile, 'Builds')), encoding: 'utf8', timeout: 240000 });
  fs.writeFileSync(path.join(profile, 'self-test.txt'),
    `Electron ${process.versions.electron}, Chromium ${process.versions.chrome}\n` +
    (result.stdout || '') + (result.stderr || '') + (result.error?.message || ''));
  app.exit(result.status ?? 1);
} else if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    // A window finishing its last save can still own the single-instance lock.
    if (stopping) reopenRequested = true;
    else focusStudio();
  });
  app.on('window-all-closed', () => {
    if (reopenRequested) app.relaunch();
    app.quit();
  });
  app.whenReady().then(openStudio).catch(async error => {
    fs.writeFileSync(path.join(profile, 'startup-error.txt'), error.stack || String(error));
    if (startupTest) fs.writeFileSync(path.join(profile, 'startup-test.txt'), 'FAIL: ' + error.message);
    else if (!stopping) dialog.showErrorBox('SNOWYDAY', error.message.toUpperCase());
    try { await stopWorker(); } catch (cleanupError) { log(cleanupError.message); }
    app.exit(1);
  });
}
