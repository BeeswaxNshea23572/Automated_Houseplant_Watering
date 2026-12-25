"""Run the app in the background: it starts when you log in and keeps logging, alerting and
answering at http://localhost:8765 with no terminal or browser window open.

Linux: a systemd user service (~/.config/systemd/user/plant-waterer.service).
macOS: a LaunchAgent (~/Library/LaunchAgents/com.plantwaterer.app.plist).

The background copy waits while another copy of the app holds the port (the one you started
in a terminal), then takes over as soon as that one stops, so switching needs no restart.
"""

import os
import platform
import shutil
import subprocess
import sys

UNIT = "plant-waterer.service"
LABEL = "com.plantwaterer.app"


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


def status():
    k = kind()
    if k == "systemd":
        installed = os.path.exists(_unit_path())
        enabled = _run("systemctl", "--user", "is-enabled", UNIT)[1] == "enabled" if installed else False
        active = _run("systemctl", "--user", "is-active", UNIT)[1] == "active" if installed else False
        return {"supported": True, "kind": k, "on": installed and enabled, "running": active}
    if k == "launchd":
        installed = os.path.exists(_plist_path())
        active = installed and _run("launchctl", "list", LABEL)[0] == 0
        return {"supported": True, "kind": k, "on": installed, "running": active}
    return {"supported": False, "kind": None, "on": False, "running": False}


def _command(port):
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return app_dir, [sys.executable, "-m", "waterer", "--no-browser", "--background", "--port", str(port)]


def enable(port=8765, data_dir=None):
    k = kind()
    app_dir, cmd = _command(port)
    if data_dir:
        cmd += ["--data", data_dir]
    if k == "systemd":
        os.makedirs(os.path.dirname(_unit_path()), exist_ok=True)
        esc = lambda c: c.replace("%", "%%")                     # systemd expands %-specifiers
        quoted = " ".join('"' + esc(c).replace('"', '\\"') + '"' if " " in c else esc(c) for c in cmd)
        with open(_unit_path(), "w") as f:
            f.write(f"""[Unit]
Description=Plant Waterer app (logging, alerts and the dashboard at http://localhost:{port})
After=network-online.target

[Service]
WorkingDirectory={app_dir.replace("%", "%%")}
ExecStart={quoted}
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
""")
        _run("systemctl", "--user", "daemon-reload")
        code, out = _run("systemctl", "--user", "enable", "--now", UNIT)
        if code != 0:
            raise RuntimeError(f"systemctl couldn't start it: {out}")
        return status()
    if k == "launchd":
        log = os.path.join(data_dir or os.path.expanduser("~/.giga-waterer"), "background.log")
        args = "".join(f"    <string>{_xml(c)}</string>\n" for c in cmd)
        os.makedirs(os.path.dirname(_plist_path()), exist_ok=True)
        with open(_plist_path(), "w") as f:
            f.write(f"""<?xml version="1.0" encoding="UTF-8"?>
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
""")
        uid = str(os.getuid())
        code, out = _run("launchctl", "bootstrap", f"gui/{uid}", _plist_path())
        if code != 0 and "already" not in out.lower():
            code, out = _run("launchctl", "load", "-w", _plist_path())
            if code != 0:
                raise RuntimeError(f"launchctl couldn't start it: {out}")
        return status()
    raise RuntimeError("Running in the background isn't available on this computer.")


def disable():
    """Stop starting at login and stop the background copy (if this is it, the app stops)."""
    k = kind()
    if k == "systemd" and os.path.exists(_unit_path()):
        _run("systemctl", "--user", "disable", UNIT)
        os.remove(_unit_path())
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
