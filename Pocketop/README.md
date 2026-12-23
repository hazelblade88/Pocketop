<p align="center"><img src="assets/logo.png" width="128" alt="Pocketop logo"></p>
<h1 align="center">Pocketop</h1>
<p align="center">Turn your Android phone into a desktop on your Windows PC.</p>

![Pocketop preview](assets/preview.png)
*Preview captured with a simulated phone.*

## Features
- Android apps in separate desktop windows, with snap, fill and saved layouts
- Frosted-glass dock, app drawer and quick settings
- Notifications, contacts, calls and SMS
- Phone toggles, volume and brightness
- Mirroring, screen recording, screenshots and audio on the PC
- USB or Wi-Fi, drag-and-drop file transfer, APK install
- Optional companion app for real app icons and the flashlight

## Requirements
- Windows PC with [Python 3](https://www.python.org/downloads/)
- [scrcpy](https://github.com/Genymobile/scrcpy) 5.1 for Windows
- Android phone with USB debugging on. Developed on an OPPO CPH2705 (Android 16).

## Setup
1. Download scrcpy and extract it.
2. Copy `pocketop.py` and the `assets` folder into the scrcpy folder.
3. Optional: put `PocketopCompanion.apk` (from Releases) in the same folder.
4. Connect the phone and allow USB debugging.
5. Run `python pocketop.py`. The first run needs an internet connection to install PySide6.

## Troubleshooting
**A title bar (back, minimise, close) covers the top of app windows.**
Turn off *Force desktop mode* and *Enable freeform windows* in Developer options, then restart the phone.

**Calls have no sound on the PC.** Call audio stays on the phone.

**Notifications or contacts are missing.** Android versions format this data differently.

## Privacy
Pocketop talks to your phone through ADB and collects no data. The search bars open Google and Claude in your browser.
Turn USB debugging off when you are not using it.

## Credits
Built on [scrcpy](https://github.com/Genymobile/scrcpy) by Genymobile. Not affiliated with Samsung DeX or any other desktop-mode app.

## License
[MIT](LICENSE)
