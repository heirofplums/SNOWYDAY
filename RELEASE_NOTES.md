# SNOWYDAY v2.1.1

- Improved **Gapless Playback** by preparing the next track earlier.
- Added gapless transitions between 16-bit stereo WAV and FLAC tracks with matching sample rates.
- Fixed an issue where MP3 files with multiple metadata tags could introduce additional silence.
- Prioritized audio playback while loading track information and lyrics.
- Improved recovery when the next track fails to load.

# SNOWYDAY v2.1.0

- Moved project loading, firmware checks and USB device detection to C.
- Fixed a firmware compilation crash on Windows PCs without AVX-512 support.
- Added a clearer error message for unsupported CPU instructions.
- Removed the Python requirement from the app and standard Windows builds.
- Reduced **Compile + Test** time by 87–90% in two test projects.
- Reduced memory use when loading long animations.
- Added a recovery copy for unreadable autosaves.
- Improved USB transfer verification and recovery.
- Fixed the knob label to show the assigned actions.

# SNOWYDAY v2.0.1

- Fixed the desktop and Start menu shortcuts to display **SNOWYDAY** after installation and updates.

# SNOWYDAY v2.0.0

- Rewrote the firmware engine in C.
- Reduced **Compile + Test** time by 43–46% in two test projects.
- Added **Wide Menus** to hide the left icon panel and show more text in scrolling menus.
- Added support for installing v2.0.0 alongside v1.2.0 with separate autosaves.

# SNOWYDAY v1.2.0

- Added **Shuffle** as an optional main menu with a customizable icon.
- Added **Home Menu** to choose which menu is selected at startup and when returning to the main menu.
- Added **Album Artists** and **Recent Albums** to Media Library.
- Added **Gapless Playback** and **Trim Silence** for supported audio formats.
- Added **Screensaver** with customizable animations and brightness settings.
- Added **Screen Softlock** to choose which controls remain active while the screen is off.
- Added **Power Saving** with configurable decoder clocks, idle sleep and wheel polling.
- Added **Auto Refresh** to rescan the selected music library after firmware updates and USB transfers.
- Added customizable Power Button actions for single presses, double presses and holds.
- Added **Shutdown Safeguard** and configurable shutdown button assignments.
- Added default SNOWYDAY boot, shutdown and screensaver animations.
- Improved media library refresh speed and startup performance.
- Improved button navigation and screen rotation compatibility.
- Improved multilingual support for newly added functions.
- Improved icon and animation editing.
- Fixed an issue where sequential playback could behave randomly after startup.
- Improved project saving, firmware generation and USB transfer.
- Additional UI improvements, bug fixes and system optimizations.

# SNOWYDAY v1.1.0

- Updated the firmware base to V3.0.0 with full SNOWYDAY feature integration.
- Improved file browsing with natural filename sorting and folders listed first.
- Improved FLAC decoding compatibility across different block sizes.
- Added **UAC Charging Mode** under Functions, allowing selection between System Settings and the USB DAC double-press shortcut.
- Added adaptive menu settings that automatically grey out unavailable options.
- Added back **Add to Favorite** as a configurable Playback-exclusive action.
- Improved firmware generation, validation and USB transfer.
- Additional system optimizations.
