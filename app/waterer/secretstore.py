"""Wi-Fi passwords the app remembers for next time, so they needn't be typed again (after a wipe, say).

Kept in the computer's own password store where there is one: the macOS Keychain (the `security` tool) or the
Linux login keyring (`secret-tool`, from libsecret-tools). Otherwise in a file in the app's data folder that only
this user account can read, the way NetworkManager keeps its own Wi-Fi passwords. A password is only ever sent to
the plant waterer, and never shown on the page: the page only learns which network names have one saved.
"""
import base64
import json
import os
import platform
import shutil
import subprocess

SERVICE = "plant-waterer-wifi"
INDEX = "wifi_saved.json"      # {"<network name>": {"in": "keychain" | "keyring" | "file", "pw": <only for "file">}}


def _run(args, stdin=None):
    try:
        return subprocess.run(args, input=stdin, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None


class Store:
    def __init__(self, data_dir, system=True):
        self.path = os.path.join(data_dir, INDEX)
        self.system = system           # False in the simulator: keep pretend passwords out of the real keychain

    def _read(self):
        try:
            with open(self.path) as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, d):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def kind(self):
        """Where a new password would go: 'keychain', 'keyring' or 'file'."""
        if self.system and platform.system() == "Darwin" and shutil.which("security"):
            return "keychain"
        if self.system and platform.system() == "Linux" and shutil.which("secret-tool"):
            return "keyring"
        return "file"

    def names(self):
        return sorted(self._read())

    def save(self, ssid, pw):
        """Remember pw for ssid; returns where it went."""
        how = self.kind()
        if how == "keychain":
            r = _run(["security", "add-generic-password", "-U", "-a", ssid, "-s", SERVICE,
                      "-l", f"Plant Waterer Wi-Fi: {ssid}", "-w", pw])
            how = how if r is not None and r.returncode == 0 else "file"
        elif how == "keyring":          # secret-tool reads the password from stdin, so it's never on a command line
            r = _run(["secret-tool", "store", "--label", f"Plant Waterer Wi-Fi: {ssid}", "service", SERVICE,
                      "ssid", ssid], stdin=pw)
            how = how if r is not None and r.returncode == 0 else "file"   # e.g. no keyring running
        d = self._read()
        d[ssid] = {"in": how}
        if how == "file":
            d[ssid]["pw"] = base64.b64encode(pw.encode()).decode()     # the file's permissions are the protection
        self._write(d)
        return how

    def get(self, ssid):
        e = self._read().get(ssid)
        if not e:
            return None
        if e.get("in") == "file":
            try:
                return base64.b64decode(e.get("pw", "")).decode() or None
            except (ValueError, UnicodeError):
                return None
        if e.get("in") == "keychain":
            r = _run(["security", "find-generic-password", "-a", ssid, "-s", SERVICE, "-w"])
        else:
            r = _run(["secret-tool", "lookup", "service", SERVICE, "ssid", ssid])
        if r is None or r.returncode != 0:
            return None
        pw = r.stdout[:-1] if r.stdout.endswith("\n") else r.stdout
        return pw or None

    def forget(self, ssid):
        d = self._read()
        e = d.pop(ssid, None)
        if e and e.get("in") == "keychain":
            _run(["security", "delete-generic-password", "-a", ssid, "-s", SERVICE])
        elif e and e.get("in") == "keyring":
            _run(["secret-tool", "clear", "service", SERVICE, "ssid", ssid])
        self._write(d)

    def clear(self):
        for ssid in self.names():
            self.forget(ssid)
        try:
            os.remove(self.path)
        except OSError:
            pass
