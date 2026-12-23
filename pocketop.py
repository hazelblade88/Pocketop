"""Pocketop 2: your Android phone as a frosted-glass Windows desktop.
Put this file in the scrcpy folder (next to scrcpy.exe and adb.exe) and run:  python pocketop.py"""
import io
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
import zipfile

try:
    from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal, QObject
    from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QIcon, QImage, QKeySequence, QLinearGradient,
                               QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QShortcut)
    from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                                   QLineEdit, QMenu, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget)
except ImportError:
    print("Installing the interface library (one time, about 80 MB)...")
    if subprocess.run([sys.executable, "-m", "pip", "install", "PySide6-Essentials"]).returncode:
        input("Install failed. Check your internet, then run again. Press Enter.")
        sys.exit(1)
    os.execv(sys.executable, [sys.executable, f'"{__file__}"' if os.name == "nt" else __file__])

WIN = os.name == "nt"
HERE = os.path.dirname(os.path.abspath(__file__))
SCRCPY = os.path.join(HERE, "scrcpy.exe" if WIN else "scrcpy")
ADB = os.path.join(HERE, "adb.exe" if WIN else "adb")
CONFIG = os.path.join(HERE, "pocketop.json")
ICON_DIR = os.path.join(HERE, "pocketop_icons")
APK = os.path.join(HERE, "PocketopCompanion.apk")
COMPANION = "content://com.naveen.pocketop.companion"
SCRCPY_VERSION = "5.1"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

if WIN:
    import ctypes
    from ctypes import wintypes
    USER32 = ctypes.windll.user32
    USER32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    USER32.FindWindowW.restype = wintypes.HWND
    USER32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    USER32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    for fn in (USER32.ShowWindow,):
        fn.argtypes = [wintypes.HWND, ctypes.c_int]
    for fn in (USER32.SetForegroundWindow, USER32.IsIconic, USER32.IsZoomed):
        fn.argtypes = [wintypes.HWND]
    USER32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
else:
    USER32 = None

SHAPES = {"Phone": "480x880/210", "Wide": "1100x660/160"}
QUALITY = {"Smooth": ("6M", ["--video-codec-options=low-latency=1,priority=0"]),
           "Balanced": ("8M", []), "Sharp": ("14M", [])}
WALLPAPERS = {  # base gradient, then soft glows (x, y, radius, colour)
    "Aurora": (("#0b1026", "#14213d"), [(.2, .25, .5, "#4f46e5"), (.75, .7, .55, "#0ea5a4"), (.6, .15, .35, "#a855f7")]),
    "Bloom": (("#e9e6f2", "#cfc9e2"), [(.45, .85, .5, "#6d28d9"), (.72, .72, .38, "#db2777"), (.25, .95, .34, "#60a5fa"),
                                       (.9, .2, .35, "#c4b5fd")]),
    "Sunset": (("#201240", "#5b1a46"), [(.2, .8, .55, "#f97316"), (.8, .6, .45, "#e11d48"), (.55, .2, .4, "#7c3aed")]),
    "Forest": (("#06181a", "#0c2f27"), [(.25, .7, .5, "#16a34a"), (.8, .3, .45, "#0891b2"), (.65, .9, .35, "#84cc16")]),
}
COLORS = ["#3b82f6", "#10b981", "#f43f5e", "#8b5cf6", "#f59e0b", "#06b6d4", "#ec4899", "#6366f1", "#14b8a6"]
TOGGLES = {  # name: (setting to read, turn on, turn off)
    "Wi-Fi": ("global wifi_on", "svc wifi enable", "svc wifi disable"),
    "Bluetooth": ("global bluetooth_on", "svc bluetooth enable", "svc bluetooth disable"),
    "Mobile data": ("global mobile_data", "svc data enable", "svc data disable"),
    "Silent (DND)": ("global zen_mode", "cmd notification set_dnd priority", "cmd notification set_dnd off"),
    "Airplane": ("global airplane_mode_on", "cmd connectivity airplane-mode enable",
                 "cmd connectivity airplane-mode disable"),
    "Rotate": ("system accelerometer_rotation", "settings put system accelerometer_rotation 1",
               "settings put system accelerometer_rotation 0"),
    "Location": ("secure location_mode", "cmd location set-location-enabled true",
                 "cmd location set-location-enabled false"),
}
DISPLAY_LINE = re.compile(r"New display: .*\(id=(\d+)\)")
APP_LINE = re.compile(r"^\s*([*-])\s+(.+?)\s+([A-Za-z]\w*(?:\.\w+)+)\s*$")
MAIN, LAUNCHER = "android.intent.action.MAIN", "android.intent.category.LAUNCHER"

settings = {"pins": [], "shape": "Phone", "quality": "Balanced", "wallpaper": "Bloom", "layouts": {}, "audio": True}
state = {"apps": [], "windows": {}, "filled": {}, "toggles": {}, "battery": "--", "model": "No phone",
         "music": ("", "", False), "call": 0, "number": "", "notes": [], "contacts": [], "serial": None,
         "audio": None, "record": None, "torch": False, "volume": (0, 15), "brightness": 100, "opened": 0}


def load_settings():
    try:
        with open(CONFIG, encoding="utf-8") as file:
            settings.update(json.load(file))
    except (OSError, ValueError):
        pass


def save_settings():
    try:
        with open(CONFIG, "w", encoding="utf-8") as file:
            json.dump(settings, file)
    except OSError:
        pass


# ================= phone engine =================
def run(command, timeout=60):
    try:
        result = subprocess.run(command, cwd=HERE, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout, creationflags=NO_WINDOW)
        return result.stdout + result.stderr
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"error: {error}"


def spawn(options):
    return subprocess.Popen([SCRCPY, *options], cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)


def devices():
    rows = (line.split() for line in run([ADB, "devices"]).splitlines())
    return [r[0] for r in rows if len(r) == 2 and r[1] == "device"]


def serial():
    found = devices()
    if state["serial"] not in found:
        state["serial"] = ([d for d in found if ":" in d] or found or [None])[0]
    return state["serial"]


def adb(*args, timeout=60):
    device = serial()
    return run([ADB, "-s", device, *args], timeout) if device else "error: no phone"


def shell(command, timeout=60):
    return adb("shell", command, timeout=timeout)


def background(work, *args):
    threading.Thread(target=work, args=args, daemon=True).start()


class Bridge(QObject):
    job = Signal(object)


bridge = None


def ui(work):
    """Run something on the interface thread."""
    bridge.job.emit(work)


def say(text):
    if text:
        ui(lambda: desk.toast(text))


def refresh_toggles():
    keys = [v[0] for v in TOGGLES.values()] + ["system screen_brightness"]
    lines = [l.strip() for l in shell("; ".join(f"settings get {k}" for k in keys)).splitlines()]
    if len(lines) >= len(keys):
        for name, value in zip(TOGGLES, lines):
            state["toggles"][name] = value not in ("0", "null", "")
        if lines[len(TOGGLES)].isdigit():
            state["brightness"] = int(lines[len(TOGGLES)])
    volume = re.search(r"volume is (\d+) in range \[\d+\.\.(\d+)\]", shell("cmd media_session volume --stream 3 --get"))
    if volume:
        state["volume"] = (int(volume.group(1)), int(volume.group(2)))


def parse_notifications(text):
    found, seen = [], set()
    for chunk in text.split("NotificationRecord(")[1:]:
        package = re.search(r"pkg=(\S+)", chunk)
        flags = re.search(r"flags=0x([0-9a-f]+)", chunk)
        flags = int(flags.group(1), 16) if flags else 0
        if not package or flags & 0x2 or flags & 0x200:        # ongoing, or a group summary
            continue

        def extra(name):
            match = re.search(rf"android\.{name}=([^\n]*)", chunk)
            value = match.group(1).strip() if match else ""
            wrapped = re.match(r"^(?:Spannable)?(?:String|SpannableString|SpannedString)\s*\((.*)\)$", value)
            value = wrapped.group(1).strip() if wrapped else value
            return "" if value == "null" else value
        title, body = extra("title"), extra("bigText") or extra("text")
        key = re.search(r"key=([^\s:]+)", chunk)
        identity = key.group(1) if key else package.group(1) + title + body
        if (title or body) and identity not in seen:
            seen.add(identity)
            found.append({"package": package.group(1), "title": title, "text": body, "key": identity})
    return found


def parse_contacts(text):
    people = set()
    for line in text.splitlines():
        match = re.match(r"Row: \d+ display_name=(.*), data1=(.*)$", line.strip())
        if match:
            people.add((match.group(1).strip(), match.group(2).strip()))
    return sorted(people, key=lambda p: p[0].lower())


def fetch_notifications():
    return parse_notifications(shell("dumpsys notification --noredact", timeout=30))


def app_name(package):
    return next((a[1] for a in state["apps"] if a[2] == package), package.split(".")[-1].title())


def load_apps():
    device = serial()
    if not device:
        return say("No phone found. Check the cable and USB debugging.")
    say("Loading apps...")
    found = []
    for line in run([SCRCPY, "-s", device, "--list-apps"], timeout=90).splitlines():
        match = APP_LINE.match(line)
        if match:
            found.append((match.group(1) == "*", match.group(2), match.group(3)))
    state["apps"] = sorted(found, key=lambda a: a[1].lower())
    model = shell("getprop ro.product.model").strip()
    state["model"] = model if model and "error" not in model else "Phone"
    say(f"{len(found)} apps ready" if found else "Could not load apps")
    ui(desk.rebuild)
    if settings["audio"]:
        start_audio()
    load_icons()


def has_companion():
    return "com.naveen.pocketop" in shell("pm list packages com.naveen.pocketop")


def load_icons():
    """Real app icons come from the companion app, if it is installed."""
    device = serial()
    if not device or not has_companion():
        return
    try:
        data = subprocess.run([ADB, "-s", device, "exec-out", "content", "read", "--uri", COMPANION + "/icons"],
                              capture_output=True, timeout=90, creationflags=NO_WINDOW).stdout
        os.makedirs(ICON_DIR, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            for name in bundle.namelist():
                if re.fullmatch(r"[\w.]+\.png", name):
                    with open(os.path.join(ICON_DIR, name), "wb") as file:
                        file.write(bundle.read(name))
        ui(desk.rebuild)
    except (OSError, zipfile.BadZipFile, subprocess.TimeoutExpired):
        say("The companion app did not send icons")


def install_companion():
    if not os.path.isfile(APK):
        return say("Put PocketopCompanion.apk next to pocketop.py first")
    say("Installing the companion app. Check your phone for a prompt.")
    if "Success" not in adb("install", "-r", APK, timeout=300):
        return say("Install failed. Allow 'Install via USB' on the phone and try again.")
    say("Companion installed")
    load_icons()


def torch():
    if not has_companion():
        return say("Flashlight needs the companion app (Quick settings > Install companion)")
    want = not state["torch"]
    out = shell(f"content call --uri {COMPANION} --method torch --arg {'on' if want else 'off'}")
    if "ok=true" in out:
        state["torch"] = want
        ui(desk.refresh)
    else:
        say("The flashlight did not respond. Open the companion app once, then retry.")


def start_audio():
    process = state["audio"]
    device = serial()
    if device and not (process and process.poll() is None):
        try:
            state["audio"] = process = spawn(["-s", device, "--no-video", "--no-window"])
            for _ in process.stdout:
                pass
        except OSError as error:
            say(str(error))


def toggle_audio():
    settings["audio"] = not settings["audio"]
    save_settings()
    if settings["audio"]:
        background(start_audio)
    elif state["audio"]:
        state["audio"].terminate()
    desk.refresh()


def poll_phone():
    count, known, last_call = 0, None, 0
    while True:
        if serial():
            if count % 6 == 0:
                match = re.search(r"level: (\d+)", shell("dumpsys battery"))
                if match:
                    state["battery"] = match.group(1)
                refresh_toggles()
            out = shell("dumpsys media_session", timeout=20)
            match = re.search(r"metadata: size=\d+, description=([^\n]+)", out)
            parts = [p.strip() for p in match.group(1).split(",")] if match else []
            clean = lambda i: parts[i] if len(parts) > i and parts[i] != "null" else ""
            state["music"] = (clean(0), clean(1), bool(re.search(r"state=PlaybackState \{state=(3|PLAYING)", out)))
            out = shell("dumpsys telephony.registry", timeout=20)
            calls = [int(x) for x in re.findall(r"mCallState=(\d)", out)]
            state["call"] = max(calls) if calls else 0
            number = re.search(r"mCallIncomingNumber=(\S+)", out)
            state["number"] = number.group(1) if number and number.group(1) != "null" else ""
            if state["call"] == 1 and last_call != 1:
                say("Incoming call " + state["number"])
                ui(lambda: desk.open_panel("phone", keep=True))
            last_call = state["call"]
            if count % 2 == 0:
                notes = fetch_notifications()
                if known is not None:
                    for n in notes:
                        if n["key"] not in known:
                            say(f"{app_name(n['package'])}: {n['title'] or n['text']}"[:90])
                known, state["notes"] = {n["key"] for n in notes}, notes
            ui(desk.refresh)
        count += 1
        time.sleep(5)


# ---------- app windows ----------
def title_of(name):
    return f"{name} (phone)"


def handle_of(name):
    return USER32.FindWindowW(None, title_of(name)) if USER32 else None


def focus_window(name):
    handle = handle_of(name)
    if handle:
        USER32.ShowWindow(handle, 9)
        USER32.SetForegroundWindow(handle)


def window_rect(handle):
    rect = wintypes.RECT()
    USER32.GetWindowRect(handle, ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def move_window(handle, x, y, w, h):
    USER32.SetWindowPos(handle, None, int(x), int(y), int(w), int(h), 0x0014)


def screen_room():
    """Screen width, and the height above the dock, in real pixels."""
    return USER32.GetSystemMetrics(0), USER32.GetSystemMetrics(1) - int(96 * desk.devicePixelRatioF())


def own_window(name, step, rect=None):
    if not USER32:
        return
    for _ in range(80):
        handle = handle_of(name)
        if handle:
            USER32.SetWindowLongPtrW(handle, -8, state["hwnd"])   # stay above the desktop
            time.sleep(0.3)
            if rect:
                return move_window(handle, *rect)
            _, _, w, h = window_rect(handle)
            screen_w, room = screen_room()
            if h > room:
                w, h = int(w * room / h), room
            x = min(max(0, (screen_w - w) // 2 + step * 30), max(0, screen_w - w))
            y = min(max(0, (room - h) // 2 + step * 30), max(0, room - h))
            return move_window(handle, x, y, w, h)
        time.sleep(0.25)


def guard_windows():
    """Keep app windows off the dock. Maximise fills the space above it; press again to restore."""
    for name in list(state["windows"]):
        handle = handle_of(name)
        if not handle or USER32.IsIconic(handle):
            continue
        screen_w, room = screen_room()
        if USER32.IsZoomed(handle):
            USER32.ShowWindow(handle, 9)
            small = state["filled"].pop(name, None)
            if small:
                move_window(handle, *small)
            else:
                state["filled"][name] = window_rect(handle)
                move_window(handle, 0, 0, screen_w, room)
            continue
        x, y, w, h = window_rect(handle)
        if y + h > room + 2:
            move_window(handle, x, max(0, room - min(h, room)), w, min(h, room))


def snap(name, where):
    handle = handle_of(name)
    if not handle:
        return
    USER32.ShowWindow(handle, 9)
    screen_w, room = screen_room()
    _, _, w, h = window_rect(handle)
    move_window(handle, *{"left": (0, 0, screen_w // 2, room), "right": (screen_w // 2, 0, screen_w // 2, room),
                          "full": (0, 0, screen_w, room),
                          "center": ((screen_w - w) // 2, max(0, (room - h) // 2), w, min(h, room))}[where])


def launch(device, package, display, intent=None):
    base = [ADB, "-s", device, "shell", "am", "start", "--display", display]
    targets = [intent] if intent else []
    if not intent:
        for query in ("query-activities", "resolve-activity"):
            out = run([ADB, "-s", device, "shell", "cmd", "package", query, "--brief",
                       "-a", MAIN, "-c", LAUNCHER, package])
            found = [l.strip() for l in out.splitlines() if re.fullmatch(r"[\w.$]+/[\w.$]+", l.strip())]
            if found:
                targets = [["-a", MAIN, "-c", LAUNCHER, "-n", f"'{c}'"] for c in found[:3]]
                break
    problem = "it has no launch screen"
    for target in targets:
        for mode in (["--windowingMode", "1"], []):
            out = run(base + mode + target)
            error = next((l.strip() for l in out.splitlines() if re.search(r"Error|Exception|Unknown", l)), "")
            if not error:
                return
            problem = error
    say(f"Could not open the app: {problem}"[:95])


def open_app(name, package, intent=None, rect=None):
    desk.close_panels()
    if name in state["windows"]:
        return focus_window(name)
    state["windows"][name] = None
    step, size = state["opened"] % 6, SHAPES[settings["shape"]]
    state["opened"] += 1
    rate, extra = QUALITY[settings["quality"]]
    desk.toast(f"Opening {name}...")
    desk.refresh()

    def work():
        error = ""
        try:
            device = serial()
            if not device:
                error = "No phone found"
                return
            process = spawn(["-s", device, f"--new-display={size}", "--flex-display", "--keep-active",
                             "--no-vd-system-decorations", "--no-audio", f"--video-bit-rate={rate}",
                             "--max-fps=60", *extra, f"--window-title={title_of(name)}"])
            state["windows"][name] = process
            background(own_window, name, step, rect)
            for line in process.stdout:
                print(line, end="")
                shown = DISPLAY_LINE.search(line)
                if shown:
                    background(launch, device, package, shown.group(1), intent)
                if "ERROR" in line:
                    error = line.strip()
            process.wait()
        except OSError as problem:
            error = str(problem)
        finally:
            state["windows"].pop(name, None)
            ui(desk.refresh)
            say(error)
    background(work)


def close_app(name):
    process = state["windows"].get(name)
    if process:
        process.terminate()


def mirror():
    def work():
        device = serial()
        if not device:
            return say("No phone found")
        spawn(["-s", device, "--no-audio", "--window-title=Phone mirror"]).communicate()
    background(work)


def record():
    process = state["record"]
    if process and process.poll() is None:
        process.terminate()
        state["record"] = None
        say("Recording saved in Videos\\Pocketop")
    else:
        device = serial()
        if not device:
            return say("No phone found")
        folder = os.path.join(os.path.expanduser("~"), "Videos", "Pocketop")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, time.strftime("phone-%Y%m%d-%H%M%S.mkv"))
        state["record"] = subprocess.Popen(
            [SCRCPY, "-s", device, "--no-window", "--no-playback", f"--record={path}"],
            cwd=HERE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        say("Recording the phone screen. Press Record again to stop.")
    desk.refresh()


def screenshot():
    folder = os.path.join(os.path.expanduser("~"), "Pictures", "Pocketop")
    os.makedirs(folder, exist_ok=True)
    device = serial()
    if not device:
        return say("No phone found")
    path = os.path.join(folder, time.strftime("phone-%Y%m%d-%H%M%S.png"))
    with open(path, "wb") as file:
        subprocess.run([ADB, "-s", device, "exec-out", "screencap", "-p"], stdout=file, timeout=30,
                       creationflags=NO_WINDOW)
    say("Screenshot saved in Pictures\\Pocketop")


def toggle(name):
    _, on, off = TOGGLES[name]
    now = state["toggles"].get(name)
    state["toggles"][name] = not now
    desk.refresh()

    def work():
        shell(off if now else on)
        time.sleep(1.5)
        refresh_toggles()
        ui(desk.refresh)
    background(work)


def media(code):
    background(shell, f"input keyevent {code}")


def send_files(paths):
    def work():
        sent = sum("pushed" in adb("push", p, "/sdcard/Download/", timeout=900) for p in paths)
        say(f"Sent {sent} of {len(paths)} file(s) to the phone's Download folder")
    if paths:
        background(work)


def clean_number(text):
    return re.sub(r"[^\d+*#]", "", text)


def place_call(number):
    number = clean_number(number)
    if not number:
        return say("Type a number or pick a contact first")

    def work():
        target = "-d tel:" + urllib.parse.quote(number, safe="+")
        if re.search(r"error|Error|Exception|Permission", shell(f"am start -a android.intent.action.CALL {target}")):
            shell(f"am start -a android.intent.action.DIAL {target}")
            say("Opened the dialer on your phone. Press call there.")
    background(work)


def compose(number, body):
    number = clean_number(number)
    if not number:
        return say("Type a number or pick a contact first")
    quoted = "'" + body.replace("'", "'\\''") + "'"
    open_app(f"Message {number[-10:]}", "sms", intent=[
        "-a", "android.intent.action.SENDTO", "-d", "sms:" + urllib.parse.quote(number, safe="+"),
        "--es", "sms_body", quoted, "--ez", "exit_on_sent", "true"])


def go_wireless():
    def work():
        usb = [d for d in devices() if ":" not in d]
        if not usb:
            return say("Connect the USB cable first, or use Pair over Wi-Fi")
        address = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", run([ADB, "-s", usb[0], "shell", "ip -f inet addr show wlan0"]))
        if not address:
            return say("Turn on Wi-Fi on the phone first")
        run([ADB, "-s", usb[0], "tcpip", "5555"])
        time.sleep(3)
        result = run([ADB, "connect", f"{address.group(1)}:5555"])
        state["serial"] = None
        say("Wireless ready. You can unplug." if "connected to" in result else result.strip()[-80:])
    background(work)


def pair_wifi():
    """Android 11+ wireless debugging: pair once with the 6-digit code, then connect."""
    def ask(label):
        text, ok = QInputDialog.getText(desk, "Pair over Wi-Fi", label)
        return text.strip() if ok else ""
    desk.close_panels()
    address = ask("Phone: Wireless debugging > Pair with code.\nType the IP address:port shown there")
    code = address and ask("Type the 6-digit pairing code")
    connect = code and ask("Now the IP address:port on the main Wireless debugging screen")
    if connect:
        def work():
            if "Successfully paired" not in run([ADB, "pair", address, code]):
                return say("Pairing failed. Get a new code and try again.")
            result = run([ADB, "connect", connect])
            state["serial"] = None
            say("Connected over Wi-Fi" if "connected to" in result else result.strip()[-80:])
        background(work)


def switch_device(step):
    def work():
        found = devices()
        if len(found) < 2:
            return say("Only one phone is connected")
        current = found.index(state["serial"]) if state["serial"] in found else 0
        for process in [*state["windows"].values(), state["audio"]]:
            if process:
                process.terminate()
        state.update(serial=found[(current + step) % len(found)], apps=[], notes=[], contacts=[])
        time.sleep(1)
        load_apps()
    background(work)


# ================= glass interface =================
def color_of(package):
    return QColor(COLORS[sum(map(ord, package)) % len(COLORS)])


def font(size, bold=False):
    f = QFont("Segoe UI Variable Text" if WIN else "DejaVu Sans")
    f.setPixelSize(size)
    f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    return f


def paint_icon(p, kind, c, size, color):
    """Small line icons drawn by hand, so no image files are needed."""
    p.save()
    p.translate(c)
    p.scale(size / 24, size / 24)
    pen = QPen(color, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    line = lambda *v: p.drawLine(QPointF(v[0], v[1]), QPointF(v[2], v[3]))

    def poly(points, fill=False):
        path = QPainterPath(QPointF(*points[0]))
        for point in points[1:]:
            path.lineTo(QPointF(*point))
        p.fillPath(path, color) if fill else p.drawPath(path)
    if kind == "Wi-Fi":
        for r in (4, 8, 12):
            p.drawArc(QRectF(-r, 6 - r, 2 * r, 2 * r), 45 * 16, 90 * 16)
    elif kind == "Bluetooth":
        poly([(-5, -5), (5, 5), (0, 10), (0, -10), (5, -5), (-5, 5)])
    elif kind == "Mobile data":
        for i, h in enumerate((5, 10, 15, 20)):
            line(-9 + i * 6, 10, -9 + i * 6, 10 - h)
    elif kind == "Silent (DND)":
        p.drawEllipse(QPointF(0, 0), 9, 9)
        line(-5, 0, 5, 0)
    elif kind == "Airplane":
        poly([(0, -11), (2, -3), (11, 2), (11, 4), (2, 1), (1, 7), (4, 10), (-4, 10), (-1, 7), (-2, 1), (-11, 4),
              (-11, 2), (-2, -3), (0, -11)], True)
    elif kind in ("Rotate", "refresh"):
        p.drawArc(QRectF(-9, -9, 18, 18), 50 * 16, 280 * 16)
        poly([(4, -11), (7, -6), (1, -5)])
    elif kind == "Location":
        p.drawEllipse(QPointF(0, -3), 7, 7)
        poly([(-6, 1), (0, 10), (6, 1)])
        p.drawEllipse(QPointF(0, -3), 2, 2)
    elif kind == "Flashlight":
        poly([(-6, -10), (6, -10), (6, -6), (3, -2), (3, 10), (-3, 10), (-3, -2), (-6, -6), (-6, -10)])
        line(0, 2, 0, 4)
    elif kind in ("Mirror", "Screen"):
        p.drawRoundedRect(QRectF(-11, -8, 22, 15), 2, 2)
        line(-5, 11, 5, 11)
    elif kind == "Record":
        p.drawEllipse(QPointF(0, 0), 10, 10)
        p.setBrush(color)
        p.drawEllipse(QPointF(0, 0), 4, 4)
    elif kind == "Screenshot":
        for sx in (-1, 1):
            for sy in (-1, 1):
                poly([(sx * 10, sy * 5), (sx * 10, sy * 10), (sx * 5, sy * 10)])
        p.drawEllipse(QPointF(0, 0), 3, 3)
    elif kind == "Audio":
        poly([(-10, -4), (-5, -4), (1, -9), (1, 9), (-5, 4), (-10, 4), (-10, -4)])
        p.drawArc(QRectF(-4, -7, 14, 14), -50 * 16, 100 * 16)
    elif kind == "grid":
        for x in (-8, 2):
            for y in (-8, 2):
                p.drawRoundedRect(QRectF(x, y, 6, 6), 1.5, 1.5)
    elif kind == "gear":
        for i, x in enumerate((-4, 4, -2)):
            y = -7 + i * 7
            line(-10, y, 10, y)
            p.setBrush(color)
            p.drawEllipse(QPointF(x, y), 2.5, 2.5)
    elif kind == "bell":
        p.drawArc(QRectF(-7, -9, 14, 14), 0, 180 * 16)
        poly([(-7, -2), (-7, 4), (-10, 7), (10, 7), (7, 4), (7, -2)])
        line(-2, 10, 2, 10)
    elif kind == "power":
        p.drawArc(QRectF(-9, -8, 18, 18), 120 * 16, 300 * 16)
        line(0, -11, 0, 0)
    elif kind == "link":
        poly([(-10, -4), (8, -4), (3, -9)])
        poly([(10, 4), (-8, 4), (-3, 9)])
    elif kind == "full":
        for sx in (-1, 1):
            for sy in (-1, 1):
                poly([(sx * 9, sy * 4), (sx * 9, sy * 9), (sx * 4, sy * 9)])
    elif kind == "play":
        poly([(-5, -8), (8, 0), (-5, 8)], True)
    elif kind == "pause":
        p.fillRect(QRectF(-6, -8, 4, 16), color)
        p.fillRect(QRectF(2, -8, 4, 16), color)
    elif kind in ("next", "prev"):
        if kind == "prev":
            p.scale(-1, 1)
        poly([(-7, -7), (3, 0), (-7, 7)], True)
        line(7, -7, 7, 7)
    elif kind in ("left", "right"):
        d = 1 if kind == "left" else -1
        poly([(4 * d, -7), (-4 * d, 0), (4 * d, 7)])
    elif kind == "phone":
        path = QPainterPath(QPointF(-8, -9))
        path.cubicTo(-12, 2, -2, 12, 9, 8)
        path.lineTo(9, 4)
        path.lineTo(4, 2)
        path.lineTo(1, 5)
        path.lineTo(-5, -1)
        path.lineTo(-2, -4)
        path.lineTo(-4, -9)
        path.closeSubpath()
        p.drawPath(path)
    p.restore()


def app_pixmap(name, package, size, ratio):
    """The real icon if the companion sent it, otherwise a coloured letter tile."""
    pixmap = QPixmap(int(size * ratio), int(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    real = QImage(os.path.join(ICON_DIR, package + ".png"))
    if not real.isNull():
        p.drawImage(QRectF(0, 0, size, size), real)
    else:
        gradient = QLinearGradient(0, 0, size, size)
        gradient.setColorAt(0, color_of(package).lighter(125))
        gradient.setColorAt(1, color_of(package))
        p.setPen(Qt.NoPen)
        p.setBrush(gradient)
        p.drawRoundedRect(QRectF(0, 0, size, size), size * .28, size * .28)
        p.setPen(Qt.white)
        p.setFont(font(int(size * .42), True))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, name[:1].upper())
    p.end()
    return pixmap


class Glass(QWidget):
    """A frosted panel: the blurred wallpaper behind it, a dark tint and a thin light edge."""
    def __init__(self, parent=None, radius=22, tint=118, floating=False):
        super().__init__(parent)
        self.radius, self.tint = radius, tint
        if floating:     # its own window, so it shows above the app windows
            self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
            self.setAttribute(Qt.WA_TranslucentBackground)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        path = QPainterPath()
        path.addRoundedRect(area, self.radius, self.radius)
        p.setClipPath(path)
        offset = desk.mapFromGlobal(self.mapToGlobal(QPoint(0, 0)))
        if desk.blurred:
            p.drawPixmap(QRectF(-offset.x(), -offset.y(), desk.width(), desk.height()), desk.blurred,
                         QRectF(desk.blurred.rect()))
        p.fillPath(path, QColor(18, 20, 34, self.tint))
        sheen = QLinearGradient(0, 0, 0, self.height())
        sheen.setColorAt(0, QColor(255, 255, 255, 34))
        sheen.setColorAt(.5, QColor(255, 255, 255, 6))
        p.fillPath(path, sheen)
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 52), 1))
        p.drawPath(path)


class Button(QWidget):
    """Round icon button with an optional caption, lit state and red badge."""
    def __init__(self, icon, action, size=44, tip="", caption="", lit=None, badge=None, plain=False):
        super().__init__()
        self.icon, self.action, self.size_, self.caption = icon, action, size, caption
        self.lit, self.badge, self.plain, self.over = lit, badge, plain, False
        self.setFixedSize(max(size, 82 if caption else size), size + (22 if caption else 0))
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)

    def enterEvent(self, _):
        self.over = True
        self.update()

    def leaveEvent(self, _):
        self.over = False
        self.update()

    def mouseReleaseEvent(self, event):
        if self.rect().contains(event.position().toPoint()):
            self.action()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = bool(self.lit and self.lit())
        circle = QRectF((self.width() - self.size_) / 2, 0, self.size_, self.size_).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        alpha = 235 if on else (56 if self.over else (0 if self.plain else 30))
        p.setBrush(QColor(255, 255, 255, alpha))
        p.drawEllipse(circle)
        paint_icon(p, self.icon() if callable(self.icon) else self.icon, circle.center(), self.size_ * .46,
                   QColor("#111827") if on else QColor("white"))
        if self.caption:
            p.setPen(QColor(255, 255, 255, 220))
            p.setFont(font(11))
            p.drawText(QRect(0, self.size_ + 4, self.width(), 18), Qt.AlignCenter, self.caption)
        count = self.badge() if self.badge else 0
        if count:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#ef4444"))
            p.drawEllipse(QRectF(self.width() - 19, 0, 18, 18))
            p.setPen(Qt.white)
            p.setFont(font(10, True))
            p.drawText(QRect(self.width() - 19, 0, 18, 18), Qt.AlignCenter, str(min(count, 99)))


class AppTile(QWidget):
    def __init__(self, name, package, size=56, label=True, dot=False, right=None):
        super().__init__()
        self.name, self.package, self.size_, self.label, self.dot = name, package, size, label, dot
        self.right, self.over = right, False
        self.setFixedSize(*((96, size + 40) if label else (size + 10, size + 12)))
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(name)

    def enterEvent(self, _):
        self.over = True
        self.update()

    def leaveEvent(self, _):
        self.over = False
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.RightButton:
            if self.right:
                self.right()
        elif self.dot:
            focus_window(self.name)
        else:
            open_app(self.name, self.package)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.over:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 36))
            p.drawRoundedRect(QRectF(self.rect()), 16, 16)
        x = (self.width() - self.size_) // 2
        p.drawPixmap(x, 4, app_pixmap(self.name, self.package, self.size_, self.devicePixelRatioF()))
        if self.label:
            text = self.name if len(self.name) <= 13 else self.name[:12] + "…"
            where = QRect(0, self.size_ + 12, self.width(), 18)
            p.setFont(font(12))
            p.setPen(QColor(0, 0, 0, 160))
            p.drawText(where.translated(1, 1), Qt.AlignCenter, text)
            p.setPen(Qt.white)
            p.drawText(where, Qt.AlignCenter, text)
        if self.dot:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#7dd3fc"))
            p.drawRoundedRect(QRectF(self.width() / 2 - 8, self.height() - 5, 16, 4), 2, 2)


class Clock(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(190, 190)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(95, 95)
        face = QRadialGradient(0, -30, 130)
        face.setColorAt(0, QColor(45, 52, 84, 235))
        face.setColorAt(1, QColor(8, 10, 22, 245))
        p.setPen(QPen(QColor(255, 255, 255, 60), 2))
        p.setBrush(face)
        p.drawEllipse(QPointF(0, 0), 90, 90)
        for i in range(60):
            p.setPen(QPen(QColor(255, 255, 255, 220 if i % 5 == 0 else 60), 3 if i % 15 == 0 else 1))
            p.drawLine(QPointF(0, -82), QPointF(0, -72 if i % 15 == 0 else -77))
            p.rotate(6)
        now = time.localtime()
        for angle, length, width, color in (((now.tm_hour % 12 + now.tm_min / 60) * 30, 46, 5, "#ffffff"),
                                            ((now.tm_min + now.tm_sec / 60) * 6, 66, 3, "#ffffff"),
                                            (now.tm_sec * 6, 72, 1.5, "#60a5fa")):
            p.save()
            p.rotate(angle)
            p.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(0, 10), QPointF(0, -length))
            p.restore()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#60a5fa"))
        p.drawEllipse(QPointF(0, 0), 5, 5)


def label(text="", size=13, bold=False, muted=False):
    widget = QLabel(text)
    widget.setFont(font(size, bold))
    widget.setStyleSheet(f"color: rgba(255,255,255,{160 if muted else 245}); background: transparent;")
    return widget


def text_button(text, action, accent=""):
    widget = QPushButton(text)
    widget.setFont(font(12, True))
    widget.setCursor(Qt.PointingHandCursor)
    widget.setFocusPolicy(Qt.NoFocus)
    widget.setStyleSheet(f"QPushButton{{color:white;background:{accent or 'rgba(255,255,255,30)'};border:none;"
                         "border-radius:13px;padding:9px 12px;}QPushButton:hover{background:rgba(255,255,255,70);}")
    widget.clicked.connect(lambda _=False: action())
    return widget


FIELD = ("QLineEdit{color:white;background:rgba(255,255,255,28);border:1px solid rgba(255,255,255,40);"
         "border-radius:14px;padding:9px 14px;}QLineEdit:focus{border-color:#93c5fd;}")


def field(hint, submit=None):
    widget = QLineEdit()
    widget.setPlaceholderText(hint)
    widget.setFont(font(13))
    widget.setStyleSheet(FIELD)
    if submit:
        widget.returnPressed.connect(lambda: submit(widget.text().strip()))
    return widget


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


def scroller():
    area, body = QScrollArea(), QWidget()
    area.setWidgetResizable(True)
    area.setWidget(body)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setStyleSheet("QScrollArea{border:none;background:transparent;} QScrollBar:vertical{width:6px;background:transparent;}"
                       "QScrollBar::handle{background:rgba(255,255,255,80);border-radius:3px;}"
                       "QScrollBar::add-line,QScrollBar::sub-line{height:0;}")
    area.viewport().setStyleSheet("background:transparent;")
    body.setStyleSheet("background:transparent;")
    return area, body


class Drawer(Glass):
    def __init__(self):
        super().__init__(desk, 28, 140, floating=True)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 22, 24, 18)
        self.search = field("Search apps", self.first)
        self.search.textChanged.connect(lambda _: self.fill())
        box.addWidget(self.search)
        area, body = scroller()
        self.grid = QGridLayout(body)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        box.addWidget(area)
        box.addWidget(label("Right-click an app to pin or unpin it", 11, muted=True), alignment=Qt.AlignCenter)

    def matches(self):
        query = self.search.text().strip().lower()
        return [(a[1], a[2]) for a in state["apps"] if query in a[1].lower()]

    def first(self, _):
        found = self.matches()
        if found:
            open_app(*found[0])

    def fill(self):
        clear_layout(self.grid)
        columns, row = max(1, (self.width() - 60) // 102), 0
        groups = [("All apps", self.matches())]
        if settings["pins"] and not self.search.text():
            groups.insert(0, ("Pinned", [tuple(p) for p in settings["pins"]]))
        for title, items in groups:
            self.grid.addWidget(label(f"{title}  ({len(items)})", 12, True, True), row, 0, 1, columns)
            row += 1
            for i, (name, package) in enumerate(items):
                tile = AppTile(name, package, right=lambda n=name, pk=package: desk.toggle_pin(n, pk))
                self.grid.addWidget(tile, row + i // columns, i % columns)
            row += (len(items) + columns - 1) // columns


class Quick(Glass):
    def __init__(self):
        super().__init__(desk, 28, 135, floating=True)
        self.setFixedWidth(380)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 20, 20, 18)
        box.setSpacing(12)
        grid = QGridLayout()
        items = [(n, n, lambda n=n: toggle(n), lambda n=n: state["toggles"].get(n)) for n in TOGGLES]
        items += [("Flashlight", "Flashlight", lambda: background(torch), lambda: state["torch"]),
                  ("Audio", "PC audio", toggle_audio, lambda: settings["audio"]),
                  ("Mirror", "Mirror", mirror, None),
                  ("Record", "Record", record, lambda: state["record"] is not None),
                  ("Screenshot", "Screenshot", lambda: background(screenshot), None),
                  ("power", "Screen off", lambda: media(223), None),
                  ("Screen", "Screen on", lambda: media(224), None)]
        for i, (icon, caption, action, lit) in enumerate(items):
            caption = {"Silent (DND)": "Silent", "Mobile data": "Data"}.get(caption, caption)
            grid.addWidget(Button(icon, action, 48, caption=caption, lit=lit), i // 4, i % 4, Qt.AlignCenter)
        box.addLayout(grid)
        self.volume = self.slider(box, "Volume", self.set_volume)
        self.bright = self.slider(box, "Brightness", self.set_brightness)
        for title, key, options in (("Window", "shape", SHAPES), ("Quality", "quality", QUALITY),
                                    ("Wallpaper", "wallpaper", WALLPAPERS)):
            row = QHBoxLayout()
            row.addWidget(label(title, 11, muted=True), 1)
            for option in options:
                chip = text_button(option, lambda k=key, o=option: self.pick(k, o))
                chip.setProperty("choice", (key, option))
                row.addWidget(chip)
            box.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(text_button("My picture...", desk.choose_picture))
        row.addWidget(text_button("Install companion", lambda: background(install_companion)))
        box.addLayout(row)
        self.layouts = QHBoxLayout()
        box.addLayout(self.layouts)

    def slider(self, box, title, release):
        row = QHBoxLayout()
        row.addWidget(label(title, 12), 1)
        widget = QSlider(Qt.Horizontal)
        widget.setFixedWidth(240)
        widget.setStyleSheet("QSlider::groove:horizontal{height:10px;border-radius:5px;background:rgba(255,255,255,40);}"
                             "QSlider::sub-page:horizontal{border-radius:5px;background:white;}"
                             "QSlider::handle:horizontal{width:18px;margin:-4px 0;border-radius:9px;background:white;}")
        widget.sliderReleased.connect(lambda: release(widget.value()))
        row.addWidget(widget)
        box.addLayout(row)
        return widget

    def set_volume(self, value):
        state["volume"] = (value, state["volume"][1])
        background(shell, f"cmd media_session volume --stream 3 --set {value}")

    def set_brightness(self, value):
        state["brightness"] = value
        background(shell, "settings put system screen_brightness_mode 0; "
                          f"settings put system screen_brightness {value}")

    def pick(self, key, option):
        settings[key] = option
        save_settings()
        if key == "wallpaper":
            desk.make_wallpaper()
        self.fill()

    def fill(self):
        for chip in self.findChildren(QPushButton):
            choice = chip.property("choice")
            if choice:
                on = settings[choice[0]] == choice[1]
                chip.setStyleSheet(f"QPushButton{{color:{'#111827' if on else 'white'};border:none;border-radius:11px;"
                                   f"padding:7px 5px;background:rgba(255,255,255,{235 if on else 30});}}")
        for widget, value, top in ((self.volume, *state["volume"]), (self.bright, state["brightness"], 255)):
            if not widget.isSliderDown():
                widget.setRange(0 if widget is self.volume else 1, top)
                widget.setValue(value)
        clear_layout(self.layouts)
        for name in list(settings["layouts"])[:3]:
            chip = text_button(name[:8], lambda n=name: desk.open_layout(n))
            chip.setContextMenuPolicy(Qt.CustomContextMenu)
            chip.customContextMenuRequested.connect(lambda _, n=name: desk.delete_layout(n))
            chip.setToolTip("Right-click to delete")
            self.layouts.addWidget(chip)
        self.layouts.addWidget(text_button("+ Save layout", desk.save_layout))


class PhonePanel(Glass):
    def __init__(self):
        super().__init__(desk, 28, 140, floating=True)
        self.setFixedWidth(400)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 18, 18, 16)
        box.setSpacing(8)
        box.addWidget(label("Calls & messages", 14, True))
        self.number = field("Number or contact name")
        self.number.textEdited.connect(lambda _: self.suggest())
        box.addWidget(self.number)
        self.suggestions = QVBoxLayout()
        box.addLayout(self.suggestions)
        self.message = field("Message (optional)")
        box.addWidget(self.message)
        for buttons in ((("Call", lambda: place_call(self.number.text()), "#16a34a"),
                         ("Write message", lambda: compose(self.number.text(), self.message.text()), "#2563eb")),
                        (("Answer", lambda: media(5), ""), ("End / Decline", lambda: media(6), "#dc2626"))):
            row = QHBoxLayout()
            for text, action, color in buttons:
                row.addWidget(text_button(text, action, color))
            box.addLayout(row)
        self.status = label("", 11, muted=True)
        box.addWidget(self.status)
        box.addWidget(label("Notifications", 14, True))
        area, body = scroller()
        self.list = QVBoxLayout(body)
        self.list.setAlignment(Qt.AlignTop)
        box.addWidget(area, 1)
        self.shown = None

    def suggest(self):
        clear_layout(self.suggestions)
        query = self.number.text().strip().lower()
        if len(query) >= 2:
            for name, number in [c for c in state["contacts"] if query in c[0].lower() or query in c[1]][:4]:
                self.suggestions.addWidget(text_button(f"{name}   {number}",
                                                       lambda n=number: (self.number.setText(n), clear_layout(self.suggestions))))

    def fill(self):
        self.status.setText({1: f"Ringing {state['number']}", 2: "On a call"}.get(state["call"], "No call")
                            + "  ·  call audio stays on the phone")
        keys = [(n["key"], n["title"], n["text"]) for n in state["notes"]]
        if keys == self.shown:
            return
        self.shown = keys
        clear_layout(self.list)
        if not state["notes"]:
            self.list.addWidget(label("Nothing new", 12, muted=True))
        for note in state["notes"][:20]:
            name = app_name(note["package"])
            card = text_button(f"{name}  ·  {note['title']}\n{note['text'][:46]}".replace("&", "&&"),
                               lambda n=name, pk=note["package"]: open_app(n, pk))
            card.setStyleSheet(card.styleSheet() + "QPushButton{text-align:left;}")
            card.setIcon(QIcon(app_pixmap(name, note["package"], 36, self.devicePixelRatioF())))
            card.setIconSize(card.iconSize() * 2)
            self.list.addWidget(card)


class Desktop(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Pocketop")
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setAcceptDrops(True)
        self.wall = self.blurred = None
        self.pieces, self.panels, self.signature = [], {}, None
        self.toast_box = None

    def build(self):
        self.google = self.search_bar("Search Google", "https://www.google.com/search?q=")
        self.claude = self.search_bar("Ask Claude", "https://claude.ai/new?q=")
        self.clock = Clock(self)
        self.device = Glass(self, 24)
        row = QHBoxLayout(self.device)
        row.setContentsMargins(10, 8, 10, 8)
        row.addWidget(Button("left", lambda: switch_device(-1), 34, "Previous phone", plain=True))
        column = QVBoxLayout()
        column.setSpacing(0)
        self.model = label("", 13, True)
        self.stats = label("", 11, muted=True)
        column.addWidget(self.model)
        column.addWidget(self.stats)
        row.addLayout(column, 1)
        row.addWidget(Button("right", lambda: switch_device(1), 34, "Next phone", plain=True))

        self.music = Glass(self, 28)
        row = QHBoxLayout(self.music)
        row.setContentsMargins(16, 14, 16, 14)
        column = QVBoxLayout()
        self.track, self.artist = label("", 16, True), label("", 12, muted=True)
        column.addWidget(self.track)
        column.addWidget(self.artist)
        controls = QHBoxLayout()
        controls.addWidget(Button("prev", lambda: media(88), 38))
        controls.addWidget(Button(lambda: "pause" if state["music"][2] else "play", lambda: media(85), 46,
                                  lit=lambda: True))
        controls.addWidget(Button("next", lambda: media(87), 38))
        controls.addStretch()
        column.addLayout(controls)
        row.addLayout(column)

        self.tools = Glass(self, 20)
        row = QHBoxLayout(self.tools)
        row.setContentsMargins(10, 8, 10, 8)
        for icon, action, tip in (("refresh", lambda: background(load_apps), "Reload apps"),
                                  ("link", go_wireless, "USB to wireless"),
                                  ("Wi-Fi", pair_wifi, "Pair over Wi-Fi"),
                                  ("power", self.close, "Exit Pocketop")):
            row.addWidget(Button(icon, action, 40, tip, plain=True))

        self.dock = Glass(self, 22)
        self.dock_row = QHBoxLayout(self.dock)
        self.dock_row.setContentsMargins(10, 4, 10, 4)

        self.status = Glass(self, 20)
        row = QHBoxLayout(self.status)
        row.setContentsMargins(12, 8, 12, 8)
        self.battery = label("", 13, True)
        row.addWidget(self.battery)
        row.addWidget(Button("bell", lambda: self.open_panel("phone"), 40, "Calls and notifications",
                             badge=lambda: len(state["notes"]), plain=True))
        row.addWidget(Button("gear", lambda: self.open_panel("quick"), 40, "Quick settings", plain=True))
        self.time = label("", 13, True)
        self.time.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(self.time)
        row.addWidget(Button("full", self.toggle_full, 36, "Full screen (Ctrl+F)", plain=True))

        self.toast_box = Glass(self, 18, 170, floating=True)
        self.toast_box.setAttribute(Qt.WA_ShowWithoutActivating)
        row = QHBoxLayout(self.toast_box)
        self.toast_text = label("", 13)
        row.addWidget(self.toast_text)
        self.toast_timer = QTimer(singleShot=True, timeout=self.toast_box.hide)
        self.panels = {"drawer": Drawer(), "quick": Quick(), "phone": PhonePanel()}
        for keys, action in (("Ctrl+F", self.toggle_full), ("Esc", self.close_panels), ("Ctrl+Tab", self.cycle),
                             ("Ctrl+Alt+Left", lambda: switch_device(-1)), ("Ctrl+Alt+Right", lambda: switch_device(1)),
                             ("Ctrl+Alt+Down", self.showMinimized)):
            QShortcut(QKeySequence(keys), self, action)
        for panel in self.panels.values():
            QShortcut(QKeySequence("Esc"), panel, self.close_panels)

    def search_bar(self, hint, url):
        box = Glass(self, 27, 95)
        row = QHBoxLayout(box)
        row.setContentsMargins(8, 6, 8, 6)
        entry = QLineEdit()
        entry.setPlaceholderText(hint)
        entry.setFont(font(14))
        entry.setStyleSheet("color:white;background:transparent;border:none;padding:8px 12px;")

        def go():
            if entry.text().strip():
                webbrowser.open(url + urllib.parse.quote_plus(entry.text().strip()))
                entry.clear()
        entry.returnPressed.connect(go)
        row.addWidget(entry)
        return box

    # ---------- wallpaper ----------
    def make_wallpaper(self):
        w, h = max(1, self.width()), max(1, self.height())
        ratio = self.devicePixelRatioF()
        wall = QPixmap(int(w * ratio), int(h * ratio))
        wall.setDevicePixelRatio(ratio)
        p = QPainter(wall)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        picture = QImage(settings["wallpaper"]) if os.path.isfile(settings["wallpaper"]) else QImage()
        if not picture.isNull():
            scaled = picture.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawImage((w - scaled.width()) // 2, (h - scaled.height()) // 2, scaled)
        else:
            base, glows = WALLPAPERS.get(settings["wallpaper"], WALLPAPERS["Bloom"])
            gradient = QLinearGradient(0, 0, w, h)
            gradient.setColorAt(0, QColor(base[0]))
            gradient.setColorAt(1, QColor(base[1]))
            p.fillRect(QRect(0, 0, w, h), gradient)
            for x, y, r, name in glows:
                radius = r * max(w, h) * .75
                glow = QRadialGradient(QPointF(x * w, y * h), radius)
                color = QColor(name)
                for stop, alpha in ((0, 235), (.45, 150), (1, 0)):
                    color.setAlpha(alpha)
                    glow.setColorAt(stop, color)
                p.fillRect(QRect(0, 0, w, h), QBrush(glow))
        p.end()
        self.wall = wall
        # blur: shrink a lot, then smooth back up (fast, done once per wallpaper)
        small = wall.toImage().scaled(w // 14 or 1, h // 14 or 1, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        small = small.scaled(w // 28 or 1, h // 28 or 1, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self.blurred = QPixmap.fromImage(small.scaled(w // 4 or 1, h // 4 or 1, Qt.IgnoreAspectRatio,
                                                      Qt.SmoothTransformation))
        self.update()
        for child in self.findChildren(Glass):
            child.update()

    def choose_picture(self):
        self.close_panels()
        path, _ = QFileDialog.getOpenFileName(self, "Choose a wallpaper", "", "Pictures (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            settings["wallpaper"] = path
            save_settings()
            self.make_wallpaper()

    def paintEvent(self, _):
        if self.wall:
            QPainter(self).drawPixmap(0, 0, self.wall)

    # ---------- layout ----------
    def resizeEvent(self, _):
        if not self.panels:
            return
        w, h = self.width(), self.height()
        self.make_wallpaper()
        self.google.setGeometry(24, 24, 440, 54)
        self.claude.setGeometry(24, 90, 440, 54)
        self.clock.move(w - 214, 24)
        self.device.setGeometry(w - 324, 232, 300, 64)
        self.music.setGeometry(w - 364, 310, 340, 140)
        self.place_bars()
        self.close_panels()
        self.signature = None
        self.rebuild()

    def place_bars(self):
        w, h = self.width(), self.height()
        self.tools.setGeometry(14, h - 74, 200, 60)
        self.status.adjustSize()
        width = max(330, self.status.sizeHint().width())
        self.status.setGeometry(w - width - 14, h - 74, width, 60)
        dock = self.dock_row.sizeHint().width()
        left, right = 226, w - width - 26
        x = min(max(left, (w - dock) // 2), max(left, right - dock))
        self.dock.setGeometry(x, h - 80, min(dock, right - left), 68)

    def rebuild(self):
        """Desktop shortcuts and the dock."""
        for piece in self.pieces:
            piece.hide()
            piece.deleteLater()
        self.pieces = []
        rows = max(1, (self.height() - 170 - 100) // 104)
        for i, (name, package) in enumerate(settings["pins"]):
            tile = AppTile(name, package, right=lambda n=name, p=package: self.toggle_pin(n, p))
            tile.setParent(self)
            tile.move(24 + (i // rows) * 104, 170 + (i % rows) * 104)
            tile.show()
            self.pieces.append(tile)
        self.signature = None
        self.refresh()
        if self.panels["drawer"].isVisible():
            self.panels["drawer"].fill()

    def refresh(self):
        if not self.panels:
            return
        names = list(state["windows"])
        if names != self.signature:
            self.signature = names
            clear_layout(self.dock_row)
            self.dock_row.addWidget(Button("grid", lambda: self.open_panel("drawer"), 48, "All apps"))
            for name in names:
                package = next((a[2] for a in state["apps"] if a[1] == name), name)
                self.dock_row.addWidget(AppTile(name, package, 44, label=False, dot=True,
                                                right=lambda n=name: self.app_menu(n)))
        self.model.setText(state["model"])
        self.stats.setText("Connected" if state["serial"] else "Plug in your phone")
        title, artist, _ = state["music"]
        self.track.setText(title[:26] or "Nothing playing")
        self.artist.setText(artist[:32] or "Play music on your phone")
        self.battery.setText(f"{state['battery']}%")
        for name in ("quick", "phone"):
            if self.panels[name].isVisible():
                self.panels[name].fill()
        self.place_bars()
        for button in self.findChildren(Button) + [b for panel in self.panels.values() for b in panel.findChildren(Button)]:
            button.update()

    def tick(self):
        self.clock.update()
        self.time.setText(time.strftime("%I:%M %p").lstrip("0") + "\n" + time.strftime("%a, %d %b"))
        self.place_bars()

    # ---------- panels ----------
    def open_panel(self, which, keep=False):
        panel = self.panels[which]
        if panel.isVisible():
            if not keep:
                panel.hide()
            return
        self.close_panels()
        w, h = self.width(), self.height()
        if which == "drawer":
            width, height = min(w - 80, 900), min(h - 140, 640)
            x, y = (w - width) // 2, max(10, h - 92 - height)
            panel.setFixedSize(width, height)
        else:
            panel.setFixedHeight(min(h - 100, panel.sizeHint().height() if which == "quick" else 680))
            panel.fill()
            x, y = w - panel.width() - 14, h - 84 - panel.height()
        panel.move(self.mapToGlobal(QPoint(x, y)))
        panel.show()
        panel.raise_()
        panel.activateWindow()
        if which == "drawer":
            panel.search.clear()
            panel.fill()
            panel.search.setFocus()
        if which == "phone":
            background(self.fetch_phone)

    def fetch_phone(self):
        state["notes"] = fetch_notifications()
        if not state["contacts"]:
            state["contacts"] = parse_contacts(shell(
                "content query --uri content://com.android.contacts/data/phones --projection display_name:data1", 40))
        ui(self.refresh)

    def close_panels(self):
        for panel in self.panels.values():
            panel.hide()

    def toast(self, text):
        if not self.toast_box:
            return
        self.toast_text.setText(text)
        self.toast_box.adjustSize()
        self.toast_box.move(self.mapToGlobal(QPoint((self.width() - self.toast_box.width()) // 2, 20)))
        self.toast_box.show()
        self.toast_timer.start(4500)

    # ---------- actions ----------
    def toggle_pin(self, name, package):
        pin = [name, package]
        settings["pins"].remove(pin) if pin in settings["pins"] else settings["pins"].append(pin)
        save_settings()
        QTimer.singleShot(0, self.rebuild)

    def app_menu(self, name):
        menu = QMenu(self)
        menu.setStyleSheet("QMenu{background:#1b1f33;color:white;border:1px solid #3b4266;padding:6px;}"
                           "QMenu::item{padding:6px 22px;} QMenu::item:selected{background:#3b4266;}")
        for text, action in (("Bring to front", lambda: focus_window(name)), ("Snap left", lambda: snap(name, "left")),
                             ("Snap right", lambda: snap(name, "right")), ("Fill screen", lambda: snap(name, "full")),
                             ("Center", lambda: snap(name, "center")), ("Close", lambda: close_app(name))):
            menu.addAction(text, action)
        menu.exec(QCursor.pos() - QPoint(0, 200))

    def cycle(self):
        names = list(state["windows"])
        if names:
            state["cycle"] = (state.get("cycle", -1) + 1) % len(names)
            focus_window(names[state["cycle"]])

    def save_layout(self):
        self.close_panels()
        if not (state["windows"] and USER32):
            return self.toast("Open some apps first")
        name, ok = QInputDialog.getText(self, "Save layout", "Name for this layout:")
        if ok and name.strip():
            entries = []
            for window in state["windows"]:
                handle, package = handle_of(window), next((a[2] for a in state["apps"] if a[1] == window), None)
                if handle and package:
                    entries.append({"name": window, "package": package, "rect": list(window_rect(handle))})
            settings["layouts"][name.strip()] = entries
            save_settings()
            self.toast("Layout saved")

    def open_layout(self, name):
        for entry in settings["layouts"].get(name, []):
            open_app(entry["name"], entry["package"], rect=entry["rect"])

    def delete_layout(self, name):
        settings["layouts"].pop(name, None)
        save_settings()
        self.panels["quick"].fill()

    def toggle_full(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def mousePressEvent(self, _):
        self.close_panels()
        self.setFocus()

    def keyPressEvent(self, event):
        text = event.text().strip()
        if text and text.isprintable():
            self.open_panel("drawer", keep=True)
            self.panels["drawer"].search.setText(text)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        send_files([u.toLocalFile() for u in event.mimeData().urls() if os.path.isfile(u.toLocalFile())])

    def closeEvent(self, _):
        for process in [*state["windows"].values(), state["audio"], state["record"]]:
            if process:
                process.terminate()
        QApplication.quit()


def ensure_scrcpy():
    """First run on Windows: fetch the official scrcpy release (it includes adb) into this folder."""
    if not WIN or (os.path.isfile(SCRCPY) and os.path.isfile(ADB)):
        return
    import hashlib
    import platform
    import urllib.request
    arch = "win64" if platform.machine().endswith("64") else "win32"
    name = f"scrcpy-{arch}-v{SCRCPY_VERSION}.zip"
    base = f"https://github.com/Genymobile/scrcpy/releases/download/v{SCRCPY_VERSION}/"
    try:
        print(f"Downloading {name} from Genymobile's GitHub (one time)...")
        with urllib.request.urlopen(base + name, timeout=120) as response:
            data = response.read()
        with urllib.request.urlopen(base + "SHA256SUMS.txt", timeout=60) as response:
            sums = response.read().decode()
        expected = next((line.split()[0] for line in sums.splitlines() if line.endswith(name)), None)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("the download did not match its checksum")
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            for item in bundle.infolist():
                filename = os.path.basename(item.filename)
                target = os.path.join(HERE, filename)
                if filename and not item.is_dir() and not os.path.exists(target):
                    with open(target, "wb") as file:
                        file.write(bundle.read(item))
        print("scrcpy is ready.")
    except Exception as error:
        print(f"Could not download scrcpy: {error}")
        print("Download it from https://github.com/Genymobile/scrcpy/releases and put pocketop.py in its folder.")
        input("Press Enter to close.")
        sys.exit(1)


def main():
    global desk, bridge
    ensure_scrcpy()
    load_settings()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    for path in (os.path.join(HERE, "assets", "logo.png"), os.path.join(HERE, "logo.png")):
        if os.path.isfile(path):
            app.setWindowIcon(QIcon(path))
            break
    if WIN:      # show our logo on the taskbar, not Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("naveen.pocketop")
    bridge = Bridge()
    bridge.job.connect(lambda work: work())
    desk = Desktop()
    desk.build()
    desk.resize(1280, 760)
    desk.showFullScreen() if WIN else desk.show()
    state["hwnd"] = int(desk.winId())
    timers = [QTimer(desk, timeout=desk.tick)]
    timers[0].start(1000)
    if USER32:
        timers.append(QTimer(desk, timeout=guard_windows))
        timers[1].start(250)
    desk.tick()
    background(load_apps)
    background(poll_phone)
    sys.exit(app.exec())


desk = None
if __name__ == "__main__":
    main()
