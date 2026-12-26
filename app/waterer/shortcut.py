"""A "Plant Waterer" icon on the Desktop and in the apps menu (Setup -> Desktop icon, or run.sh --install-shortcut).

Double-clicking it runs open.sh, which opens the app: the copy that's already running, or the background copy
(started again if it had stopped), or else a new copy with no terminal window.

Linux: plant-waterer.desktop in ~/.local/share/applications (the apps menu) and on the Desktop.
macOS: "Plant Waterer.app" in ~/Applications (Launchpad and Spotlight), and an alias of it on the Desktop.
The icon remembers which app folder it opens; the app points it at its own folder whenever it starts.
"""

import os
import platform
import plistlib
import re
import shutil
import stat
import subprocess

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(APP_DIR, "open.sh")
ICON_PNG = os.path.join(APP_DIR, "waterer", "static", "app-icon-256.png")
ICON_ICNS = os.path.join(APP_DIR, "waterer", "static", "app-icon.icns")
NAME = "Plant Waterer"
DESKTOP_FILE = "plant-waterer.desktop"
BUNDLE_ID = "com.plantwaterer.launcher"
MARK = "X-Plant-Waterer-Folder"


def _mac():
    return platform.system() == "Darwin"


def desktop_dir():
    """The Desktop folder (it has another name in some languages), or None if there isn't one."""
    d = None
    if not _mac() and shutil.which("xdg-user-dir"):
        try:
            d = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            d = None
        if d and os.path.realpath(d) == os.path.realpath(os.path.expanduser("~")):
            d = None                             # no Desktop folder configured: xdg-user-dir answers the home folder
    d = d or os.path.expanduser("~/Desktop")
    return d if os.path.isdir(d) else None


def _menu_entry():
    return os.path.expanduser(f"~/.local/share/applications/{DESKTOP_FILE}")


def _bundle():
    return os.path.expanduser(f"~/Applications/{NAME}.app")


def _places():
    """Where the icon goes on this computer: [(path, what it is)]."""
    d = desktop_dir()
    if _mac():
        out = [(_bundle(), "in Applications (Launchpad and Spotlight)")]
        if d:
            out.append((os.path.join(d, NAME), "on the Desktop"))
    else:
        out = [(_menu_entry(), "in the apps menu")]
        if d:
            out.append((os.path.join(d, DESKTOP_FILE), "on the Desktop"))
    return out


def _exec_arg(s):
    """Quote one argument for a .desktop Exec line (freedesktop rules: quoting, then the string escapes)."""
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    return ('"' + s + '"').replace("\\", "\\\\").replace("%", "%%")


def _desktop_entry():
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        f"Name={NAME}",
        "Comment=Open the plant waterer app",
        f"Exec=sh {_exec_arg(LAUNCHER)}",
        f"Path={APP_DIR}",
        f"Icon={ICON_PNG}",
        "Terminal=false",
        "StartupNotify=false",
        "Categories=Utility;",
        "Keywords=plant;water;garden;",
        f"{MARK}={APP_DIR}",
        "",
    ])


def _launcher_script():
    q = LAUNCHER.replace("'", "'\\''")
    return f"#!/bin/sh\n# Plant Waterer: opens the app in your browser\n# {MARK}={APP_DIR}\nexec /bin/sh '{q}'\n"


def _text(path):
    """The file that says what an icon opens: the .desktop file, or the script inside the Mac app."""
    if os.path.islink(path):
        path = os.path.realpath(path)
    if path.endswith(".app"):
        path = os.path.join(path, "Contents", "MacOS", "plant-waterer")
    with open(path, errors="replace") as f:
        return f.read()


def _folder(path):
    """The app folder this icon opens, or None if it isn't one of ours."""
    try:
        m = re.search(rf"^(?:# )?{MARK}=(.*)$", _text(path), re.M)
    except OSError:
        return None
    return m.group(1) if m else None


def _ours(path):
    """Is this an icon this app made (so it's safe to replace or delete)?"""
    if os.path.islink(path):                     # the Mac Desktop alias
        return os.readlink(path).rstrip("/").endswith(f"/{NAME}.app")
    if path.endswith(".app") and not os.path.islink(path):
        try:
            with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
                return plistlib.load(f).get("CFBundleIdentifier") == BUNDLE_ID
        except (OSError, ValueError, plistlib.InvalidFileException):
            return False
    return _folder(path) is not None


def _points_here(path):
    f = _folder(path)
    return f is not None and os.path.realpath(f) == os.path.realpath(APP_DIR)


def status():
    places = _places()
    have = [(p, what) for p, what in places if os.path.lexists(p) and _ours(p)]
    return {"supported": True, "installed": bool(have), "where": [what for _, what in have],
            "will_go": [what for _, what in places], "this_folder": bool(have) and all(_points_here(p) for p, _ in have),
            "desktop": bool(desktop_dir()), "mac": _mac()}


def install():
    """Add the icon (or point it at this app folder again). Returns status()."""
    os.chmod(LAUNCHER, os.stat(LAUNCHER).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if _mac():
        b = _bundle()
        if os.path.lexists(b) and not _ours(b):
            raise RuntimeError(f"There's already something called {b} that this app didn't make: rename or remove it first.")
        macos = os.path.join(b, "Contents", "MacOS")
        res = os.path.join(b, "Contents", "Resources")
        os.makedirs(macos, exist_ok=True)
        os.makedirs(res, exist_ok=True)
        with open(os.path.join(b, "Contents", "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleName": NAME, "CFBundleDisplayName": NAME, "CFBundleIdentifier": BUNDLE_ID,
                           "CFBundleExecutable": "plant-waterer", "CFBundleIconFile": "icon.icns",
                           "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
                           "LSUIElement": True, "LSMinimumSystemVersion": "10.13"}, f)
        exe = os.path.join(macos, "plant-waterer")
        with open(exe, "w") as f:
            f.write(_launcher_script())
        os.chmod(exe, 0o755)
        if os.path.exists(ICON_ICNS):
            shutil.copyfile(ICON_ICNS, os.path.join(res, "icon.icns"))
        os.utime(b)                              # Finder refreshes the icon
        d = desktop_dir()
        if d:
            link = os.path.join(d, NAME)
            if os.path.lexists(link) and _ours(link):
                os.remove(link)
            if not os.path.lexists(link):
                os.symlink(b, link)
        return status()
    entry = _desktop_entry()
    for path, _ in _places():
        if os.path.lexists(path) and not _ours(path):
            raise RuntimeError(f"There's already a file {path} that this app didn't make: rename or remove it first.")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(entry)
        os.chmod(path, 0o755)                    # desktops only start launchers marked as programs
        if path.startswith(desktop_dir() or "\0") and shutil.which("gio"):
            subprocess.run(["gio", "set", path, "metadata::trusted", "true"], capture_output=True, timeout=5)
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", os.path.dirname(_menu_entry())], capture_output=True, timeout=20)
    return status()


def remove():
    for path, _ in reversed(_places()):          # the Desktop alias before the app it points to
        if os.path.lexists(path) and _ours(path):
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
    return status()


def _out_of_date():
    """An installed icon that differs from what this version would make (a new picture, or a moved folder)."""
    for path, _ in _places():
        if not (os.path.lexists(path) and _ours(path)):
            continue
        if not _points_here(path):
            return True
        try:
            if _mac():
                if path.endswith(".app") and not os.path.islink(path):
                    with open(os.path.join(path, "Contents", "Resources", "icon.icns"), "rb") as f, open(ICON_ICNS, "rb") as g:
                        if f.read() != g.read() or _text(path) != _launcher_script():
                            return True
            elif _text(path) != _desktop_entry():
                return True
        except OSError:
            return True
    return False


def refresh_if_moved():
    """At start: if there's an icon and it opens another app folder (moved, or downloaded again), or this version
    has a new picture for it, make it again."""
    try:
        st = status()
        if st["installed"] and _out_of_date():
            install()
            return True
    except (OSError, RuntimeError, subprocess.SubprocessError):
        pass
    return False
