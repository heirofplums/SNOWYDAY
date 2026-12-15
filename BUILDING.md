# Building SNOWYDAY

Use Windows x64 and Python 3.13. For a source build, point the compiler to a local copy of the official ECHO NANO V3.0.0 `NANOV300.IMG`. The packaged app includes this image. [FiiO firmware downloads](https://www.fiio.com/newsinfo/1151351.html)

The firmware compiler requires a compatible firmware-tool checkout containing `tools/rknano_fw.py` and `tools/build_controls_v8.py`.

## Run the editor

From the repository root in PowerShell:

```powershell
python -m pip install --target firmware/analysis/python-deps -r requirements.txt
$env:SNOWYDAY_FIRMWARE_TOOLS = 'C:\path\to\compatible-firmware-tools'
$env:SNOWYDAY_V3_IMAGE = 'C:\path\to\NANOV300.IMG'
python src/server.py
```

The editor opens at `http://127.0.0.1:8765`. Build output goes to `firmware/generated/`.

## Build the Windows installer

Extract the official Electron 45.6.1 Windows x64 ZIP and use `makensis.exe` from the electron-builder NSIS cache. The build looks for `rcedit-x64.exe` in that cache or accepts it through `--rcedit`. [Electron 45.6.1](https://github.com/electron/electron/releases/tag/v45.6.1)

```powershell
python build/build_exe.py --electron-dist 'C:\path\to\electron-win32-x64' --makensis 'C:\path\to\makensis.exe' --stock-image 'C:\path\to\NANOV300.IMG'
```

The installer is written to `dist/SNOWYDAY.Setup.<version>.exe` with the supplied official V3.0.0 image for offline use.

Both Windows builds run a required 6,702-frame animation test in the packaged runtime. The emulator checks every frame read from simulated storage against the expected display output.

## Run checks

With the firmware image and tool checkout configured:

```powershell
python tests/test_host.py
python tests/test_configuration.py
python tests/test_uac_v3.py
python src/package_selftest.py
```

For the offline UI test, make Playwright available via `NODE_PATH`, set `SNOWYDAY_OFFLINE=1`, and run `node tests/ui-smoke.cjs` and `node tests/ui-uac.cjs`. Set `SNOWYDAY_CHROME` to select a Chrome executable. The bitmap fixtures are generated from your local firmware image.

## Source layout

- `assets/` contains the README screenshot and final branding.
- `build/` contains the Windows packaging tools and NSIS installer script.
- `electron/` contains the desktop host and preload bridge.
- `src/` contains the editor, local server, and firmware compiler.
- `tests/` contains the UI, firmware, and host regression tests.
