"""Start the app:  python -m waterer            (the real board: ESP32 or GIGA)
                  python -m waterer --sim      (simulated board with made-up history)"""

import argparse
import logging
import os
import socket
import threading
import time
import webbrowser

import httpx
import uvicorn

from .db import DB
from .device import Clock, HttpDevice, ManualClock, SimGiga
from .server import create_app
from .service import Service


def backfill(db, days, seed=1):
    """Make `days` of simulated history, then hand back the simulated board to keep running live."""
    end = time.time()
    clock = ManualClock(end - days * 86400)
    sim = SimGiga(clock, seed=seed)
    db.set_setting("boot", sim.boot)
    last_seq = 0
    t = clock.t
    rows = []
    while t < end:
        t += 60
        clock.t = t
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
    return sim


def port_free(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # as uvicorn does: a just-closed port is fine
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def already_us(port):
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/settings", timeout=1.5)
        return r.status_code == 200 and "settings" in r.json()
    except (httpx.HTTPError, ValueError):
        return False


def main():
    p = argparse.ArgumentParser(prog="waterer", description="Plant waterer dashboard (ESP32 or GIGA)")
    p.add_argument("--sim", action="store_true", help="use a simulated board (no hardware needed)")
    p.add_argument("--sim-days", type=float, default=30, help="days of made-up history to start with (sim only)")
    p.add_argument("--sim-speed", type=float, default=60, help="simulated seconds per real second (sim only)")
    p.add_argument("--data", default=os.path.expanduser("~/.giga-waterer"), help="where the database is kept")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0 lets other devices on your Wi-Fi open it")
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)   # one line per poll is too noisy
    os.makedirs(a.data, exist_ok=True)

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

    # already running (double-clicked twice)? just open it. Port taken by something else? use the next free one.
    port = a.port
    for _ in range(20):
        if port_free(a.host, port):
            break
        if already_us(port):
            url = f"http://localhost:{port}"
            print(f"\n  Plant Waterer is already running: opening {url}\n")
            if not a.no_browser:
                webbrowser.open(url)
            return
        port += 1
    a.port = port
    url = f"http://{'localhost' if a.host in ('127.0.0.1', '0.0.0.0') else a.host}:{a.port}"
    print(f"\n  Plant Waterer is running: open {url}\n  Press Ctrl+C to stop.\n")
    if not a.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(service), host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
