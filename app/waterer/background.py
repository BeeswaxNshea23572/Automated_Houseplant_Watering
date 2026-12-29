"""Run the app in the background: it starts when you log in and keeps logging, alerting and
answering at http://localhost:8765 with no terminal or browser window open.

Linux: a systemd user service (~/.config/systemd/user/plant-waterer.service), with "linger" on, so systemd keeps it
running after you log out (and starts it when the computer starts). Any user may turn linger on for themselves
without a password on most systems; where they can't, the app shows the one command to run.
macOS: a LaunchAgent (~/Library/LaunchAgents/com.plantwaterer.app.plist). It runs while you're logged in; a Mac has
no way to keep it going after logout short of an admin-installed daemon, so there the plant waterer's own memory of
readings (esp32-2.0) fills the gap instead.

The background copy always uses port 8765, so the bookmark and the desktop icon always find it. It waits
while another copy of the app holds that port (the one you started in a terminal), then takes over as soon as
that one stops, so switching needs no restart. If a different program holds 8765, it uses the next free port.

systemd and launchd start it again if it exits. If it hangs instead, its self-check (runlog.py) makes it exit.
"""

import getpass
import os
import platform
import re
import shutil
import subprocess
import sys

UNIT = "plant-waterer.service"
LABEL = "com.plantwaterer.app"
PORT = 8765
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


LINGER_CMD = "loginctl enable-linger"


def _linger_mark():                       # present: the app turned linger on (so it turns it off again with the app)
    return os.path.expanduser("~/.config/systemd/user/plant-waterer.linger")


def linger():
    """Linux: does systemd keep this user's background programs running after logout? None if it can't tell."""
    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = None
    if user and os.path.isdir("/var/lib/systemd/linger"):
        return os.path.exists(f"/var/lib/systemd/linger/{user}")
    if not shutil.which("loginctl"):
        return None
    code, out = _run("loginctl", "show-user", str(os.getuid()), "--property=Linger")
    if "Linger=" in out:
        return out.strip().endswith("=yes")
    return False if "not logged in or lingering" in out else None


def set_linger(on):
    """Turn linger on or off for this user, without asking for a password (fails quietly where one is needed)."""
    if not shutil.which("loginctl"):
        return False
    code, _ = _run("loginctl", "--no-ask-password", "enable-linger" if on else "disable-linger")
    if code == 0 and on:
        os.makedirs(os.path.dirname(_linger_mark()), exist_ok=True)
        open(_linger_mark(), "w").close()
    return code == 0


def keep_after_logout(first_time_only=False):
    """With the background copy on (Linux): make sure it keeps running after logout. With first_time_only, leave it
    alone if the app turned linger on before and someone has since turned it off. Returns whether it's on now."""
    if linger():
        return True
    if first_time_only and os.path.exists(_linger_mark()):
        return False
    return set_linger(True) and linger() is not False


def _unit_path():
    return os.path.expanduser(f"~/.config/systemd/user/{UNIT}")


def _plist_path():
    return os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")


def kind():
    """'systemd', 'launchd' or None (can't run in the background here)."""
    if platform.system() == "Darwin":
        return "launchd" if shutil.which("launchctl") else None
    if shutil.which("systemctl"):
        try:
            r = subprocess.run(["systemctl", "--user", "is-system-running"], capture_output=True, text=True, timeout=5)
            if r.stdout.strip() in ("running", "degraded", "starting", "initializing"):
                return "systemd"
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def _run(*cmd):
    try:
        r = subprocess.run(list(cmd), capture_output=True, text=True, timeout=20)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def _setup_file():
    """Which app folder and port the installed background copy uses (None if it isn't set up)."""
    path = _unit_path() if platform.system() != "Darwin" else _plist_path()
    try:
        with open(path) as f:
            text = f.read()
    except OSError:
        return None
    if path.endswith(".plist"):
        d = re.search(r"<key>WorkingDirectory</key><string>(.*?)</string>", text)
        folder = d and d.group(1).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
        p = re.search(r"<string>--port</string>\s*<string>(\d+)</string>", text)
    else:
        d = re.search(r"^WorkingDirectory=(.*)$", text, re.M)
        folder = d and d.group(1).replace("%%", "%")
        p = re.search(r"--port (\d+)", text)
    return {"app_dir": folder, "port": int(p.group(1)) if p else None}


def status():
    k = kind()
    where = _setup_file() or {}
    extra = {"app_dir": where.get("app_dir"), "port": where.get("port"),
             "this_folder": bool(where) and os.path.realpath(where.get("app_dir") or "") == os.path.realpath(APP_DIR)}
    if k == "systemd":
        installed = os.path.exists(_unit_path())
        enabled = _run("systemctl", "--user", "is-enabled", UNIT)[1] == "enabled" if installed else False
        active = _run("systemctl", "--user", "is-active", UNIT)[1] == "active" if installed else False
        return {"supported": True, "kind": k, "on": installed and enabled, "running": active,
                "after_logout": linger(), "after_logout_cmd": LINGER_CMD, **extra}
    if k == "launchd":
        installed = os.path.exists(_plist_path())
        active = installed and _run("launchctl", "list", LABEL)[0] == 0
        return {"supported": True, "kind": k, "on": installed, "running": active, "after_logout": False, **extra}
    return {"supported": False, "kind": None, "on": False, "running": False, **extra}


def needs_update(st=None):
    """Set up for another app folder (the app was moved or downloaded again) or an older port: rewrite it."""
    st = st or status()
    return st["on"] and (not st["this_folder"] or st["port"] != PORT)


def _command(port):
    return APP_DIR, [sys.executable, "-m", "waterer", "--no-browser", "--background", "--port", str(port)]


def restart():
    """Start the background copy again now (it had stopped, hung, or runs an older version)."""
    k = kind()
    if k == "systemd":
        _run("systemctl", "--user", "daemon-reload")
        _run("systemctl", "--user", "reset-failed", UNIT)
        code, out = _run("systemctl", "--user", "restart", UNIT)
    elif k == "launchd":
        code, out = _run("launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{LABEL}")
        if code != 0:
            code, out = _run("launchctl", "bootstrap", f"gui/{os.getuid()}", _plist_path())
    else:
        code, out = 1, "Running in the background isn't available on this computer."
    if code != 0:
        raise RuntimeError(f"Couldn't start the background copy: {out}")


def _files(port, data_dir):
    """The unit (Linux) or plist (Mac) text for the background copy: (path, text), or None if unsupported."""
    k = kind()
    app_dir, cmd = _command(port)
    if data_dir and os.path.realpath(data_dir) != os.path.realpath(os.path.expanduser("~/.giga-waterer")):
        cmd += ["--data", data_dir]
    if k == "systemd":
        esc = lambda c: c.replace("%", "%%")                     # systemd expands %-specifiers
        quoted = " ".join('"' + esc(c).replace('"', '\\"') + '"' if " " in c else esc(c) for c in cmd)
        return _unit_path(), f"""[Unit]
Description=Plant Waterer app (logging, alerts and the dashboard at http://localhost:{port})
After=network-online.target
StartLimitIntervalSec=0

[Service]
WorkingDirectory={app_dir.replace("%", "%%")}
ExecStart={quoted}
Environment=PYTHONUNBUFFERED=1
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""
    if k == "launchd":
        log = os.path.join(data_dir or os.path.expanduser("~/.giga-waterer"), "background-crash.log")
        args = "".join(f"    <string>{_xml(c)}</string>\n" for c in cmd)
        return _plist_path(), f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array>
{args}  </array>
  <key>WorkingDirectory</key><string>{_xml(app_dir)}</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>{_xml(log)}</string>
  <key>StandardErrorPath</key><string>{_xml(log)}</string>
</dict>
</plist>
"""
    return None


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def enable(port=PORT, data_dir=None):
    k = kind()
    f = _files(port, data_dir)
    if not f:
        raise RuntimeError("Running in the background isn't available on this computer.")
    _write(*f)
    if k == "systemd":
        _run("systemctl", "--user", "daemon-reload")
        code, out = _run("systemctl", "--user", "enable", "--now", UNIT)
        if code != 0:
            raise RuntimeError(f"systemctl couldn't start it: {out}")
        keep_after_logout()                      # and keep it going after logout (status() says if that worked)
        return status()
    uid = str(os.getuid())
    _run("launchctl", "bootout", f"gui/{uid}/{LABEL}")       # rewritten: load the new one
    code, out = _run("launchctl", "bootstrap", f"gui/{uid}", _plist_path())
    if code != 0 and "already" not in out.lower():
        code, out = _run("launchctl", "load", "-w", _plist_path())
        if code != 0:
            raise RuntimeError(f"launchctl couldn't start it: {out}")
    return status()


def refresh_own(port_now, data_dir):
    """Run by the background copy as it starts: if its unit/plist was written by an older version of the app
    (an older port, or older restart rules), write the current one. On Linux, if it's on another port than
    8765, systemd then starts it again on 8765. On a Mac the new file is used from the next login."""
    old = _setup_file()
    f = _files(PORT, data_dir)
    if not old or not f:
        return False
    try:
        with open(f[0]) as fh:
            if fh.read() == f[1]:
                return False
    except OSError:
        return False
    _write(*f)
    if kind() == "systemd":
        _run("systemctl", "--user", "daemon-reload")
        if port_now != PORT:
            subprocess.Popen(["sh", "-c", f"sleep 2; systemctl --user restart {UNIT}"], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def stop_now():
    """The Quit button: stop the background copy now, without turning it off. It starts again from the Plant Waterer
    icon, and by itself when the computer restarts (Linux) or at the next login (Mac). False if it isn't set up."""
    k = kind()
    if k == "systemd" and os.path.exists(_unit_path()):
        cmd = f"sleep 1; systemctl --user --no-block stop {UNIT}"           # an explicit stop: Restart= doesn't apply
    elif k == "launchd" and os.path.exists(_plist_path()):
        cmd = f"sleep 1; launchctl bootout gui/{os.getuid()}/{LABEL}"      # KeepAlive would start a killed one again
    else:
        return False
    subprocess.Popen(["sh", "-c", cmd], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def disable():
    """Stop starting at login and stop the background copy (if this is it, the app stops)."""
    k = kind()
    if k == "systemd" and os.path.exists(_unit_path()):
        _run("systemctl", "--user", "disable", UNIT)
        os.remove(_unit_path())
        if os.path.exists(_linger_mark()):       # the app turned linger on: turn it off with it
            set_linger(False)
            os.remove(_linger_mark())
        _run("systemctl", "--user", "daemon-reload")
        # last: stopping it ends this process if this is the background copy
        subprocess.Popen(["sh", "-c", f"sleep 1; systemctl --user stop {UNIT}"], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif k == "launchd" and os.path.exists(_plist_path()):
        path = _plist_path()
        tmp = path + ".off"
        os.replace(path, tmp)
        subprocess.Popen(["sh", "-c", f'sleep 1; launchctl bootout gui/{os.getuid()}/{LABEL} || '
                                      f'launchctl unload -w "{tmp}"; rm -f "{tmp}"'],
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"supported": k is not None, "kind": k, "on": False, "running": False}


def _xml(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
