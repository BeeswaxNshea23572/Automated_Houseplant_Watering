"""The web app: JSON API plus the dashboard page."""

import asyncio
import contextlib
import csv
import io
import os
import time

import plotly
from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import model as M
from .device import DeviceError

HERE = os.path.dirname(__file__)
PLOTLY_JS = os.path.join(os.path.dirname(plotly.__file__), "package_data", "plotly.min.js")


def create_app(service):
    @contextlib.asynccontextmanager
    async def lifespan(app):
        service.task = asyncio.create_task(service.run_forever())
        yield
        service.task.cancel()
        if service.auto_wifi is not None:      # closed mid-setup: put this computer back on its own Wi-Fi
            with contextlib.suppress(Exception):
                await service.setup_leave()
        if service.device:
            await service.device.close()

    app = FastAPI(title="Plant Waterer", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")

    @app.exception_handler(DeviceError)
    async def device_error(request: Request, exc: DeviceError):
        return JSONResponse({"error": str(exc)}, status_code=503)

    @app.exception_handler(ValueError)
    async def value_error(request: Request, exc: ValueError):
        return JSONResponse({"error": str(exc)}, status_code=400)

    @app.get("/")
    async def index():
        return FileResponse(os.path.join(HERE, "static", "index.html"))

    @app.get("/plotly.min.js")
    async def plotly_js():
        return FileResponse(PLOTLY_JS, media_type="application/javascript")

    # ------------------------------------------------------------------ live view
    @app.get("/api/live")
    async def live():
        s = service.settings
        ws = service.db.waterings(service.clock.now() - 30 * 86400)
        recent = list(service.recent)[-400:]
        return {
            "now": service.clock.now(), "sim": service.sim, "connected": service.connected,
            "error": service.error, "status": service.status, "controller": s["controller"],
            "calib": {"air": s["air"], "water": s["water"], "wet_target": s["wet_target"],
                      "dry_soil": s["dry_soil"], "wet_soil": s["wet_soil"], "suggest_dry": service.suggest_dry()},
            "configured": bool(s["device_host"]) or service.sim, "finding": service.finding,
            "host": s["device_host"], "setup_ap": service.setup_ap, "wifi_sent": service.wifi_sent,
            "setup_fail": service.setup_fail, "firmware": service.firmware_state(),
            "auto_wifi": {"available": bool(service.wifi_backend), "active": service.auto_wifi is not None,
                          "home": (service.auto_wifi or {}).get("home")},
            "board": (service.status or {}).get("board", "giga") if service.connected and not service.sim else None,
            "rec": service.recommendation(), "recent": recent,
            "last_watering": ws[-1] if ws else None,
            "alerts": service.db.alerts(),
        }

    @app.get("/api/history")
    async def history(hours: float = 168):
        now = service.clock.now()
        rows = service.db.readings(now - hours * 3600)
        step = max(1, len(rows) // 3000)
        rows = rows[::step]
        s = service.settings
        return {"readings": rows, "waterings": service.db.waterings(now - hours * 3600),
                "adjustments": [{"ts": a["ts"], "kind": a["kind"], "pct": a["pct"], "source": a["source"]}
                                for a in service.db.adjustments() if a["ts"] >= now - hours * 3600],
                "dry": s["controller"]["dry"], "wet_target": s["wet_target"], "dry_soil": s["dry_soil"],
                "calib": {"air": s["air"], "water": s["water"]}}

    @app.get("/api/correlations")
    async def correlations(days: float = 30):
        now = service.clock.now()
        rows = service.db.readings(now - days * 86400)
        ws = service.db.waterings(now - days * 86400 - 86400)
        return await asyncio.to_thread(M.correlations, rows, ws)

    # ------------------------------------------------------------------ model
    @app.get("/api/model")
    async def get_model():
        return {"model": service.db.latest_model(), "history": service.db.model_history(),
                "rec": service.recommendation(), "controller": service.settings["controller"],
                "labels": M.LABELS}

    @app.post("/api/model/refit")
    async def refit():
        snap = await asyncio.to_thread(service.refit)
        return {"ok": True, "ts": snap["ts"]}

    @app.post("/api/model/apply")
    async def apply_rec():
        done = await asyncio.to_thread(service.apply_recommendation)
        return {"applied": done, "controller": service.settings["controller"]}

    # ------------------------------------------------------------------ pump
    @app.post("/api/pump/hold")
    async def pump_hold(body: dict = Body(default={})):
        return await service.cmd("hold", int(body.get("dir", 1)))

    @app.post("/api/pump/stop")
    async def pump_stop():
        return await service.cmd("stop")

    @app.post("/api/pump/run")
    async def pump_run(body: dict = Body(...)):
        secs = max(0.5, min(120.0, float(body.get("seconds", 5))))
        return await service.cmd("run", int(secs * 1000), int(body.get("dir", 1)))

    @app.post("/api/reset")
    async def reset():
        return await service.cmd("reset")

    # ------------------------------------------------------------------ baselines, hand watering, sensor test
    @app.post("/api/calibrate")
    async def calibrate(body: dict = Body(...)):
        return service.calibrate(str(body.get("point")))

    @app.get("/api/calib_log")
    async def calib_log():
        return {"log": service.db.get_setting("calib_log", []) or []}

    @app.post("/api/watered")
    async def watered(body: dict = Body(default={})):
        return service.hand_watered(str(body.get("note", "")))

    @app.get("/api/sensors")
    async def sensors():
        """A fresh reading straight from the board, for the sensor test table."""
        st = await service.cmd("status")
        return {"ts": time.time(), "status": st, "calib": {"air": service.settings["air"], "water": service.settings["water"]}}

    @app.post("/api/wifi/forget")
    async def wifi_forget():
        if service.device is None:
            raise DeviceError("No plant waterer connected.")
        async with service.lock:
            res = await service.device.wifi_forget()
        return res

    # ------------------------------------------------------------------ settings
    @app.get("/api/settings")
    async def get_settings():
        return {"settings": service.settings, "sim": service.sim}

    @app.post("/api/settings")
    async def set_settings(body: dict = Body(...)):
        return {"settings": service.save_settings(dict(body))}

    @app.get("/api/scan")
    async def do_scan():
        return await service.find_now()

    @app.post("/api/firmware/update")
    async def firmware_update():
        """Send the ESP32 program that came with the app to the board over Wi-Fi."""
        return await service.update_firmware()

    @app.post("/api/setup/start")
    async def setup_start():
        """Put this computer on the plant waterer's setup Wi-Fi and return the networks it can see."""
        return await service.setup_start()

    @app.post("/api/setup/leave")
    async def setup_leave():
        """Cancel: put this computer back on its own Wi-Fi."""
        return await service.setup_leave()

    @app.post("/api/device_wifi")
    async def device_wifi(body: dict = Body(...)):
        """Send home Wi-Fi details to a board in setup mode (this computer is on Plant-Waterer-Setup)."""
        return await service.send_wifi(str(body.get("ssid", "")), str(body.get("password", "")))

    # ------------------------------------------------------------------ feedback
    @app.post("/api/adjust")
    async def adjust(body: dict = Body(...)):
        kind = body.get("kind")
        pct = float(body.get("pct", 0))
        if kind not in ("amount", "frequency") or pct == 0 or not -80 <= pct <= 300:
            raise ValueError("kind must be amount or frequency, and the percentage between -80 and 300")
        return await asyncio.to_thread(service.adjust, kind, pct, str(body.get("note", ""))[:500])

    @app.get("/api/adjustments")
    async def adjustments():
        return {"adjustments": service.db.adjustments(), "preference": M.preference(service.db.adjustments()),
                "eval_days": service.settings["eval_days"]}

    @app.post("/api/adjustments/{aid}/outcome")
    async def outcome(aid: int, body: dict = Body(...)):
        oc = body.get("outcome")
        if oc not in ("success", "failure", None):
            raise ValueError("outcome must be success, failure or null")
        service.db.x("UPDATE adjustments SET outcome=?, outcome_ts=?, outcome_note=? WHERE id=?",
                     (oc, service.clock.now(), str(body.get("note", ""))[:500], aid))
        return {"ok": True}

    # ------------------------------------------------------------------ alerts
    @app.get("/api/alerts")
    async def alerts(all: bool = False):
        return {"alerts": service.db.alerts(include_acked=all)}

    @app.post("/api/alerts/ack")
    async def ack(body: dict = Body(default={})):
        service.db.ack_alert(body.get("id"))
        return {"ok": True}

    # ------------------------------------------------------------------ export and simulator
    @app.get("/api/export.csv")
    async def export():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["time", "soil", "temp_c", "humidity_pct", "state", "pumping"])
        for r in service.db.readings(0):
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["ts"])), r["soil"], r["temp"],
                        r["hum"], r["state"], r["pumping"]])
        return PlainTextResponse(buf.getvalue(), media_type="text/csv",
                                 headers={"Content-Disposition": "attachment; filename=waterer-readings.csv"})

    @app.post("/api/sim/empty")
    async def sim_empty(body: dict = Body(...)):
        if not service.sim:
            raise ValueError("only in simulator mode")
        service.device.plant.true_per_s = 0.0 if body.get("on") else 6.0
        return {"empty": service.device.plant.true_per_s == 0.0}

    return app
