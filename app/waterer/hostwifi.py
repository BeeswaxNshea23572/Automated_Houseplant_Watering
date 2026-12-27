"""Move this computer onto a plant waterer's setup Wi-Fi for a moment, and back again.

The plant waterer offers its own Wi-Fi, "Plant-Waterer-Setup", until it knows the home Wi-Fi. Instead of making
people switch networks by hand, the app does it: Linux through NetworkManager (nmcli), macOS through networksetup.
Elsewhere (or if these tools are missing) the app shows the by-hand steps instead.
"""
import platform
import shutil
import subprocess
import time

SETUP_SSID = "Plant-Waterer-Setup"
SETUP_PASS = "plantsetup"
PROFILE = "plant-waterer-setup"     # our own NetworkManager profile: never joined by itself, deleted afterwards


class WifiError(Exception):
    pass


def _run(args, timeout=45):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def backend():
    """'nm' (Linux NetworkManager), 'mac', or None when the app can't switch Wi-Fi by itself."""
    system = platform.system()
    if system == "Linux" and shutil.which("nmcli") and _nm_device():
        return "nm"
    if system == "Darwin" and shutil.which("networksetup") and _mac_device():
        return "mac"
    return None


# ---------------------------------------------------------------------- Linux (NetworkManager)

def _nm_fields(line):
    """Split one line of `nmcli -t` output (colons inside values are escaped as \\:)."""
    out, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur += ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def _nm_device():
    code, out = _run(["nmcli", "-t", "-f", "DEVICE,TYPE", "device"], timeout=10)
    if code:
        return None
    for line in out.splitlines():
        f = _nm_fields(line)
        if len(f) >= 2 and f[1] == "wifi":
            return f[0]
    return None


def _nm_current():
    """The Wi-Fi connection this computer is using now: (profile name, network name), or (None, None)."""
    name = ssid = None
    code, out = _run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"], timeout=10)
    for line in out.splitlines() if not code else []:
        f = _nm_fields(line)
        if len(f) >= 2 and f[1] == "802-11-wireless" and f[0] != PROFILE:
            name = f[0]
            break
    code, out = _run(["nmcli", "-t", "-f", "ACTIVE,SSID", "device", "wifi"], timeout=15)
    for line in out.splitlines() if not code else []:
        f = _nm_fields(line)
        if len(f) >= 2 and f[0] == "yes" and f[1] != SETUP_SSID:
            ssid = f[1]
            break
    return name, ssid


def _nm_can_see_setup():
    code, out = _run(["nmcli", "-t", "-f", "SSID", "device", "wifi", "list", "--rescan", "yes"], timeout=30)
    if code:
        return None
    return any(_nm_fields(line)[0] == SETUP_SSID for line in out.splitlines())


def _nm_join():
    dev = _nm_device()
    if not dev:
        raise WifiError("This computer has no Wi-Fi adapter that the app can use.")
    _run(["nmcli", "connection", "delete", PROFILE], timeout=15)
    code, out = _run(["nmcli", "connection", "add", "type", "wifi", "ifname", dev, "con-name", PROFILE,
                      "ssid", SETUP_SSID, "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", SETUP_PASS,
                      "connection.autoconnect", "no", "ipv4.never-default", "yes", "ipv6.method", "ignore"],
                     timeout=15)
    if code:
        raise WifiError(f"Couldn't prepare the setup connection: {out}")
    code, out = _run(["nmcli", "--wait", "40", "connection", "up", PROFILE], timeout=50)
    if code:
        _run(["nmcli", "connection", "delete", PROFILE], timeout=15)
        raise WifiError(f"Couldn't join {SETUP_SSID}: {out}")


def _nm_leave(prev):
    _run(["nmcli", "connection", "down", PROFILE], timeout=20)
    _run(["nmcli", "connection", "delete", PROFILE], timeout=15)
    # a profile made by joining it by hand would make this computer hop onto it whenever it appears: remove it
    _run(["nmcli", "connection", "delete", "id", SETUP_SSID], timeout=15)
    if prev:
        code, _ = _run(["nmcli", "--wait", "40", "connection", "up", "id", prev], timeout=50)
        if code == 0:
            return True
    # otherwise NetworkManager joins the best known network by itself
    _run(["nmcli", "device", "connect", _nm_device() or "wlan0"], timeout=50)
    return False


# ---------------------------------------------------------------------- macOS

def _mac_device():
    code, out = _run(["networksetup", "-listallhardwareports"], timeout=10)
    if code:
        return None
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.strip() in ("Hardware Port: Wi-Fi", "Hardware Port: AirPort") and i + 1 < len(lines):
            dev = lines[i + 1].split(":", 1)[-1].strip()
            if dev:
                return dev
    return None


def _mac_current():
    dev = _mac_device()
    code, out = _run(["networksetup", "-getairportnetwork", dev or "en0"], timeout=10)
    if code == 0 and ":" in out and "not associated" not in out:
        ssid = out.split(":", 1)[1].strip()   # newer macOS may hide this; then we rely on it rejoining by itself
        return ssid, ssid
    return None, None


def _mac_join():
    dev = _mac_device() or "en0"
    code, out = _run(["networksetup", "-setairportnetwork", dev, SETUP_SSID, SETUP_PASS], timeout=50)
    if code or "Could not" in out or "Failed" in out or "Error" in out:
        raise WifiError(f"Couldn't join {SETUP_SSID}: {out or 'no reason given'}")


def _mac_leave(prev):
    dev = _mac_device() or "en0"
    _run(["networksetup", "-removepreferredwirelessnetwork", dev, SETUP_SSID], timeout=15)
    # turning Wi-Fi off and on makes the Mac join its usual network again, using the password it already knows
    _run(["networksetup", "-setairportpower", dev, "off"], timeout=15)
    time.sleep(1)
    _run(["networksetup", "-setairportpower", dev, "on"], timeout=15)
    return True


# ---------------------------------------------------------------------- the same calls for both

def current():
    """(profile, network name) of the Wi-Fi this computer is on now."""
    b = backend()
    return _nm_current() if b == "nm" else _mac_current() if b == "mac" else (None, None)


def can_see_setup():
    """True/False if this computer can see Plant-Waterer-Setup; None if it can't tell (macOS)."""
    return _nm_can_see_setup() if backend() == "nm" else None


def join_setup():
    b = backend()
    if b == "nm":
        _nm_join()
    elif b == "mac":
        _mac_join()
    else:
        raise WifiError("The app can't switch Wi-Fi on this computer: join Plant-Waterer-Setup by hand.")


def leave_setup(prev):
    b = backend()
    if b == "nm":
        return _nm_leave(prev)
    if b == "mac":
        return _mac_leave(prev)
    return False


def visible_networks(rescan=False):
    """Wi-Fi networks this computer can see, strongest first: [{"ssid", "band", "signal"}]. Linux only
    (macOS has no supported command for this any more); elsewhere an empty list. rescan: look again now
    (a few seconds) instead of using the last few seconds' results."""
    if platform.system() != "Linux" or not shutil.which("nmcli"):
        return []
    code, out = _run(["nmcli", "-t", "-f", "SSID,FREQ,SIGNAL", "device", "wifi", "list", "--rescan",
                      "yes" if rescan else "auto"], timeout=30)
    if code:
        return []
    best = {}
    for line in out.splitlines():
        f = _nm_fields(line)
        if len(f) < 3 or not f[0] or f[0] == SETUP_SSID:
            continue
        try:
            mhz = int(f[1].split()[0])
            sig = int(f[2])
        except (ValueError, IndexError):
            continue
        band = "2.4" if mhz < 3000 else "5"
        key = (f[0], band)
        if key not in best or sig > best[key]["signal"]:
            best[key] = {"ssid": f[0], "band": band, "signal": sig}
    return sorted(best.values(), key=lambda n: -n["signal"])
