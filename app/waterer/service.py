"""The background service: polls the GIGA, logs data, refits the model, checks pump runs, raises alerts."""

import asyncio
import collections
import copy
import ipaddress
import logging
import platform
import shutil
import socket
import subprocess
import time

import httpx

from . import model as M
from .device import DeviceError, HttpDevice

log = logging.getLogger("waterer")

DEFAULTS = {
    "device_host": "",
    "api_key": "plants",
    "poll_s": 3,               # how often to ask the GIGA for a reading (real seconds)
    "store_every_s": 60,       # how often a reading is saved
    "retention_days": 90,      # older data is deleted (max 90)
    "refit_hours": 6,          # how often the model refits
    "eval_days": 7,            # how long to watch an adjustment before judging it
    "auto_apply": False,       # let the model change pump time / hold time by itself
    "air": 855,                # soil reading in air (bone dry)
    "water": 317,              # soil reading in water
    "wet_target": 470,         # reading a good watering should reach
    "check_min": 30,           # minutes after a pump run to check the soil got wetter
    "min_drop": 8,             # smallest drop in the reading that counts as "wetter"
    "offline_alert_min": 5,    # alert if the GIGA can't be reached for this long
    "desktop_notify": True,    # pop-up notifications from the operating system
    "dry_soil": 0,             # your recorded "this is dry" reading (0 = not recorded yet)
    "wet_soil": 0,             # your recorded "just watered" reading
    "auto_find": True,         # look for the GIGA on the network when it isn't answering
    "controller": {"dry": 640, "hold_min": 0.0, "pump_s": 30.0, "soak_min": 5.0, "speed": 255,
                   "max_temp": 35.0, "max_tries": 3, "auto": True},
}

LIMITS = {"dry": (100, 1023), "hold_min": (0, 7 * 24 * 60), "pump_s": (1, 120), "soak_min": (1, 360),
          "speed": (60, 255), "max_temp": (5, 60), "max_tries": (1, 10)}


def device_params(ctrl):
    return {"dry": int(ctrl["dry"]), "hold_ms": int(ctrl["hold_min"] * 60000), "pump_ms": int(ctrl["pump_s"] * 1000),
            "soak_ms": int(ctrl["soak_min"] * 60000), "speed": int(ctrl["speed"]),
            "max_temp": float(ctrl["max_temp"]), "max_tries": int(ctrl["max_tries"]), "auto": bool(ctrl["auto"])}


def same_cfg(want, have):
    for k, v in want.items():
        h = have.get(k)
        if h is None:
            return False
        if isinstance(v, bool):
            if bool(h) != v:
                return False
        elif abs(float(h) - float(v)) > 0.05:
            return False
    return True


def desktop_notify(title, message):
    try:
        if platform.system() == "Darwin":
            esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.Popen(["osascript", "-e", f'display notification "{esc(message)}" with title "{esc(title)}"'])
        elif shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-u", "critical", "-a", "GIGA Waterer", title, message])
    except OSError as e:
        log.warning("desktop notification failed: %s", e)


class Service:
    def __init__(self, db, device, clock, sim=False):
        self.db = db
        self.device = device
        self.clock = clock
        self.sim = sim
        self.status = None
        self.connected = False
        self.error = "starting"
        self.last_ok = None
        self.fail_since = None
        self.boot = None
        self.last_uptime = None
        self.last_store = 0.0
        self.last_prune = 0.0
        self.recent = collections.deque(maxlen=1200)
        self.lock = asyncio.Lock()
        self.task = None
        self.refit_running = False
        self.next_find = 0.0
        self.finding = False
        self.found_note = None

    # ------------------------------------------------------------------ settings
    @property
    def settings(self):
        s = copy.deepcopy(DEFAULTS)
        stored = self.db.get_setting("settings", {}) or {}
        ctrl = stored.pop("controller", {})
        s.update(stored)
        s["controller"].update(ctrl)
        return s

    def save_settings(self, patch):
        cur = self.settings
        old_host, old_key = cur["device_host"], cur["api_key"]
        ctrl_patch = patch.pop("controller", None) or {}
        for k, v in patch.items():
            if k in DEFAULTS and k != "controller":
                cur[k] = type(DEFAULTS[k])(v) if not isinstance(DEFAULTS[k], bool) else bool(v)
        cur["retention_days"] = max(1, min(90, cur["retention_days"]))
        for k, v in ctrl_patch.items():
            if k in cur["controller"]:
                if k == "auto":
                    cur["controller"][k] = bool(v)
                else:
                    lo, hi = LIMITS[k]
                    cur["controller"][k] = max(lo, min(hi, float(v)))
        cur["controller"]["dry"] = int(cur["controller"]["dry"])
        cur["controller"]["speed"] = int(cur["controller"]["speed"])
        cur["controller"]["max_tries"] = int(cur["controller"]["max_tries"])
        self.db.set_setting("settings", cur)
        if not self.sim and (cur["device_host"] != old_host or cur["api_key"] != old_key):
            self.device = HttpDevice(cur["device_host"], cur["api_key"]) if cur["device_host"] else None
            self.boot = None
        return cur

    # ------------------------------------------------------------------ alerts
    def alert(self, kind, title, message, ref=None):
        aid = self.db.add_alert(self.clock.now(), kind, title, message, ref)
        if aid is not None:
            log.warning("ALERT %s: %s", title, message)
            if self.settings["desktop_notify"]:
                desktop_notify(title, message)
        return aid

    def check_pump_effect(self, now):
        """Did each forward pump run actually make the soil wetter? Alert if not."""
        s = self.settings
        window = s["check_min"] * 60
        done_upto = self.db.get_setting("checked_upto", 0.0)
        runs = [w for w in self.db.waterings(since=done_upto + 1e-6)
                if w["ts_end"] + window <= now]
        if not runs:
            return
        resp = (self.db.latest_model() or {}).get("response") or {}
        for w in runs:
            if w["dir"] > 0 and w["dur_s"] >= 3:
                before_rows = self.db.readings(w["ts_start"] - 900, w["ts_start"])
                after_rows = self.db.readings(w["ts_end"] + window - 600, w["ts_end"] + window + 1)
                before = [r["soil"] for r in before_rows if r["soil"] is not None]
                after = [r["soil"] for r in after_rows if r["soil"] is not None]
                b = sum(before) / len(before) if before else w["soil_before"]
                if b is not None and after:
                    a = sum(after) / len(after)
                    drop = b - a
                    expected = resp["per_s"] * w["dur_s"] if resp.get("per_s") else None
                    need = max(s["min_drop"], 0.25 * expected) if expected else s["min_drop"]
                    if drop < need:
                        when = time.strftime("%a %H:%M", time.localtime(w["ts_start"]))
                        exp = f" (a run this long usually lowers it by about {expected:.0f})" if expected else ""
                        self.alert(
                            "no_wetting", "Pumping didn't wet the soil",
                            f"The pump ran {w['dur_s']:.0f} s on {when}, but {s['check_min']} min later the soil "
                            f"reading went from {b:.0f} to {a:.0f}{exp}. Check: is the water bag empty? Has a tube "
                            f"come off the pump or out of the pot? Is the pump running backwards (swap its two "
                            f"wires on OUT1/OUT2)? Is the soil sensor still pushed into the soil?",
                            ref=f"{w['boot']}:{w['seq']}")
            done_upto = max(done_upto, w["ts_end"])
        self.db.set_setting("checked_upto", done_upto)

    # ------------------------------------------------------------------ polling
    async def run_forever(self):
        while True:
            try:
                await self.tick()
            except Exception:                      # keep going whatever happens
                log.exception("poll failed")
            await asyncio.sleep(max(0.5, float(self.settings["poll_s"])))

    async def tick(self):
        s = self.settings
        now = self.clock.now()
        if self.device is None:
            self.connected = False
            self.error = self.found_note or "Looking for the GIGA on your network..."
            await self.auto_find()
            return
        try:
            async with self.lock:
                st = await self.device.status()
        except DeviceError as e:
            self._offline(str(e), now)
            if time.time() - (self.fail_since or time.time()) > 45:
                await self.auto_find()           # it may have a new address after a router restart
            return
        real_now = time.time()
        if self.fail_since and real_now - self.fail_since > 60:
            log.info("GIGA back online")
        self.connected, self.error, self.last_ok, self.fail_since = True, None, real_now, None
        self.status = st
        up = st["uptime_ms"] / 1000

        # which boot of the GIGA is this? (its event numbers restart after a reset)
        stored = self.db.get_setting("boot", None)
        if self.boot is None or self.last_uptime is None or up < self.last_uptime:
            est = now - up
            self.boot = stored if (stored and abs(stored - est) < 120 * self.clock.speed) else est
            self.db.set_setting("boot", self.boot)
        self.last_uptime = up

        # log pump runs
        since = self.db.max_seq(self.boot)
        if st["last_seq"] > since:
            async with self.lock:
                ev = await self.device.events(since)
            up_e = ev["uptime_ms"]
            for e in ev["events"]:
                ts_end = now - (up_e - e["end_ms"]) / 1000
                dur = e["dur_ms"] / 1000
                self.db.add_watering(self.boot, e["seq"], ts_end - dur, ts_end, dur, e["dir"], e["src"],
                                     e["soil_before"])

        # keep the GIGA's settings in step with the app's
        want = device_params(s["controller"])
        if not same_cfg(want, st.get("cfg", {})):
            async with self.lock:
                self.status = await self.device.config(**want)

        # save readings
        self.recent.append({"ts": now, "soil": st["soil"], "soil_raw": st.get("soil_raw"), "temp": st["temp"],
                            "hum": st["hum"], "pumping": st["pumping"], "rssi": st.get("rssi"), "state": st["state"]})
        if now - self.last_store >= s["store_every_s"]:
            self.db.add_reading(now, st["soil"], st["temp"], st["hum"], st["state"], st["pumping"])
            self.last_store = now

        if st["state"] == "lockout":
            self.alert("lockout", "Watering stopped: soil still dry",
                       f"The GIGA watered {st['cfg']['max_tries']} times in a row and the soil is still dry, so "
                       f"it stopped (red LED). Refill the water bag and check the tubing, then press "
                       f"'Clear stop' in the app.", ref=f"{self.boot}:{st['last_seq']}")

        self.check_pump_effect(now)

        if now - self.last_prune > 3600:
            self.db.prune(now - s["retention_days"] * 86400)
            self.last_prune = now

        latest = self.db.latest_model()
        if (latest is None or now - latest["ts"] >= s["refit_hours"] * 3600) and not self.refit_running:
            await asyncio.to_thread(self.refit)

    async def auto_find(self):
        """Find the GIGA on the network by itself (first start, or after its address changed)."""
        s = self.settings
        if self.sim or not s["auto_find"] or self.finding or time.time() < self.next_find:
            return
        self.finding = True
        self.next_find = time.time() + 30
        try:
            res = await find_by_name(s["api_key"]) or await scan(s["api_key"])
        finally:
            self.finding = False
        good = [f for f in res["found"] if f["key_ok"]]
        if good:
            host = good[0]["host"]
            if host != s["device_host"]:
                log.info("found the GIGA at %s", host)
                self.save_settings({"device_host": host})
            self.found_note = None
        elif res["found"]:
            self.found_note = (f"Found a GIGA at {res['found'][0]['host']} but it wants a different key: "
                               f"type its key in Settings.")
            if self.device is None:
                self.error = self.found_note

    def calibrate(self, point):
        """Record the soil reading right now as the dry or just-watered baseline."""
        if point not in ("dry_soil", "wet_soil"):
            raise ValueError("point must be dry_soil or wet_soil")
        if not self.connected or not self.status:
            raise ValueError("The GIGA isn't connected, so there's no reading to record.")
        now = self.clock.now()
        # dry: average the last minute; wet: only the last ~15 s, so it is all after the water soaked in
        window = (60 if point == "dry_soil" else 15) * (self.clock.speed if self.sim else 1)
        vals = [r["soil"] for r in self.recent if r["soil"] is not None and now - r["ts"] <= window][-20:]
        vals = vals or [self.status["soil"]]
        value = round(sum(vals) / len(vals))
        patch = {point: value}
        if point == "wet_soil":
            patch["wet_target"] = value
        self.save_settings(patch)
        entries = self.db.get_setting("calib_log", []) or []
        entries.append({"ts": now, "point": point, "value": value, "n": len(vals),
                        "temp": self.status.get("temp"), "hum": self.status.get("hum")})
        self.db.set_setting("calib_log", entries[-200:])
        return {"point": point, "value": value, "samples": len(vals), "suggest": self.suggest_dry()}

    def suggest_dry(self):
        """A "Dry at" threshold from your baselines: 90% of the way from wet to dry."""
        s = self.settings
        dry, wet = s["dry_soil"] or None, s["wet_soil"] or s["wet_target"]
        if not dry or not wet or dry <= wet + 20:
            return None
        return int(round(wet + 0.9 * (dry - wet)))

    def hand_watered(self, note=""):
        """You watered by hand: log it so the model knows the soil got wetter without the pump."""
        now = self.clock.now()
        soil = self.status["soil"] if self.status else None
        self.db.add_watering(0.0, int(now * 1000) % 2_000_000_000, now, now, 0.0, 1, "U", soil)
        entries = self.db.get_setting("calib_log", []) or []
        entries.append({"ts": now, "point": "hand_watered", "value": soil, "note": note[:200]})
        self.db.set_setting("calib_log", entries[-200:])
        return {"ok": True, "ts": now, "soil_before": soil, "wet_reading_in_s": 60}

    def _offline(self, err, now):
        real_now = time.time()
        self.connected, self.error = False, err
        if self.fail_since is None:
            self.fail_since = real_now
        if real_now - self.fail_since >= self.settings["offline_alert_min"] * 60:
            self.alert("offline", "Can't reach the GIGA",
                       f"No answer for {self.settings['offline_alert_min']} minutes ({err}). It keeps watering on its "
                       f"own, but nothing is being logged. Check it has power and Wi-Fi, and that the address in "
                       f"Settings is right.", ref=f"offline:{int(self.fail_since)}")

    # ------------------------------------------------------------------ model
    def refit(self):
        self.refit_running = True
        try:
            s = self.settings
            now = self.clock.now()
            self.evaluate_adjustments(now)
            since = now - s["retention_days"] * 86400
            snap = M.fit_all(self.db.readings(since), self.db.waterings(since), self.db.adjustments(), now)
            self.db.add_model(now, snap)
            if s["auto_apply"]:
                self.apply_recommendation(min_change=0.10)
            return snap
        finally:
            self.refit_running = False

    def evaluate_adjustments(self, now):
        s = self.settings
        span = s["eval_days"] * 86400
        for a in self.db.adjustments():
            if a["auto_outcome"] or now - a["ts"] < span:
                continue
            after = a["after"]
            score = M.band_score(self.db.readings(a["ts"], a["ts"] + span), after, s["wet_target"])
            if score is None:
                continue
            base = a["baseline_score"]
            ok = score >= (base - 0.02) if base is not None else score >= 0.8
            self.db.x("UPDATE adjustments SET auto_score=?, auto_outcome=?, auto_ts=? WHERE id=?",
                      (score, "success" if ok else "failure", now, a["id"]))

    def recommendation(self):
        s = self.settings
        return M.recommend(self.db.latest_model(), s["controller"], s["wet_target"], self.status, self.clock.now())

    def adjust(self, kind, pct, note="", source="user"):
        s = self.settings
        now = self.clock.now()
        ctrl = s["controller"]
        new = M.apply_adjustment(ctrl, kind, float(pct), self.db.latest_model(), s["wet_target"])
        baseline = M.band_score(self.db.readings(now - s["eval_days"] * 86400), ctrl, s["wet_target"])
        self.save_settings({"controller": new})
        aid = self.db.add_adjustment(now, kind, float(pct), source, ctrl, self.settings["controller"], note, baseline)
        return {"id": aid, "before": ctrl, "after": self.settings["controller"]}

    def apply_recommendation(self, min_change=0.0):
        s = self.settings
        ctrl = s["controller"]
        rec = self.recommendation()
        done = []
        if rec["pump_s"] is not None and abs(rec["pump_s"] / ctrl["pump_s"] - 1) > min_change:
            done.append(self.adjust("amount", (rec["pump_s"] / ctrl["pump_s"] - 1) * 100,
                                    "model recommendation", source="model"))
        ctrl = self.settings["controller"]
        span = rec["dry_span_h"]
        if rec["hold_min"] is not None and span:
            old_total, new_total = span + ctrl["hold_min"] / 60, span + rec["hold_min"] / 60
            pct = (old_total / new_total - 1) * 100
            if abs(pct) / 100 > max(min_change, 0.02):
                done.append(self.adjust("frequency", pct, "model recommendation", source="model"))
        return done

    # ------------------------------------------------------------------ pump commands
    async def cmd(self, name, *args):
        if self.device is None:
            raise DeviceError("No GIGA address yet: set it in Settings.")
        async with self.lock:
            st = await getattr(self.device, name)(*args)
        self.status = st
        return st


# ---------------------------------------------------------------------- finding the GIGA

def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))        # no packet is sent; just picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


async def find_by_name(key="", name="plantwaterer.local"):
    """The ESP32 version announces itself as plantwaterer.local; try that before scanning."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(name, 80, family=socket.AF_INET)
    except (OSError, UnicodeError):
        return None
    for info in infos:
        host = info[4][0]
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(2.0, connect=1.5)) as client:
                r = await client.get(f"http://{host}/status", params={"k": key} if key else None)
            if (r.status_code == 200 and "giga-waterer" in r.text) or (r.status_code == 403 and "wrong key" in r.text):
                return {"ip": host, "found": [{"host": host, "key_ok": r.status_code == 200}]}
        except httpx.HTTPError:
            pass
    return None


async def scan(key=""):
    """Look for the GIGA on this computer's /24 network."""
    ip = local_ip()
    if not ip:
        return {"ip": None, "found": []}
    net = ipaddress.ip_network(f"{ip}/24", strict=False)
    found = []
    sem = asyncio.Semaphore(64)
    async with httpx.AsyncClient(timeout=httpx.Timeout(1.2, connect=0.8)) as client:
        async def probe(host):
            async with sem:
                try:
                    r = await client.get(f"http://{host}/status", params={"k": key} if key else None)
                    if (r.status_code == 200 and "giga-waterer" in r.text) or \
                            (r.status_code == 403 and "wrong key" in r.text):
                        found.append({"host": str(host), "key_ok": r.status_code == 200})
                except (httpx.HTTPError, ValueError):
                    pass
        await asyncio.gather(*(probe(h) for h in net.hosts() if str(h) != ip))
    return {"ip": ip, "found": found}
