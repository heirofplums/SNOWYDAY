# SNOWYDAY

![SNOWYDAY button editor showing the ECHO NANO controls and playback assignments](assets/menus.png)

**Firmware editor for the FiiO SNOWSKY ECHO NANO.**

Change Menu Layout. Give the volume buttons a different job while browsing. Draw a new menu icon, or add your own boot animation. Customize aesthetics to your taste.

[SNOWYDAY v2.1.0 release notes](RELEASE_NOTES.md)

## What you can change

- **Menus** — Drag the main menus into order, choose which entries appear, and edit their icons pixel by pixel.

- **Buttons** — Set how the knob, select button, and volume buttons behave during playback, in menus, in scrolling lists, and at yes/no prompts. **Add to Favorite** is available in Playback.

- **Screen** — Import images or GIFs, adjust contrast and threshold, and edit individual frames. Set separate playback rates for boot and shutdown animations from 1 to 60 FPS.

- **Functions** — Remember the last menu tab, change the volume-limit knob direction, choose a button to skip the intro, or move UAC charging from the USB DAC shortcut to System Settings.

- **Icons & Animations** — Pour your artistic choices into creating the Firmware you desire. You can mix Animation effects onto other Animation effects as well.

## Using it

Run the Windows x64 setup and launch **SNOWYDAY** from the Start menu or desktop shortcut. SNOWYDAY uses the verified ECHO NANO V3.0.0 firmware bundled with the installer. Editing and firmware generation run offline.

1. Open the editor and customize your player. Use the folder button to save your work as a `.snowyday` project.
2. Press **Generate Firmware** to compile the image and run the built-in checks. Open the test results or build manifest from the results window.
3. Download the Custom Firmware before closing the studio if you want to keep it. You can reopen the most recent build during the same session.

## Project files

A `.snowyday` file holds your settings and artwork. Open it again to change a frame or try another button layout. SNOWYDAY generates `NANOV300.IMG` for download or USB upload.

Long boot animations work automatically. When a sequence exceeds the embedded capacity, SNOWYDAY generates `SNOWBOOT.BIN` alongside `NANOV300.IMG`. USB upload transfers and checks both files. For a manual transfer, put both files from the same build at the top level of internal storage. Keep `SNOWBOOT.BIN` there after updating.

## Firmware build speed

In v2.1.0, the local service handles projects, firmware generation, verification and USB transfers in C. The desktop interface uses Electron and JavaScript. The app and standard Windows builds run without Python.

**Compile + Test** took 87–90% less time than in v2.0.1 on two saved projects.

| Boot frames | v2.0.1 | v2.1.0 | Time saved |
| ---: | ---: | ---: | ---: |
| 30 | 5.72 s | 0.59 s | 89.6% |
| 6,702 | 7.09 s | 0.91 s | 87.2% |

Each time is the median of three runs on the same Windows PC, from submitting the project to receiving the verified build. Both portable versions produced identical `NANOV300.IMG` files for each project and identical `SNOWBOOT.BIN` files for the long animation. These times measure the editor only.

## Building from source

See [Building SNOWYDAY](BUILDING.md) to run the editor, verify firmware builds, or package the Windows installer.

Special Thanks to [NaniteCFW](https://github.com/maaraneasi/nanitecfw). Basic functions were implemented  with the help of Nanite.
