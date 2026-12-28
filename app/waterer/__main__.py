"""Start the app:  python -m waterer            (the real board: the ESP32 plant waterer)
                  python -m waterer --sim      (simulated board with made-up history)
                  python -m waterer --open     (what the desktop icon runs: open the app, starting it if needed)"""

import argparse
import logging
import logging.handlers
import os
import random
import socket
import subprocess
import sys
import threading
import time
import webbrowser

import httpx
import uvicorn

from . import health as H
from .db import DB
from . import background as BG
from . import plugins
from . import runlog
from . import shortcut
from . import updater as U
from .device import Clock, HttpDevice, ManualClock, SimBoard
from .server import create_app
from .service import Service, desktop_notify

PORT = BG.PORT                                   # 8765: the address to bookmark
PORTS = range(PORT, PORT + 20)


def backfill(db, days, seed=1):
    """Make `days` of simulated history, then hand back the simulated board to keep running live.
    The watering changes every few days and made-up plant responses follow a hidden rule, so the
    Model tab has something to show. None of it is real."""
    end = time.time()
    clock = ManualClock(end - days * 86400)
    sim = SimBoard(clock, seed=seed)
    db.set_setting("boot", sim.boot)
    rng = random.Random(seed)
    plans = [(12000, 640), (70000, 660), (30000, 610), (90000, 690), (20000, 600), (50000, 650)]
    last_seq = 0
    t = clock.t
    rows = []
    while t < end:
        t += 60
        clock.t = t
        k = int((t - (end - days * 86400)) // (9 * 86400)) % len(plans)
        sim.cfg["pump_ms"], sim.cfg["dry"] = plans[k]
        sim.advance(t)
        rows.append((t, round(sim.soil, 1), round(sim.temp, 2), round(sim.hum, 1),
                     ["wet", "dry_wait", "watering", "soak", "lockout"][sim.state], int(sim.pumping)))
        for e in sim.evlog:
            if e["seq"] > last_seq:
                ts_end = sim.boot + e["end_ms"] / 1000
                db.add_watering(sim.boot, e["seq"], ts_end - e["dur_ms"] / 1000, ts_end, e["dur_ms"] / 1000,
                                e["dir"], e["src"], e["soil_before"])
                last_seq = e["seq"]
    db.many("INSERT INTO readings VALUES(?,?,?,?,?,?)", rows)
    db.set_setting("checked_upto", end)          # don't raise alerts for made-up history

    # a pump calibration, a planter, and plant responses every 2-3 days from a hidden rule:
    # best at about 250 mL a week, a little worse in dry air
    t0 = end - days * 86400
    db.add_flow(t0, 30.0, 45.0, 255)
    db.add_flow(t0, 60.0, 92.0, 255)
    db.set_setting("settings", {"plant": {"name": "Simulated pothos", "diameter_cm": 14.0, "height_cm": 13.0,
                                          "soil_l": 2.0},
                                "plan": {"mode": "sensor", "water_ml": 0, "every_days": 7.0},     # the demo waters by itself
                                "controller": {"auto": True, "sensor": True}})
    flow = H.flow_fit(db.flows())
    ts = t0 + 4 * 86400
    while ts < end - 3600:
        f = H.features(db.readings(ts - 14 * 86400, ts), db.waterings(ts - 14 * 86400), {}, flow, 2.0, 855, 317, ts, 14)
        wk = f["ml_week"] or 0
        true = 4.6 - ((wk - 250) / 110) ** 2 - 0.04 * max(0.0, 45 - (f["hum"] or 45)) + rng.gauss(0, 0.35)
        db.add_response(ts, float(min(5, max(1, round(true)))), "simulated", f)
        ts += rng.choice([2, 3]) * 86400
    return sim


def port_free(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # as uvicorn does: a just-closed port is fine
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def running_copy(port):
    """What answers on this port: this app ({version, app_dir, background, ...}), an older copy of it
    ({"version": None}), or None (nothing, or another program)."""
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/ping", timeout=2.0)
        if r.status_code == 200 and r.json().get("app") == "plant-waterer":
            return {**r.json(), "port": port}
        r = httpx.get(f"http://127.0.0.1:{port}/api/settings", timeout=2.0)
        if r.status_code == 200 and "settings" in r.json():
            return {"app": "plant-waterer", "version": None, "background": None, "port": port}
    except (httpx.HTTPError, ValueError):
        pass
    return None


def find_running(host="127.0.0.1"):
    for port in PORTS:
        if not port_free(host, port):
            c = running_copy(port)
            if c and not c.get("sim"):
                return c
    return None


def wait_for(test, seconds):
    end = time.time() + seconds
    while time.time() < end:
        c = find_running()
        if c and test(c):
            return c
        time.sleep(1)
    return None


def this_version(c):
    return c.get("version") == U.current_version() and \
        os.path.realpath(c.get("app_dir") or "") == os.path.realpath(U.APP_DIR)


def start_background(data):
    """Make sure the background copy runs this app folder's version, on port 8765, and wait for it."""
    st = BG.status()
    if BG.needs_update(st):
        logging.info("the background copy was set up for %s port %s: pointing it at this folder",
                     st.get("app_dir"), st.get("port"))
        BG.enable(PORT, data)
    BG.restart()
    return wait_for(this_version, 60)


def open_url(c, no_browser=False):
    url = f"http://localhost:{c['port']}"
    print(f"\n  Plant Waterer is running: opening {url}\n")
    if not no_browser:
        webbrowser.open(url)


def setup_logging(data, background, quiet_file=False):
    """Messages go to the terminal and to <data>/app.log (kept to about 3 MB), so a stop can be explained."""
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    err = logging.StreamHandler()
    err.setFormatter(fmt)
    err.setLevel(logging.WARNING if background and sys.platform == "darwin" else logging.INFO)
    root.addHandler(err)
    if not quiet_file:
        try:
            fh = logging.handlers.RotatingFileHandler(os.path.join(data, "app.log"), maxBytes=1_000_000,
                                                      backupCount=2, encoding="utf-8")
            fh.setFormatter(fmt)
            root.addHandler(fh)
        except OSError:
            pass
    logging.getLogger("httpx").setLevel(logging.WARNING)   # one line per poll is too noisy
    sys.excepthook = lambda *e: logging.critical("the app stopped with an error", exc_info=e)
    threading.excepthook = lambda a: logging.critical("a part of the app stopped with an error",
                                                      exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def open_or_start(a):
    """Before starting a copy: open the one that's already running, or the background copy if it's on.
    Returns True if this process should go on and start the app itself."""
    c = find_running(a.host if a.host != "0.0.0.0" else "127.0.0.1")
    bg = BG.status()
    if c:
        if bg["on"] and c.get("background") is not False and not this_version(c):
            # the background copy runs an older version, or another app folder: start it again with this one
            logging.info("the background copy runs version %s: starting it again with %s", c.get("version") or "(older)",
                         U.current_version())
            try:
                c = start_background(a.data) or find_running() or c
            except RuntimeError as e:
                logging.warning("%s", e)
        open_url(c, a.no_browser)
        return False
    if bg["on"]:                                 # it's meant to run in the background, but isn't answering
        logging.info("the background copy isn't answering: starting it again")
        try:
            c = start_background(a.data)
        except RuntimeError as e:
            c = None
            logging.warning("%s", e)
        if c:
            open_url(c, a.no_browser)
            return False
        if a.open:
            desktop_notify("Plant Waterer didn't start", "The background copy didn't start. Its log is in "
                           f"{os.path.join(a.data, 'app.log')}. Starting a copy without it.")
    if a.open:                                   # the desktop icon: start a copy with no terminal window
        cmd = [sys.executable, "-m", "waterer", "--no-browser", "--here", "--port", str(a.port), "--data", a.data]
        subprocess.Popen(cmd, cwd=U.APP_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        c = wait_for(lambda c: True, 60)
        if c:
            open_url(c, a.no_browser)
        else:
            desktop_notify("Plant Waterer didn't start", f"Its log is in {os.path.join(a.data, 'app.log')}.")
        return False
    return True


def main():
    p = argparse.ArgumentParser(prog="waterer", description="Plant waterer dashboard (ESP32)")
    p.add_argument("--sim", action="store_true", help="use a simulated board (no hardware needed)")
    p.add_argument("--sim-days", type=float, default=30, help="days of made-up history to start with (sim only)")
    p.add_argument("--sim-speed", type=float, default=60, help="simulated seconds per real second (sim only)")
    p.add_argument("--data", default=os.path.expanduser("~/.giga-waterer"), help="where the database is kept")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0 lets other devices on your Wi-Fi open it")
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--background", action="store_true",
                   help="started at login (Setup -> Run in the background): wait for the port instead of opening a window")
    p.add_argument("--open", action="store_true",
                   help="what the desktop icon runs: open the running app, or start it with no terminal window")
    p.add_argument("--install-shortcut", action="store_true", help="add a Plant Waterer icon to the Desktop and apps menu")
    p.add_argument("--remove-shortcut", action="store_true", help="remove that icon")
    p.add_argument("--here", action="store_true", help=argparse.SUPPRESS)   # started by --open: don't look again
    a = p.parse_args()

    os.makedirs(a.data, exist_ok=True)
    if a.install_shortcut or a.remove_shortcut:
        st = shortcut.install() if a.install_shortcut else shortcut.remove()
        print("  Plant Waterer icon: " + (", ".join(st["where"]) if st["installed"] else "removed") + ".")
        if st["installed"] and not st["mac"]:
            print("  If the Desktop icon asks, right-click it and choose Allow Launching.")
        return
    setup_logging(a.data, a.background, quiet_file=a.sim)

    if not a.sim and not a.background and not a.here:
        if not open_or_start(a):
            return

    if a.sim:
        path = os.path.join(a.data, "simulator.db")
        if os.path.exists(path):
            os.remove(path)                      # a fresh simulation every time
        db = DB(path)
        logging.info("making %.0f days of simulated history...", a.sim_days)
        sim = backfill(db, a.sim_days)
        sim.clock = Clock(speed=a.sim_speed, start=sim.t)
        service = Service(db, sim, sim.clock, sim=True)
        service.refit()
    else:
        db = DB(os.path.join(a.data, "waterer.db"))
        service = Service(db, None, Clock())
        s = service.settings
        if s["device_host"]:
            service.device = HttpDevice(s["device_host"], s["api_key"])

    service.background_proc = a.background
    service.data_dir = a.data
    plugins.setup(a.data)
    service.port = a.port
    if not a.sim:
        if shortcut.refresh_if_moved():
            logging.info("pointed the desktop icon at this app folder")
    if a.background:
        # another copy of this app has the port (started in a terminal): take over when it stops.
        # A different program has it: use the next free port (the desktop icon still finds it).
        port, waited = a.port, False
        while not port_free(a.host, port):
            if running_copy(port):
                if not waited:
                    logging.info("another copy of the app is running on port %d; waiting to take over", port)
                    waited = True
                time.sleep(5)
            elif port < a.port + 19:
                logging.warning("port %d is used by another program: using %d", port, port + 1)
                port += 1
            else:
                time.sleep(30)
                port = a.port
        a.port = service.port = port
        try:
            if BG.refresh_own(a.port, a.data):
                logging.info("updated the background copy's settings to this version's")
        except OSError as e:
            logging.warning("couldn't update the background copy's settings: %s", e)
        if BG.kind() == "systemd" and BG.linger() is False:    # set up by an older version: keep it after logout too
            if BG.keep_after_logout(first_time_only=True):
                logging.info("the background copy now keeps running after you log out")
        logging.info("Plant Waterer %s running in the background: http://localhost:%d", U.current_version(), port)
        runlog.start(a.data, port, U.current_version())
        threading.Thread(target=runlog.watchdog, args=(port,), kwargs={"every": float(os.environ.get(
            "WATERER_SELFCHECK_S", 60))}, daemon=True, name="self-check").start()
        uvicorn.run(create_app(service), host=a.host, port=port, log_level="warning")
        return

    # a port taken by something else? use the next free one
    port = a.port
    for _ in range(20):
        if port_free(a.host, port):
            break
        port += 1
    a.port = port
    service.port = port
    url = f"http://{'localhost' if a.host in ('127.0.0.1', '0.0.0.0') else a.host}:{a.port}"
    print(f"\n  Plant Waterer is running: open {url}\n  Press Ctrl+C to stop.\n")
    if not a.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(service), host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
