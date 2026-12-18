const { createHash } = require('node:crypto');
const { createReadStream } = require('node:fs');
const fs = require('node:fs/promises');
const path = require('node:path');

const IMAGE = 'NANOV300.IMG';
const BOOT = 'SNOWBOOT.BIN';

function firmwareRequest(origin, url) {
  const source = new URL(url);
  if (source.origin !== origin) return null;
  const match = /^\/download\/(\d{8}-\d{6}-[a-f0-9]{6})\/(NANOV300\.IMG|SNOWBOOT\.BIN)$/.exec(source.pathname);
  if (!match) return null;
  return { origin, id: match[1], name: match[2] };
}

async function stageFile(source, target, bytes, sha256) {
  await fs.copyFile(source, target, fs.constants.COPYFILE_EXCL);
  if ((await fs.stat(target)).size !== bytes) throw new Error('Unexpected download size');
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(target)) hash.update(chunk);
  if (hash.digest('hex') !== sha256) throw new Error('Download failed verification');
}

// Use the running companion's manifest, never a path or digest supplied by
// the renderer. Either long-animation link saves the whole verified pair.
async function saveFirmware({ origin, id, name }, builds, directory, log) {
  const response = await fetch(origin + '/api/jobs/' + id, {
    redirect: 'error', signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) throw new Error('Build unavailable');
  const { status, manifest } = await response.json();
  if (status !== 'ready' || manifest?.id !== id || manifest.filename !== IMAGE ||
      (name === BOOT && !manifest.externalBoot)) throw new Error('Invalid download');
  const boot = manifest.externalBoot;
  const source = path.join(builds, id);
  await fs.mkdir(directory, { recursive: true });
  // Stage on the destination volume so each replacement is an atomic rename.
  const stage = await fs.mkdtemp(path.join(directory, '.snowyday-'));
  const bootFile = path.join(directory, BOOT);
  const backup = path.join(stage, 'previous-' + BOOT);
  let retain = false;
  let previousBoot = false;
  try {
    await stageFile(path.join(source, IMAGE), path.join(stage, IMAGE), manifest.size, manifest.sha256);
    if (boot) {
      await stageFile(path.join(source, BOOT), path.join(stage, BOOT), boot.bytes, boot.sha256);
      try {
        await fs.copyFile(bootFile, backup, fs.constants.COPYFILE_EXCL);
        previousBoot = true;
      } catch (error) {
        if (error.code !== 'ENOENT') throw error;
      }
      await fs.rename(path.join(stage, BOOT), bootFile);
    }
    // Publish the updater last. If it is in use, restore the old animation.
    try {
      await fs.rename(path.join(stage, IMAGE), path.join(directory, IMAGE));
    } catch (error) {
      if (boot) {
        try {
          if (previousBoot) await fs.rename(backup, bootFile);
          else await fs.unlink(bootFile);
        } catch (restoreError) {
          retain = true;
          log('Could not restore animation. Recovery files in ' + stage + ' · ' + restoreError.message);
        }
      }
      throw error;
    }
    return { name: IMAGE, paired: Boolean(boot) };
  } finally {
    if (!retain) {
      await fs.rm(stage, { recursive: true, force: true, maxRetries: 3 })
        .catch(error => log('Download staging cleanup: ' + error.message));
    }
  }
}

module.exports = { firmwareRequest, saveFirmware };
