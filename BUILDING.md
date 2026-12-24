# Building SNOWYDAY 2

The desktop application calls `snowyday-core.exe` for firmware generation. The C engine compiles the menu tree, library views, control bindings, audio and power options, artwork, animation storage, update header and CRC. It also stages and verifies USB writes. The Python service validates saved projects, discovers volumes, runs an independent reconstruction and executes the ARM tests before making a build available. Missing or failed native builds stop the job.

Both packages share the separate `SNOWYDAY 2` profile. The v1 update counter is read only to keep firmware dates increasing. Open existing projects from the folder button.

Use Windows x64 and Python 3.13. For a source build, point the compiler to a local copy of the official ECHO NANO V3.0.0 `NANOV300.IMG`. The packaged app includes this image. [FiiO firmware downloads](https://www.fiio.com/newsinfo/1151351.html)

The build and verifier require a compatible firmware-tool checkout containing `tools/rknano_fw.py` and `tools/build_controls_v8.py`. Use Node.js and npm to run the build commands. The C toolchain is local to this checkout.

## Run the editor

Run these commands in PowerShell from the repository root.

```powershell
python -m pip install --target firmware/analysis/python-deps -r requirements.txt
python -m pip install --target .tools --no-deps --only-binary=:all: ziglang==0.13.0
$env:SNOWYDAY_FIRMWARE_TOOLS = 'C:\path\to\compatible-firmware-tools'
$env:SNOWYDAY_V3_IMAGE = 'C:\path\to\NANOV300.IMG'
npm run build:core
npm run dev
```

The development editor opens at `http://127.0.0.1:8766`. Build output goes to `firmware/generated/`. Run `npm start` for the packaged portable editor.

## Build the Windows installer

Extract the official Electron 45.6.1 Windows x64 ZIP and use `makensis.exe` from the electron-builder NSIS cache. The build looks for `rcedit-x64.exe` in that cache or accepts it through `--rcedit`. [Electron 45.6.1](https://github.com/electron/electron/releases/tag/v45.6.1)

```powershell
$env:SNOWYDAY_ELECTRON_DIST = 'C:\path\to\electron-win32-x64'
$env:SNOWYDAY_MAKENSIS = 'C:\path\to\makensis.exe'
npm run dist
```

This builds the native compiler, portable app and installer in order. Run `npm run build` for just the compiler and portable app. Both packages include the local V3.0.0 image for offline use. The packaging scripts write only to this checkout's build and distribution directories.

Both Windows builds run a required 6,702-frame animation test in the packaged runtime. The emulator checks every frame read from simulated storage against the expected display output.

## Rebuild the library scanner

The editor and both Windows packages use the included `src/scan/refresh.bin` and `src/scan/symbols.py`. Only rebuild them when changing the scanner source. Use the `bin` directory of the GNU Arm Embedded Toolchain 7-2017-q4-major for Windows.

```powershell
python build/build_scan.py 'C:\path\to\gcc-arm-none-eabi-7-2017-q4-major-win32\bin'
```

## Run checks

Run the firmware and host checks with the firmware image and tool checkout configured. The download tests use Node.js.

```powershell
python -m unittest discover -s tests
python src/package_selftest.py
node --test tests/firmware-download.cjs
```

For the offline UI tests, make Playwright available via `NODE_PATH` and set `SNOWYDAY_CHROME` to select a Chrome executable. The bitmap fixtures are generated from your local firmware image.

```powershell
$env:SNOWYDAY_OFFLINE = '1'
node tests/ui-smoke.cjs
node tests/ui-uac.cjs
node tests/ui-library.cjs
node tests/ui-wide-menus.cjs
```

For compatibility checks, run `python tests/compare_v1.py v1.2.0/release-source/src projects` with the firmware paths set. This compares the image and the optional boot file at a fixed update date. Use the extracted runtime's `python/python.exe -B tests/check_long_projects.py` to exercise both long projects through the production build path. Set `SNOWYDAY_TEST_PROJECTS` if the files are outside `projects/`.

## Source layout

- `assets/` contains the README screenshot and final branding.
- `build/` contains the Windows packaging tools and NSIS installer script.
- `electron/` contains the desktop host and preload bridge.
- `core/` contains the Windows C compiler. The build assembles fixed V3 Thumb routines once with `build/freeze.py`. Per-project decisions and linking take place in C.
- `src/` contains the editor, local server, Thumb sources and reference verifier.
- `tests/` contains the UI, firmware, and host regression tests.
