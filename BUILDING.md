# Building SNOWYDAY

The packaged editor runs offline. Electron hosts the JavaScript interface. The native C service reads projects, discovers USB volumes, compiles firmware, verifies builds and transfers files. A separate worker reads the output back and exercises the selected player routines in an ARM emulator.

The setup and portable app share the existing v2 autosave. The internal profile directory stays at `%LOCALAPPDATA%\SNOWYDAY 2` so v2.0.x users keep their work. The Windows display name is always **SNOWYDAY**. The v1 profile stays separate. Only the earlier update counter is read.

## Windows build inputs

Use Windows x64 and Node.js 22 or later with npm. Run the commands below in PowerShell from this folder. The usual build, package and test commands run without Python.

- **Compiler** — Use Zig 0.13.0 for Windows x64 at `.tools/ziglang/zig.exe` or set `SNOWYDAY_ZIG`.
- **Native libraries** — Put the Unicorn 2.1.4 and Capstone 5.0.9 x64 headers and DLLs under `.tools/native` or point `SNOWYDAY_NATIVE_SDK` to the equivalent directory. Use the same vendor release for each library's headers and binary. The Windows x64 binary distributions include these files. Only the native files are used.
- **Firmware** — Supply the official [FiiO ECHO NANO](https://www.fiio.com/newsinfo/1151351.html) V3.0.0 image under `firmware/ECHO NANO V3.0.0/NANOV300.IMG` or set `SNOWYDAY_V3_IMAGE`. The C service checks the base image before using it.
- **Desktop** — Extract [Electron 45.6.1](https://github.com/electron/electron/releases/tag/v45.6.1) for Windows x64 into `.build/electron-v45.6.1-win32-x64` or set `SNOWYDAY_ELECTRON_DIST`. The Windows .NET Framework C# compiler builds the icon helper, portable launcher and installer helper.
- **Packaging** — Supply `rcedit-x64.exe` and the electron-builder NSIS distribution with its matching SpiderBanner plug-in. The build looks in the local electron-builder cache. To override it, set `SNOWYDAY_RCEDIT` and `SNOWYDAY_MAKENSIS` to the two executables.

The native SDK directory has this layout. The Visual C++ x64 runtime can also be supplied through `SNOWYDAY_VC_RUNTIME` or the system installation.

```text
.tools/native/
  unicorn/include/unicorn/unicorn.h
  unicorn/lib/unicorn.dll
  capstone/include/capstone/capstone.h
  capstone/lib/capstone.dll
  vcruntime140.dll
```

Keep the complete include directories. The headers listed above depend on other headers beside them.

## Commands

| Command | Result |
| --- | --- |
| `npm run build:core` | Build the native compiler and worker. |
| `npm run dev` | Build the worker and launch the development editor. |
| `npm test` | Run native self-tests, profile and download checks. |
| `npm run build` | Build the portable EXE. |
| `npm run dist` | Build the portable EXE and setup in `dist/`. |
| `npm start` | Launch the packaged portable EXE. |

The desktop starts its worker on a temporary loopback port. Builds live in the session folder and are removed on exit. Save the image and any matching boot file before closing the editor.

The native service targets baseline Windows 10 x64. Keep `-target x86_64-windows.win10-gnu -mcpu=baseline` when changing the build. The reference suite checks the executable for CPU extensions. Set `SNOWYDAY_TEST_CORE` to the path of an extracted `snowyday-core.exe` and run `python -B tests/test_compiler_cpu.py` to check a specific package.

Both packages use the same verified staging directory. The native tests cover a short embedded animation and a streamed 6,702-frame animation. When available, the service tests also compile `projects/Boot-6528-previous.snowyday` and `projects/Boot-6702.snowyday`. Set `SNOWYDAY_TEST_PROJECTS` to point at a separate project directory. The checks read back both downloaded files and compare every boot and shutdown pixel. They never write to an attached player.

## Reference checks

The fixed V3 Thumb routines and localization data are in `core/v3/`. The compiler selects and links the required routines for each project. Inputs to the firmware editor contain project settings and pixels. They cannot supply firmware code or addresses.

Python 3.13 is optional for independent comparisons, regenerating fixed routines and running the older regression tests. Set `SNOWYDAY_FIRMWARE_TOOLS` to a compatible checkout with `tools/rknano_fw.py` and `tools/build_controls_v8.py`.

```powershell
python -m pip install --target firmware/analysis/python-deps -r requirements.txt
npm run check:objects
npm run test:reference
```

The first check independently assembles the objects in `.build/reference-objects` and compares them with the checked-in tables. To update the tables after changing their Thumb sources, run `python -B build/freeze.py --out core/v3`, inspect the changes and repeat both test suites. The optional PDF artwork comparison needs `pdfplumber` and `firmware/analysis/echo-nano-manual.pdf`.

For extracted packages, run the tests below from the development computer. The first checks embedded and streamed playback, timing, artwork edits, project recovery, downloads and session boundaries. The second measures median time across three runs per version and project, and compares image and boot file hashes at matching updater dates.

```powershell
python -B tests/native_packages.py PATH_TO_APP --require-projects --edge-cases
python -B tests/benchmark_versions.py PATH_TO_V2_0_1 PATH_TO_V2_1_0 PATH_TO_PROJECTS
```

The offline UI tests use Playwright and local Chrome. Set `NODE_PATH` and `SNOWYDAY_CHROME` as needed.

```powershell
$env:SNOWYDAY_OFFLINE = '1'
node tests/ui-smoke.cjs
node tests/ui-uac.cjs
node tests/ui-library.cjs
node tests/ui-wide-menus.cjs
```

Only rebuild the library scanner when its source changes. Use the GNU Arm Embedded Toolchain 7-2017-q4-major for Windows, then regenerate the fixed routines.

```powershell
python build/build_scan.py 'C:\path\to\gcc-arm-none-eabi-7-2017-q4-major-win32\bin'
```
