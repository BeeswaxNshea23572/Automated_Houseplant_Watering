"""The web app: JSON API plus the dashboard page."""

import asyncio
import contextlib
import hashlib
import logging
import os
import signal
import time

import plotly
from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import background as BG
from . import export as X
from . import health as H
from . import model as M
from . import plugins as PL
from . import runlog
from . import shortcut as SC
from . import updater as U
from .device import DeviceError
from .service import caps

HERE = os.path.dirname(__file__)
PLOTLY_JS = os.path.join(os.path.dirname(plotly.__file__), "package_data", "plotly.min.js")


def create_app(service):
    @contextlib.asynccontextmanager
    async def lifespan(app):
        service.task = asyncio.create_task(service.run_forever())
        service.auto_task = asyncio.create_task(service.auto_update_forever())
        yield
        if service.background_proc:
            runlog.stop(clean=True)              # quit, logged out, shut down or turned off: not unexpected
        service.task.cancel()
        service.auto_task.cancel()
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
        """The page, with each script and style sheet's address tagged by its contents, so a browser
        that saved an older version (before an update) always loads the new one."""
        static = os.path.join(HERE, "static")
        with open(os.path.join(static, "index.html"), encoding="utf-8") as f:
            page = f.read()
        for name in ("style.css", "app.js", "climates.js"):
            with open(os.path.join(static, name), "rb") as f:
                tag = hashlib.sha1(f.read()).hexdigest()[:10]
            page = page.replace(f'"/static/{name}"', f'"/static/{name}?v={tag}"')
        return HTMLResponse(page, headers={"Cache-Control": "no-cache"})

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
            "board": (service.status or {}).get("board", "esp32") if service.connected and not service.sim else None,
            "caps": caps(service.status) if service.connected else None, "calib_copy": service.calib_state(),
            "wifi_note": service.wifi_note, "wifi_changing": service.wifi_change is not None,
            "unbaking": service.unbaking,
            "wifi_saved": service.secrets.names(), "wifi_saved_in": service.secrets.kind(),   # names only, never passwords
            "plan": s["plan"], "plant": s["plant"], "flow": service.flow(), "flow_run": service.flow_run,
            "last_response": (service.db.q("SELECT ts, score FROM responses ORDER BY ts DESC LIMIT 1") or [None])[0],
            "reminder_days": s["response_reminder_days"], "background_proc": service.background_proc,
            "rec": service.recommendation(), "recent": recent,
            "last_watering": ws[-1] if ws else None,
            "last_ok_s": (time.time() - service.last_ok) if service.last_ok else None,
            "fail_s": (time.time() - service.fail_since) if service.fail_since else None,
            "alerts": service.db.alerts(), "app_version": U.current_version(),
        }

    @app.get("/api/history")
    async def history(hours: float = 168):
        now = service.clock.now()
        rows = service.db.readings(now - hours * 3600)
        rec = [r for r in service.recent if r["ts"] >= now - hours * 3600]
        if hours <= 2 and rec:                   # short views: the readings of the last hour every few seconds
            rows = [r for r in rows if r["ts"] < rec[0]["ts"]] + \
                   [{k: r.get(k) for k in ("ts", "soil", "temp", "hum", "state", "pumping")} for r in rec]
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
        limit = caps(service.status)["run_max_s"] if service.status else 120
        secs = max(0.5, min(limit, float(body.get("seconds", 5))))
        return await service.cmd("run", int(secs * 1000), int(body.get("dir", 1)))

    @app.post("/api/pump/volume")
    async def pump_volume(body: dict = Body(...)):
        return await service.pump_volume(float(body.get("ml", 0)), int(body.get("dir", 1)))

    # ------------------------------------------------------------------ pump flow calibration
    @app.get("/api/flow")
    async def flow():
        return {"points": service.db.flows(), "flow": service.flow(), "run": service.flow_run,
                "speed": service.settings["controller"]["speed"]}

    @app.post("/api/flow/start")
    async def flow_start(body: dict = Body(default={})):
        return await service.flow_start(int(body.get("dir", 1)))

    @app.post("/api/flow/stop")
    async def flow_stop(body: dict = Body(default={})):
        ml = body.get("ml")
        return await service.flow_stop(float(ml) if ml else None)

    @app.post("/api/flow/add")
    async def flow_add(body: dict = Body(...)):
        return service.flow_add(float(body.get("secs", 0)), float(body.get("ml", 0)), jug_run=bool(body.get("jug_run")))

    @app.delete("/api/flow/{fid}")
    async def flow_delete(fid: int):
        return service.flow_delete(fid)

    # ------------------------------------------------------------------ plant, plan, responses, health model
    @app.post("/api/plant")
    async def plant(body: dict = Body(...)):
        s = service.save_settings({"plant": dict(body)})
        service.health_cache = None
        return {"plant": s["plant"], "defaults": H.default_plan(s["plant"]["soil_l"]), "types": H.plant_type_plans(s["plant"]["soil_l"])}

    @app.post("/api/plan")
    async def plan(body: dict = Body(...)):
        s = service.save_plan(dict(body))
        return {"plan": s["plan"], "controller": s["controller"]}

    @app.get("/api/responses")
    async def responses():
        return {"responses": service.db.responses()}

    @app.post("/api/response")
    async def add_response(body: dict = Body(...)):
        return await asyncio.to_thread(service.add_response, body.get("score"), str(body.get("note", "")))

    @app.delete("/api/response/{rid}")
    async def delete_response(rid: int):
        return service.delete_response(rid)

    @app.get("/api/health")
    async def health():
        return await asyncio.to_thread(service.health)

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
        ml = body.get("ml")
        return service.hand_watered(str(body.get("note", "")), float(ml) if ml else None)

    @app.get("/api/baselines")
    async def baselines():
        return service.baselines_state()

    @app.post("/api/baseline")
    async def baseline(body: dict = Body(...)):
        return await service.record_baseline(str(body.get("kind")), int(body.get("seconds", 10)))

    @app.get("/api/sensors")
    async def sensors():
        """A fresh reading straight from the board, for the sensor test table."""
        st = await service.cmd("status")
        return {"ts": time.time(), "status": st, "calib": {"air": service.settings["air"], "water": service.settings["water"]}}

    @app.post("/api/key")
    async def change_key(body: dict = Body(...)):
        """A new key for the plant waterer, set on the board and in the app together."""
        return await service.change_key(str(body.get("new", "")))

    @app.post("/api/clear_local")
    async def clear_local():
        """Delete this computer's readings, waterings, scores, alerts and settings (not how to reach the board)."""
        return service.clear_local()

    @app.get("/api/wifi/networks")
    async def wifi_networks(rescan: int = 0):
        return await asyncio.to_thread(service.wifi_networks, bool(rescan))

    # ------------------------------------------------------------------ running in the background
    @app.get("/api/background")
    async def background():
        return await asyncio.to_thread(service.background_state)

    @app.post("/api/background")
    async def set_background(body: dict = Body(...)):
        return await asyncio.to_thread(service.set_background, bool(body.get("on")))

    @app.get("/api/ping")
    async def ping():
        """Is this the plant waterer app, which version, and from which folder (the desktop icon asks)."""
        return {"app": "plant-waterer", "version": U.current_version(), "app_dir": U.APP_DIR,
                "background": service.background_proc, "sim": service.sim, "pid": os.getpid()}

    @app.post("/api/app/quit")
    async def app_quit():
        """The Quit button: stop the app on this computer, this copy and the background copy (which stays set up and
        starts again from the Plant Waterer icon, or by itself after a restart)."""
        stopped_bg = False if service.sim else await asyncio.to_thread(BG.stop_now)
        if service.background_proc and not stopped_bg:
            raise ValueError("Couldn't stop the background copy. To stop it for good, untick Run in the background (1 Setup).")
        if not service.background_proc:          # the background copy is stopped by systemd or launchd instead
            asyncio.get_running_loop().call_later(0.8, os.kill, os.getpid(), signal.SIGINT)
        logging.getLogger("waterer").info("quit from the page")
        return {"ok": True}

    @app.get("/api/shortcut")
    async def shortcut_state():
        return await asyncio.to_thread(SC.status)

    @app.post("/api/shortcut")
    async def shortcut_set(body: dict = Body(...)):
        if service.sim:
            raise ValueError("Not in the simulator: start the real app to add its icon.")
        return await asyncio.to_thread(SC.install if body.get("on") else SC.remove)

    @app.post("/api/background/linger")
    async def background_linger():
        return await asyncio.to_thread(service.keep_after_logout)

    @app.post("/api/background/handover")
    async def handover():
        """This copy (started in a terminal) stops; the background copy takes over within seconds."""
        if service.background_proc:
            raise ValueError("This is already the background copy.")
        asyncio.get_running_loop().call_later(0.8, os.kill, os.getpid(), signal.SIGINT)
        return {"ok": True}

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

    @app.get("/api/plant_types")
    async def plant_types():
        return {"types": H.PLANT_TYPES}

    @app.post("/api/connect")
    async def connect(body: dict = Body(default={})):
        """The Connect box: find it, give it a Wi-Fi (setup mode) or move it to another one, else the likeliest problem."""
        return await service.connect(str(body.get("ssid", "")), str(body.get("password", "")))

    # ------------------------------------------------------------------ updating the app itself
    app_check = {"r": None}
    app_lock = asyncio.Lock()

    @app.get("/api/app/version")
    async def app_version(fresh: int = 0):
        """This app's version and, at most every 6 hours unless fresh=1, the newest one on GitHub."""
        r = app_check["r"]
        if fresh or r is None or time.time() - r["checked"] > 6 * 3600 or r["current"] != U.current_version():
            r = await asyncio.to_thread(U.check)
            app_check["r"] = r
        return {**r, "auto_update": service.settings["auto_update"], "auto_last": service.db.get_setting("auto_update_last", None),
                "sim": service.sim}

    @app.post("/api/app/update")
    async def app_update():
        """Download the newest app and copy it over this folder. Data in ~/.giga-waterer is never touched."""
        if app_lock.locked():
            raise ValueError("An update is already running.")
        async with app_lock:
            res = await asyncio.to_thread(U.apply, service.data_dir)
        app_check["r"] = None
        return res

    @app.post("/api/app/restart")
    async def app_restart():
        """Start the (updated) app again in this same process: same port, same options."""
        with contextlib.suppress(Exception):
            service.db.con.commit()
        asyncio.get_running_loop().call_later(0.8, U.restart)
        return {"ok": True}

    # ------------------------------------------------------------------ the model plugin
    def plugin_changed(res):
        service.health_cache = None
        return res

    @app.get("/api/model/plugin")
    async def model_plugin():
        return await asyncio.to_thread(PL.info)

    @app.post("/api/model/plugin/check")
    async def model_plugin_check():
        """The newest model on GitHub (read, not run)."""
        return await asyncio.to_thread(PL.check_cloud)

    @app.post("/api/model/plugin/update")
    async def model_plugin_update():
        """Download the newest model, check and test it, then use it. The one before is kept for Go back."""
        return plugin_changed(await asyncio.to_thread(PL.update_from_cloud))

    @app.post("/api/model/plugin/install")
    async def model_plugin_install(body: dict = Body(...)):
        """A model file someone sent you: checked and tested before it's used."""
        text = body.get("source")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Choose a model file (.py) first.")
        return plugin_changed(await asyncio.to_thread(PL.install, text, "from a file"))

    @app.post("/api/model/plugin/back")
    async def model_plugin_back():
        return plugin_changed(await asyncio.to_thread(PL.go_back))

    @app.get("/api/model/plugin/file")
    async def model_plugin_file():
        name, text = await asyncio.to_thread(PL.source)
        return PlainTextResponse(text, media_type="text/x-python; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/model/plugin/propose")
    async def model_plugin_propose():
        return await asyncio.to_thread(PL.proposal)

    @app.post("/api/firmware/update")
    async def firmware_update():
        """Send the ESP32 program that came with the app to the board over Wi-Fi."""
        return await service.update_firmware()

    @app.post("/api/setup/leave")
    async def setup_leave():
        """Cancel: put this computer back on its own Wi-Fi."""
        return await service.setup_leave()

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
    async def export(start: float = 0, end: float = 0, what: str = "readings,waterings,scores"):
        """The Dashboard's download: readings, pump runs, hand waterings and plant scores from start to end."""
        end = end or service.clock.now() + 60
        if end <= start:
            return JSONResponse({"error": "The end must be after the start."}, status_code=400)
        parts = tuple(w for w in what.split(",") if w in X.WHAT) or X.WHAT
        text, _ = X.csv_text(service, start, end, parts)
        return PlainTextResponse(text, media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="{X.filename(service, start, end)}"'})

    @app.get("/api/export/count")
    async def export_count(start: float = 0, end: float = 0, what: str = "readings,waterings,scores"):
        end = end or service.clock.now() + 60
        parts = tuple(w for w in what.split(",") if w in X.WHAT) or X.WHAT
        first = service.db.q("SELECT MIN(ts) AS t FROM readings")[0]["t"]
        return {"rows": len(X.rows(service, start, end, parts)) if end > start else 0, "first": first,
                "now": service.clock.now()}

    @app.post("/api/sim/empty")
    async def sim_empty(body: dict = Body(...)):
        if not service.sim:
            raise ValueError("only in simulator mode")
        service.device.plant.true_per_s = 0.0 if body.get("on") else 6.0
        return {"empty": service.device.plant.true_per_s == 0.0}

    return app
