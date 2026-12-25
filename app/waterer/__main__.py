"""Start the app:  python -m waterer            (the real board: the ESP32 plant waterer)
                  python -m waterer --sim      (simulated board with made-up history)"""

import argparse
import logging
import os
import random
import socket
import threading
import time
import webbrowser

import httpx
import uvicorn

from . import health as H
from .db import DB
from . import plugins
from .device import Clock, HttpDevice, ManualClock, SimBoard
from .server import create_app
from .service import Service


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


def already_us(port):
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/settings", timeout=1.5)
        return r.status_code == 200 and "settings" in r.json()
    except (httpx.HTTPError, ValueError):
        return False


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

    service.background_proc = a.background
    service.data_dir = a.data
    plugins.setup(a.data)
    service.port = a.port
    if a.background:                             # a copy started in a terminal has the port: take over when it stops
        waited = False
        while not port_free(a.host, a.port):
            if not waited:
                logging.info("another copy of the app is running on port %d; waiting to take over", a.port)
                waited = True
            time.sleep(5)
        logging.info("Plant Waterer running in the background: http://localhost:%d", a.port)
        uvicorn.run(create_app(service), host=a.host, port=a.port, log_level="warning")
        return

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
    service.port = port
    url = f"http://{'localhost' if a.host in ('127.0.0.1', '0.0.0.0') else a.host}:{a.port}"
    print(f"\n  Plant Waterer is running: open {url}\n  Press Ctrl+C to stop.\n")
    if not a.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(service), host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
