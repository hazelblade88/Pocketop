<p align="center"><img src="assets/logo.png" width="128" alt="Pocketop logo"></p>
<h1 align="center">Pocketop</h1>
<p align="center">Turn your Android phone into a desktop on your Windows PC.</p>

![Pocketop preview](assets/preview.png)
<img width="1917" height="1198" alt="image" src="https://github.com/user-attachments/assets/96469122-0184-4464-9b58-6babfefca920" />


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
- Internet connection for the first run
- Android phone with USB debugging on. Developed on an OPPO CPH2705 (Android 16).

## Setup
1. Download this project (**Code > Download ZIP**) and extract it.
2. Optional: put `PocketopCompanion.apk` (from Releases) next to `pocketop.py`.
3. Connect the phone and allow USB debugging.
4. Run `python pocketop.py`.

On the first run, Pocketop installs PySide6 and downloads [scrcpy](https://github.com/Genymobile/scrcpy) 5.1
(which includes ADB) from its official GitHub release. You don't need to download scrcpy yourself.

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
