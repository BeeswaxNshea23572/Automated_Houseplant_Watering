"""The background service: polls the plant waterer (ESP32), logs data, refits the model, checks pump runs,
raises alerts, and finds the board on the network (or in Wi-Fi setup mode) by itself."""

import asyncio
import collections
import contextlib
import copy
import ipaddress
import json
import logging
import os
import platform
import shutil
import random
import re
import socket
import struct
import subprocess
import time

import httpx

from . import background as BG
from . import runlog
from . import secretstore
from . import health as H
from . import plugins
from . import updater as U
from . import hostwifi
from . import model as M
from .device import DeviceError, HttpDevice

log = logging.getLogger("waterer")

DEFAULTS = {
    "device_host": "",
    "api_key": "plants",
    "poll_s": 3,               # how often to ask the board for a reading (real seconds)
    "store_every_s": 60,       # how often a reading is saved
    "retention_days": 90,      # older data is deleted (max 90)
    "refit_hours": 6,          # how often the model refits
    "eval_days": 7,            # how long to watch an adjustment before judging it
    "auto_apply": False,       # let the model change pump time / hold time by itself
    "air": 640,                # soil reading in air (bone dry): ESP32 + capacitive sensor on 3.3 V
    "water": 0,                # soil reading in water
    "wet_target": 180,         # reading a good watering should reach
    "check_min": 30,           # minutes after a pump run to check the soil got wetter
    "min_drop": 8,             # smallest drop in the reading that counts as "wetter"
    "offline_alert_min": 5,    # alert if the board can't be reached for this long
    "desktop_notify": True,    # pop-up notifications from the operating system
    "dry_soil": 0,             # your recorded "this is dry" reading (0 = not recorded yet)
    "wet_soil": 0,             # your recorded "just watered" reading
    "auto_find": True,         # look for the board on the network when it isn't answering
    "auto_update": True,       # update the app and the model plugin from GitHub (main) by themselves
    "response_reminder_days": 14,  # remind you to score how the plant looks (at least every 2 weeks)
    "lookback_days": 14,       # the predictors for a response cover this many days before it
    "controller": {"dry": 385, "hold_min": 0.0, "pump_s": 30.0, "soak_min": 5.0, "speed": 255,
                   "max_temp": 35.0, "max_tries": 3, "auto": False, "every_min": 0, "sensor": False},   # = plan Off
    # the planter: inside diameter and soil depth (cm) give the soil volume (L), or type the volume
    "plant": {"name": "", "diameter_cm": 0.0, "height_cm": 0.0, "soil_l": 0.0},
    # the watering plan: when ("sensor", "schedule", "both", "off"), how much (mL) and how often (days)
    "plan": {"mode": "off", "water_ml": 0, "every_days": 7.0},   # off: it waters only when you tell it
}
NESTED = ("controller", "plant", "plan")
CAL_KEYS = ("air", "water", "wet_target", "dry_soil", "wet_soil")   # the soil sensor calibration settings

FIRMWARE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "firmware")


def bundled_firmware():
    """The ESP32 program that ships with the app (app/firmware/), or None."""
    try:
        with open(os.path.join(FIRMWARE_DIR, "firmware.json")) as f:
            info = json.load(f)
        info["path"] = os.path.join(FIRMWARE_DIR, info["file"])
        return info if os.path.isfile(info["path"]) else None
    except (OSError, ValueError, KeyError):
        return None


def fw_version(fw):
    """'giga-waterer/esp32-1.4' -> (1, 4); None if it isn't an ESP32 version. ("giga-waterer" is the name every
    plant waterer answers with, kept from the first version so boards already set up keep working.)"""
    m = re.search(r"esp32-(\d+)\.(\d+)", fw or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


LIMITS = {"dry": (100, 1023), "hold_min": (0, 7 * 24 * 60), "pump_s": (1, 900), "soak_min": (1, 360),
          "speed": (60, 255), "max_temp": (5, 60), "max_tries": (1, 10), "every_min": (0, 30 * 24 * 60)}


def device_params(ctrl, have=None):
    """What to send to the board. Boards before esp32-1.5 have no schedule (and a 120 s pump limit):
    `have` is the board's own cfg, and settings it doesn't know are left out."""
    p = {"dry": int(ctrl["dry"]), "hold_ms": int(ctrl["hold_min"] * 60000), "pump_ms": int(ctrl["pump_s"] * 1000),
         "soak_ms": int(ctrl["soak_min"] * 60000), "speed": int(ctrl["speed"]),
         "max_temp": float(ctrl["max_temp"]), "max_tries": int(ctrl["max_tries"]), "auto": bool(ctrl["auto"]),
         "every_min": int(ctrl.get("every_min") or 0), "sensor": bool(ctrl.get("sensor", True))}
    if have is not None:
        if "every_min" not in have:
            p.pop("every_min")
            p.pop("sensor")
        if p["pump_ms"] > int(have.get("run_max_ms", 120000)):
            p["pump_ms"] = int(have.get("run_max_ms", 120000))
    return p


def caps(status):
    """What the connected board can do."""
    cfg = (status or {}).get("cfg") or {}
    return {"schedule": "every_min" in cfg, "wifi_change": "wifi_fail" in (status or {}),
            "run_max_s": int(cfg.get("run_max_ms", 120000)) / 1000,
            "calib": "calib_ts" in (status or {}),    # keeps a copy of the calibration (esp32-1.7)
            "wipe_all": ((status or {}).get("wipe") or 0) >= 2,   # the wipe clears everything but the calibration (esp32-1.8)
            "wipe_spare": ((status or {}).get("wipe") or 0) >= 3, # ... and the spare program slot (esp32-2.1)
            "baked": (status or {}).get("baked") is True,          # this program has Wi-Fi details built in (USB upload)
            "key_change": (status or {}).get("keyset") == 1}   # its key can be changed from the app (esp32-1.9)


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


class NotVisible(ValueError):
    """This computer can't see the plant waterer's setup Wi-Fi, so it isn't waiting for Wi-Fi (or is out of reach)."""


MAC_LAN_HINT = ("On a Mac (macOS 15 or newer): open System Settings, Privacy & Security, Local Network, and turn on "
                "Terminal (and Python, if it's listed), then click Connect.")


def mac_lan_blocked(err):
    """macOS 15+ asks before an app may reach devices on the home network; refused, connecting fails with
    'No route to host' (errno 65) even though the plant waterer is fine."""
    e = str(err)
    return platform.system() == "Darwin" and ("No route to host" in e or "Errno 65" in e)


def desktop_notify(title, message):
    try:
        if platform.system() == "Darwin":
            esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.Popen(["osascript", "-e", f'display notification "{esc(message)}" with title "{esc(title)}"'])
        elif shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-u", "critical", "-a", "Plant Waterer", title, message])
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
        self.setup_ap = None       # a board in Wi-Fi setup mode that this computer can see
        self.wifi_sent = None      # the Wi-Fi we just gave it: {"ssid", "ts", "auto"}
        self.setup_fail = None     # why giving it the Wi-Fi didn't work, shown in the setup box
        self.auto_wifi = None      # {"prev", "home"} while the app has put this computer on Plant-Waterer-Setup
        self.wifi_backend = None if sim else hostwifi.backend()   # can the app switch this computer's Wi-Fi?
        self.wifi_change = None    # a new Wi-Fi sent to a connected board: {"ssid", "back_to", "ts"}
        self.wifi_note = None      # how that went, shown on the Setup tab
        self.background_proc = False   # started at login (Setup -> Run in the background)
        self.data_dir = os.path.expanduser("~/.giga-waterer")   # set by __main__ (--data)
        self.port = 8765
        self.flow_run = None       # a flow calibration run in progress: {"ts", "speed"}
        self.health_cache = None
        self.calib_note = None     # {"ts", "text"}: the calibration was loaded from the board, shown on Calibrate
        self.calib_err = None      # why the last copy to or from the board didn't work
        self.calib_next = 0.0      # after a failure, try again from this time (time.time())
        self.pending_secret = None # a Wi-Fi password just given to it: saved once it's seen on that network
        self.rd_next = 0.0         # after the board's kept readings couldn't be fetched, try again from this time
        self.unbaking = False      # replacing a program that has the Wi-Fi details built in (maybe_unbake)
        self._unbake_task = None
        self._secrets = None
        self._plan_off_by_default()

    def _plan_off_by_default(self):
        """Once: a plan nobody set (the old default, sensor with no amount) becomes Off, the new default."""
        if self.sim or self.db.get_setting("plan_default_off", None):
            return
        stored = self.db.get_setting("settings", {}) or {}
        plan = stored.get("plan") or {}
        if plan.get("mode", "sensor") == "sensor" and not plan.get("water_ml"):
            self.save_settings({"plan": {"mode": "off"}})
            self.save_settings({"controller": self.plan_to_controller()})   # and tell the board: automatic watering off
            log.info("watering plan set to Off (the new default): it waters only when you tell it")
        self.db.set_setting("plan_default_off", 1)

    # ------------------------------------------------------------------ settings
    @property
    def settings(self):
        s = copy.deepcopy(DEFAULTS)
        stored = self.db.get_setting("settings", {}) or {}
        nested = {k: stored.pop(k, {}) or {} for k in NESTED}
        s.update(stored)
        for k in NESTED:
            s[k].update(nested[k])
        return s

    @property
    def secrets(self):
        """Saved Wi-Fi passwords (the computer's keychain or keyring, else a file only this user can read)."""
        if self._secrets is None:
            self._secrets = secretstore.Store(self.data_dir, system=not self.sim)
        return self._secrets

    def confirm_secret(self, st):
        """It's on the Wi-Fi we just gave it: the password worked, so keep it for next time."""
        p = self.pending_secret
        if not p:
            return
        if st.get("wifi") == p["ssid"]:
            self.pending_secret = None
            try:
                where = self.secrets.save(p["ssid"], p["pw"])
                log.info("kept the Wi-Fi password for %s (%s)", p["ssid"], where)
            except OSError as e:
                log.warning("couldn't keep the Wi-Fi password: %s", e)
        elif time.time() - p["ts"] > 600:        # it never got there (wrong password): don't keep it
            self.pending_secret = None

    def save_settings(self, patch):
        cur = self.settings
        old_host, old_key = cur["device_host"], cur["api_key"]
        old_cal = [cur[k] for k in CAL_KEYS]
        ctrl_patch = patch.pop("controller", None) or {}
        plant_patch = patch.pop("plant", None) or {}
        plan_patch = patch.pop("plan", None) or {}
        for k, v in patch.items():
            if k in DEFAULTS and k not in NESTED:
                cur[k] = type(DEFAULTS[k])(v) if not isinstance(DEFAULTS[k], bool) else bool(v)
        cur["retention_days"] = max(1, min(90, cur["retention_days"]))
        cur["response_reminder_days"] = max(1, min(60, cur["response_reminder_days"]))
        cur["lookback_days"] = max(3, min(60, cur["lookback_days"]))
        for k, v in ctrl_patch.items():
            if k in cur["controller"]:
                if k in ("auto", "sensor"):
                    cur["controller"][k] = bool(v)
                else:
                    lo, hi = LIMITS[k]
                    cur["controller"][k] = max(lo, min(hi, float(v)))
        for k in ("dry", "speed", "max_tries", "every_min"):
            cur["controller"][k] = int(cur["controller"][k])
        for k, v in plant_patch.items():
            if k == "name":
                cur["plant"]["name"] = str(v)[:60]
            elif k in cur["plant"]:
                cur["plant"][k] = max(0.0, min(1000.0, float(v or 0)))
        if ("diameter_cm" in plant_patch or "height_cm" in plant_patch) and "soil_l" not in plant_patch:
            cur["plant"]["soil_l"] = round(H.cylinder_litres(cur["plant"]["diameter_cm"], cur["plant"]["height_cm"]), 2)
        for k, v in plan_patch.items():
            if k == "mode" and v in ("sensor", "schedule", "both", "off"):
                cur["plan"]["mode"] = v
            elif k == "water_ml":
                cur["plan"]["water_ml"] = int(max(0, min(20000, float(v or 0))))
            elif k == "every_days":
                cur["plan"]["every_days"] = max(1 / 24, min(30.0, float(v or 7)))
        self.db.set_setting("settings", cur)
        if [cur[k] for k in CAL_KEYS] != old_cal:
            self.calib_changed()
        if not self.sim and (cur["device_host"] != old_host or cur["api_key"] != old_key or
                             (self.device is None and cur["device_host"])):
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
            if w["dir"] > 0 and w["dur_s"] >= 3 and self.into_pot(w):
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
                            f"Check the water container has water and its black stopper is in, the tube is on the pump and its end is in the pot, and "
                            f"the soil sensor is pushed into the soil. Then click Dismiss.\nWhy: the pump ran "
                            f"{w['dur_s']:.0f} s on {when}, but {s['check_min']} minutes later the soil reading only "
                            f"went from {b:.0f} to {a:.0f}{exp}. If water flows out of the pot end when you hold "
                            f"Backward on the 3 Pump tab, the pump's two wires are swapped (OUT1/OUT2).",
                            ref=f"{w['boot']}:{w['seq']}")
            done_upto = max(done_upto, w["ts_end"])
        self.db.set_setting("checked_upto", done_upto)

    # ------------------------------------------------------------------ automatic updates (Setup -> This app)
    AUTO_FIRST_S = int(os.environ.get("WATERER_AUTO_FIRST_S", 120))   # the env var is for testing
    AUTO_EVERY_S, AUTO_RETRY_S = 6 * 3600, 600

    def busy(self):
        """Something is going on that a restart would interrupt."""
        st = self.status or {}
        return bool(st.get("pumping")) or self.flow_run is not None or self.lock.locked() or self.auto_wifi is not None

    async def auto_update_forever(self):
        """Check GitHub's main branch soon after starting, then every 6 hours (sooner again if it had to wait)."""
        await asyncio.sleep(self.AUTO_FIRST_S)
        while True:
            wait = self.AUTO_EVERY_S
            try:
                res = await self.auto_update_once()
                if res.get("waiting"):
                    wait = self.AUTO_RETRY_S
            except Exception:
                log.exception("automatic update failed")
            await asyncio.sleep(wait)

    async def auto_update_once(self):
        """Update the model plugin, then the app, if GitHub's main branch has newer ones. Never in the simulator.
        The model is only updated automatically if it's the same plugin (not one you installed from a file)."""
        if self.sim or not self.settings["auto_update"]:
            return {"skipped": True}
        rec = {"ts": time.time(), "model": None, "app": None, "error": None, "waiting": False}
        try:
            cur = plugins.info()
            c = await asyncio.to_thread(plugins.check_cloud)
            if c.get("newer") and c.get("id") == cur["id"] and cur["origin"] != "from a file":
                p = await asyncio.to_thread(plugins.update_from_cloud)
                self.health_cache = None
                rec["model"] = f"{p['name']} {cur['version']} → {p['version']}"
                if self.settings["desktop_notify"]:
                    desktop_notify("The plant model updated itself", f"{p['name']} is now version {p['version']}.")
        except Exception as e:                       # a model that fails its checks is simply not used
            rec["error"] = f"Model: {e}"
        c = await asyncio.to_thread(U.check)
        if c["error"]:
            rec["error"] = c["error"]
        elif c["newer"]:
            if self.busy():
                rec.update(waiting=True, error=f"Version {c['latest']} is ready; waiting until nothing is pumping.")
            else:
                res = await asyncio.to_thread(U.apply, self.data_dir)
                rec["app"] = f"{res['from']} → {res['to']}"
                self.db.set_setting("auto_update_last", rec)
                log.info("updated the app by itself to %s: restarting", res["to"])
                if self.settings["desktop_notify"]:
                    desktop_notify("Plant Waterer updated itself", f"Now version {res['to']}. Your data is untouched.")
                with contextlib.suppress(Exception):
                    self.db.con.commit()
                asyncio.get_running_loop().call_later(2.0, U.restart)
                return rec
        self.db.set_setting("auto_update_last", rec)
        return rec

    # ------------------------------------------------------------------ polling
    async def run_forever(self):
        while True:
            try:
                await self.tick()
            except Exception:                      # keep going whatever happens
                log.exception("poll failed")
            await asyncio.sleep(max(0.5, float(self.settings["poll_s"])))

    async def fill_from_board(self, st, now):
        """The board notes a reading every 5 minutes and keeps 4 days of them (esp32-2.0). Fetch the ones this app
        hasn't looked at yet and keep those from when it wasn't recording (laptop asleep, logged out, app closed)."""
        last = int(st.get("rd_seq") or 0)
        floor = self.db.get_setting("rd_floor", None) or {}
        since = int(floor.get("seq", 0)) if floor.get("boot") == self.boot else 0
        if since > last:                         # its numbers started again
            since = 0
        if last <= since or time.time() < self.rd_next:
            return
        near = max(150.0, float(self.settings["store_every_s"]))
        added = 0
        try:
            for _ in range(12):                  # 12 x 120: all 4 days
                async with self.lock:
                    lg = await self.device.readings_log(since)
                rows = lg.get("r") or []
                if not rows:
                    break
                added += self.db.fill_readings([(now - r[1], r[2], r[3], r[4], r[5], r[6]) for r in rows], near)
                since = int(rows[-1][0])
                if since >= int(lg.get("last") or since):
                    break
        except (DeviceError, KeyError, TypeError, ValueError, IndexError) as e:
            log.info("couldn't fetch the readings the plant waterer kept: %s", e)
            self.rd_next = time.time() + 60
        self.db.set_setting("rd_floor", {"boot": self.boot, "seq": since})
        if added:
            log.info("filled in %d readings the plant waterer kept while this app wasn't recording", added)

    async def tick(self):
        s = self.settings
        now = self.clock.now()
        if self.device is None:
            self.connected = False
            self.error = self.found_note or "Looking for your plant waterer on this network..."
            await self.auto_find()
            return
        try:
            async with self.lock:
                try:
                    st = await self.device.status()
                except DeviceError:
                    await asyncio.sleep(0.5)            # one quick retry: a single slow answer isn't a lost connection
                    st = await self.device.status()
        except DeviceError as e:
            self._offline(str(e), now)
            if time.time() - (self.fail_since or time.time()) > 15:
                await self.auto_find()           # it may have a new address after a router restart
            return
        real_now = time.time()
        if self.fail_since and real_now - self.fail_since > 60:
            log.info("plant waterer back online")
        if self.fail_since:
            self.db.ack_kind("offline")
        self.connected, self.error, self.last_ok, self.fail_since = True, None, real_now, None
        self.setup_ap, self.wifi_sent, self.found_note, self.setup_fail = None, None, None, None
        if self.wifi_change:                     # it restarted after we sent it a new Wi-Fi: did it work?
            ch = self.wifi_change
            if st.get("wifi") == ch["ssid"] and time.time() - ch["ts"] > 3:
                self.wifi_note = {"ok": True, "text": f"The plant waterer is now on “{ch['ssid']}”."}
                self.wifi_change = None
            elif st.get("wifi_fail") == ch["ssid"]:
                self.wifi_note = {"ok": False, "text": f"The plant waterer couldn't join “{ch['ssid']}”, so it went "
                                                       f"back to “{st.get('wifi')}”. Check the password (and that it's "
                                                       f"a 2.4 GHz network), then try again."}
                self.wifi_change = None
        if self.auto_wifi is not None:           # connected again: don't leave this computer on the setup Wi-Fi
            await self.setup_leave()
        self.status = st
        self.confirm_secret(st)
        up = st["uptime_ms"] / 1000

        # which boot of the board is this? (its event numbers restart after a reset)
        stored = self.db.get_setting("boot", None)
        if self.boot is None or self.last_uptime is None or up < self.last_uptime:
            est = now - up
            self.boot = stored if (stored and abs(stored - est) < 120 * self.clock.speed) else est
            self.db.set_setting("boot", self.boot)
        self.last_uptime = up

        # log pump runs (not the ones it still remembers from before this computer's data was cleared)
        floor = self.db.get_setting("seq_floor", None) or {}
        since = max(self.db.max_seq(self.boot), floor.get("seq", 0) if floor.get("boot") == self.boot else 0)
        if st["last_seq"] > since:
            async with self.lock:
                ev = await self.device.events(since)
            up_e = ev["uptime_ms"]
            for e in ev["events"]:
                ts_end = now - (up_e - e["end_ms"]) / 1000
                dur = e["dur_ms"] / 1000
                self.db.add_watering(self.boot, e["seq"], ts_end - dur, ts_end, dur, e["dir"], e["src"],
                                     e["soil_before"])

        # the hours this app wasn't recording, from the readings the board kept (esp32-2.0)
        if "rd_seq" in st:
            await self.fill_from_board(st, now)

        # keep the board's settings in step with the app's
        want = device_params(s["controller"], st.get("cfg", {}))
        if not same_cfg(want, st.get("cfg", {})):
            async with self.lock:
                self.status = await self.device.config(**want)
        await self.sync_calib(self.status)
        if st.get("baked") is True and not self.unbaking:
            self.maybe_unbake(st)

        # save readings
        self.recent.append({"ts": now, "soil": st["soil"], "soil_raw": st.get("soil_raw"), "temp": st["temp"],
                            "hum": st["hum"], "pumping": st["pumping"], "rssi": st.get("rssi"), "state": st["state"]})
        if now - self.last_store >= s["store_every_s"]:
            self.db.add_reading(now, st["soil"], st["temp"], st["hum"], st["state"], st["pumping"])
            self.last_store = now

        if st["state"] == "lockout":
            self.alert("lockout", "Watering paused: the soil stayed dry",
                       f"Check the water container has water and its black stopper is in, the tube's end is in the pot and the soil sensor is in the "
                       f"soil, then click Resume watering.\nWhy: it watered {st['cfg']['max_tries']} times in a row "
                       f"and the soil sensor still read dry, so it paused rather than keep pumping. Its blue light "
                       f"flashes fast (about 3 times a second) while it's paused.", ref=f"{self.boot}:{st['last_seq']}")
        else:
            self.db.ack_kind("lockout")              # resumed: that problem is over

        self.check_pump_effect(now)
        self.check_reminder(now)

        if now - self.last_prune > 3600:
            self.db.prune(now - s["retention_days"] * 86400)
            self.last_prune = now

        latest = self.db.latest_model()
        if (latest is None or now - latest["ts"] >= s["refit_hours"] * 3600) and not self.refit_running:
            await asyncio.to_thread(self.refit)

    async def check_wifi_sent(self):
        """After giving it the Wi-Fi: notice when it didn't join (wrong password), instead of waiting forever."""
        sent = self.wifi_sent
        if not sent or self.connected:
            return
        age = time.time() - sent["ts"]
        if age > 75 and self.wifi_backend == "nm" and not sent.get("checked"):
            sent["checked"] = True
            if await asyncio.to_thread(hostwifi.can_see_setup):
                self.wifi_sent = None
                self.setup_fail = (f"The plant waterer couldn't join “{sent['ssid']}”: its blue light blinks again and "
                                   f"it's offering its setup Wi-Fi. The password was probably wrong (or that network "
                                   f"is 5 GHz only). Click Connect and try again.")
        elif age > 150:
            self.wifi_sent = None
            self.setup_fail = (f"The plant waterer hasn't shown up on “{sent['ssid']}”. If its blue light blinks slowly "
                               f"again, it couldn't join: the password was probably wrong. Try the setup again.")

    def firmware_state(self):
        """What the Setup tab's program card shows: the board's program, the one that came with the app, and whether to offer it."""
        st = self.status or {}
        if not self.connected or self.sim or st.get("board") != "esp32":
            return None
        b = bundled_firmware()
        have, new = fw_version(st.get("fw")), fw_version(b and b["fw"])
        return {"board": st.get("fw"), "bundled": b and b["fw"], "newer": bool(have and new and new > have),
                "baked": st.get("baked") is True,
                "can_update": bool(have and have >= (1, 4))}

    def maybe_unbake(self, st):
        """A program installed by USB can have the Wi-Fi name and password built in, and a program can't erase
        itself, so no wipe or tidy-up removes them. Once, on connecting, replace it with the app's copy of the same
        program, which has none; the new program erases the old one from the spare slot as it first starts
        (esp32-2.2). Someone's own newer build is left alone."""
        b = bundled_firmware()
        have, new = fw_version(st.get("fw")), fw_version(b and b["fw"])
        if self.sim or not b or not have or not new or have > new or have < (1, 4) or st.get("pumping"):
            return
        tried = f"{st.get('fw')}@{self.boot}"
        if self.db.get_setting("unbake_tried", None) == tried:    # once per program and board start
            return
        self.db.set_setting("unbake_tried", tried)
        self.unbaking = True

        async def run():
            try:
                log.info("its program has the Wi-Fi details built in: putting the app's copy on instead (once)")
                await self.update_firmware()
                log.info("replaced the program that had the Wi-Fi details built in")
            except ValueError as e:
                log.warning("couldn't replace the program that has the Wi-Fi details built in: %s", e)
            finally:
                self.unbaking = False
        self._unbake_task = asyncio.create_task(run())

    async def update_firmware(self):
        """Setup -> 'Update the plant waterer': send the program that came with the app to the board over Wi-Fi.
        The laptop sends it (POST /update), so the laptop's firewall needn't let anything in."""
        st = self.status or {}
        if self.sim:
            raise ValueError("Not available in simulator mode.")
        if self.device is None or not self.connected:
            raise ValueError("Connect the plant waterer first.")
        if st.get("board") != "esp32":
            raise ValueError("Updating from the app works with the ESP32 build.")
        b = bundled_firmware()
        if not b:
            raise ValueError("No program file came with this app (app/firmware). Download the app again.")
        if (fw_version(st.get("fw")) or (0, 0)) < (1, 4):
            raise ValueError(f"The program on the board ({st.get('fw')}) is too old to update from the app. Once, plug it "
                             f"into this computer by USB and run: bash upload-sketch.sh (build deck Step 13). "
                             f"After that, updates work from here.")
        with open(b["path"], "rb") as f:
            data = f.read()
        s = self.settings
        log.info("sending %s (%d bytes) to the plant waterer", b["fw"], len(data))
        async with self.lock:
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=5.0)) as client:
                    r = await client.post(f"http://{s['device_host']}/update",
                                          params={"k": s["api_key"], "md5": b["md5"]},
                                          files={"firmware": (b["file"], data, "application/octet-stream")})
            except httpx.HTTPError as e:
                raise ValueError(f"The update didn't go through ({e.__class__.__name__}): the old program keeps "
                                 f"running. Check the plant waterer is on, then try again.") from e
        if r.status_code == 403:
            raise ValueError("The plant waterer refused the key: check the key under Setup → Connect → Address and key matches the board's.")
        if r.status_code == 404:
            raise ValueError("This plant waterer's program is too old to update from the app. Once, plug it into this "
                             "computer by USB and run: bash upload-sketch.sh (build deck Step 13).")
        if r.status_code != 200:
            try:
                why = r.json().get("error", r.text)
            except ValueError:
                why = r.text
            raise ValueError(f"The plant waterer didn't take the new program ({why}): the old one keeps running.")
        # it restarts now; wait until it answers with the new version
        self.connected, self.boot, self.last_uptime = False, None, None
        for _ in range(45):
            await asyncio.sleep(2)
            try:
                async with self.lock:
                    st = await self.device.status()
            except DeviceError:
                continue
            if st.get("fw") == b["fw"]:
                self.status, self.connected, self.last_ok = st, True, time.time()
                return {"ok": True, "fw": b["fw"]}
        raise ValueError("It took the new program but hasn't answered since. Give it a minute; if its blue light "
                         "blinks slowly, it's waiting for Wi-Fi setup.")

    async def setup_start(self, seen=False):
        """Part of Connect: put this computer on Plant-Waterer-Setup. seen: Connect already probed for it and saw
        its setup Wi-Fi, so skip those checks (each costs seconds)."""
        if self.sim:
            raise ValueError("Not available in simulator mode.")
        ap = None if seen else await probe_setup()
        if ap:                                   # already on it (joined by hand)
            self.setup_ap, self.setup_fail = ap, None
            return {"setup": ap}
        if not self.wifi_backend:
            raise ValueError("The app can't switch Wi-Fi on this computer. Open the Wi-Fi menu and join "
                             "“Plant-Waterer-Setup” (password plantsetup), then click Connect again.")
        if not seen and await asyncio.to_thread(hostwifi.can_see_setup) is False:
            raise NotVisible("This computer can't see the Wi-Fi “Plant-Waterer-Setup” right now. Is the plant waterer "
                             "plugged in, with its blue light blinking slowly? Every 10 minutes it spends a minute "
                             "retrying its old Wi-Fi (light off): wait until it blinks, then try again.")
        prev, home = await asyncio.to_thread(hostwifi.current)
        self.setup_fail, self.wifi_sent = None, None
        try:
            await asyncio.to_thread(hostwifi.join_setup)
        except hostwifi.WifiError as e:
            if "find" in str(e).lower():         # macOS: "Could not find network Plant-Waterer-Setup"
                raise NotVisible(str(e)) from e
            raise ValueError(f"{e}. Is the plant waterer's blue light blinking slowly? If not, wait until it blinks, "
                             f"then try again.") from e
        self.auto_wifi = {"prev": prev, "home": home}
        for _ in range(40):
            ap = await probe_setup()
            if ap:
                break
            await asyncio.sleep(0.5)
        if not ap:
            await self.setup_leave()
            raise ValueError("This computer joined Plant-Waterer-Setup, but the plant waterer didn't answer. "
                             "It's back on your Wi-Fi now: try again.")
        self.setup_ap = ap
        self.next_find = time.time() + 5
        return {"setup": ap}

    async def setup_leave(self):
        """Put this computer back on the Wi-Fi it was on before setup_start()."""
        a, self.auto_wifi = self.auto_wifi, None
        self.setup_ap = None
        if a is not None:
            await asyncio.to_thread(hostwifi.leave_setup, a["prev"])
        return {"ok": True}

    async def auto_find(self):
        """Find the board by itself: by name (plantwaterer.local), then by scanning this network. Also notices a
        board waiting in Wi-Fi setup mode when this computer has joined its Plant-Waterer-Setup network."""
        s = self.settings
        if self.sim or not s["auto_find"] or self.finding or time.time() < self.next_find:
            return
        self.finding = True
        self.next_find = time.time() + 30
        try:
            await self.check_wifi_sent()
            self.setup_ap = await probe_setup()
            if self.setup_ap:
                self.next_find = time.time() + 5      # watch closely while it's being set up
                return
            res = await locate(s["api_key"])
            if self.wifi_sent and not res["found"]:
                self.next_find = time.time() + 4      # it's joining: look again soon, not in 30 s
        finally:
            self.finding = False
        self.apply_found(res)

    def apply_found(self, res):
        good = [f for f in res["found"] if f["key_ok"]]
        if good:
            host = good[0]["host"]
            if host != self.settings["device_host"] or self.device is None:
                log.info("found the plant waterer at %s", host)
                self.save_settings({"device_host": host})
            self.found_note = None
        elif res["found"]:
            self.found_note = (f"Found a plant waterer at {res['found'][0]['host']} but it wants a different key: "
                               f"type its key under Setup → Connect → Address and key.")
            if self.device is None:
                self.error = self.found_note

    async def find_now(self):
        """The 'Find it now' button: look straight away, whatever the timer says."""
        self.setup_ap = await probe_setup()
        if self.setup_ap:
            return {"ip": local_ip(), "found": [], "setup": self.setup_ap}
        res = await locate(self.settings["api_key"])
        self.apply_found(res)
        return res

    async def reconnect(self):
        """A fresh connection to the saved address; if nothing answers there, look for the board (setup mode, its
        name, a scan of this network) and use what's found. The first step of Connect."""
        if self.sim:
            return {"ok": True, "host": "simulator", "text": "Connected to the simulator."}
        s = self.settings
        tried = s["device_host"]
        if tried:
            if self.device:
                with contextlib.suppress(Exception):
                    await self.device.close()
            self.device = HttpDevice(tried, s["api_key"])
            self.boot = None
            try:
                async with self.lock:
                    self.status = await self.device.status()
                self.connected, self.error, self.last_ok, self.fail_since = True, None, time.time(), None
                self.db.ack_kind("offline")
                return {"ok": True, "host": tried, "text": f"Connected: it answered at {tried}."}
            except DeviceError as e:
                self._offline(str(e), self.clock.now())
        res = await self.find_now()
        if res.get("setup"):
            return {"ok": False, "setup": True, "text": "Found it, waiting for Wi-Fi: pick yours below."}
        good = [f for f in res.get("found", []) if f["key_ok"]]
        if good:
            host = good[0]["host"]
            self.save_settings({"device_host": host})
            try:
                async with self.lock:
                    self.status = await self.device.status()
                self.connected, self.error, self.last_ok, self.fail_since = True, None, time.time(), None
                self.db.ack_kind("offline")
            except DeviceError:
                pass
            moved = f" (it had moved from {tried})" if tried and tried != host else ""
            return {"ok": True, "host": host, "text": f"Connected: found it at {host}{moved}."}
        if res.get("found"):
            return {"ok": False, "key": res["found"][0]["host"], "text": f"Found a plant waterer at "
                    f"{res['found'][0]['host']}, but it wants a different key: type it under Address and key."}
        return {"ok": False, "text": "Not found."}

    async def connect(self, ssid="", password=""):
        """The Connect box: a Wi-Fi name, a password and one button.
        - Connected, and a different name with its password: move it there (it goes back if it can't join).
        - Waiting for Wi-Fi, with a name and password: put this computer on its setup Wi-Fi just long enough
          to hand them over (about 20 s), then back.
        - Otherwise find it (its last address, then this network) or say the one most likely problem."""
        def problem(title, do, why):
            return {"ok": False, "problem": {"title": title, "do": do, "why": why}}
        ssid = (ssid or "").strip()
        if len(ssid) > 32:
            raise ValueError("Wi-Fi names are up to 32 characters.")
        if len(password) > 63 or 0 < len(password) < 8:
            raise ValueError("Wi-Fi passwords are 8 to 63 characters. Check it and try again.")
        saved = False
        if ssid and not password:                  # empty box: the password kept from last time, if any
            password = await asyncio.to_thread(self.secrets.get, ssid) or ""
            saved = bool(password)
        give = bool(ssid and password)

        def handing_over():                        # kept once it's seen on that network (confirm_secret)
            self.pending_secret = {"ssid": ssid, "pw": password, "ts": time.time()}
        used = " (with the saved password)" if saved else ""
        if self.sim:
            r = await self.reconnect()
            if give:
                r["text"] = f"Simulator: a real one would now move to “{ssid}”{used}."
                r["moving"] = ssid
                handing_over()
                self.confirm_secret({"wifi": ssid})
            return r
        ip = local_ip()
        if not ip:
            return problem("This computer isn't on a network", "Connect this computer to your home Wi-Fi, then click Connect.",
                           "The app reaches the plant waterer through your router.")

        async def found_it(r):
            cur = (self.status or {}).get("wifi")
            if give and ssid != cur:
                handing_over()
                await self.change_wifi(ssid, password)
                return {"ok": True, "moving": ssid, "text": f"Moving it to “{ssid}”{used}: it restarts and joins it. If it "
                        f"can't within about 40 seconds, it goes back to “{cur}” by itself."}
            return r if r else {"ok": True, "text": f"Connected: it's on “{cur}”." if cur else "Connected."}

        if self.connected and self.device is not None:
            return await found_it(None)
        # where is it? on this network, or waiting for Wi-Fi? Look both ways at once (Linux can see its setup Wi-Fi)
        ap = self.setup_ap or await probe_setup()          # this computer is on its setup Wi-Fi already
        sees = None
        if not ap:
            look = (asyncio.create_task(asyncio.to_thread(hostwifi.can_see_setup))
                    if self.wifi_backend == "nm" else None)
            rec = asyncio.create_task(self.reconnect())
            done, _ = await asyncio.wait([t for t in (look, rec) if t], return_when=asyncio.FIRST_COMPLETED)
            if look in done and look.result():
                rec.cancel()                               # it's waiting for Wi-Fi: no need to search the network
                with contextlib.suppress(BaseException):
                    await rec
                sees = True
            else:
                r = await rec
                if r["ok"]:
                    return await found_it(r)
                if r.get("key"):
                    return problem(f"It's at {r['key']}, but wants a different key",
                                   "Open Address and key (below), type its key, then Save.",
                                   "The key stops anyone else on your Wi-Fi from running the pump. It's plants unless you changed it.")
                ap = self.setup_ap if r.get("setup") else None
                if not ap and look:
                    sees = await look
        waiting = bool(ap or sees)
        if waiting and not give:
            return {"ok": False, "need": True, "text": "Found it: it's waiting for Wi-Fi. Type your Wi-Fi name and "
                                                       "password, then click Connect."}
        by_hand = not self.wifi_backend
        if give and (ap or sees or self.wifi_backend == "mac"):   # a Mac can't tell until it tries to join
            try:
                if not ap:
                    await self.setup_start(seen=True)
                handing_over()
                r = await self.send_wifi(ssid, password)   # hands them over, then puts this computer back
                return {"ok": True, "sent": ssid, "text": (f"Sent{used}. It's joining “{ssid}” and shows up here within a minute."
                        if r["auto"] else f"Sent. Put this computer back on “{ssid}”: it shows up here within a minute.")}
            except NotVisible:
                by_hand = False                            # (Mac) it isn't offering its setup Wi-Fi
            except ValueError as e:
                if self.auto_wifi is not None:
                    with contextlib.suppress(Exception):
                        await self.setup_leave()
                return problem("Couldn't hand it the Wi-Fi details", str(e),
                               "Until it knows your Wi-Fi, the only way to reach it is its own setup Wi-Fi.")
        if mac_lan_blocked(self.error):
            return problem("macOS is blocking this app from your home network", MAC_LAN_HINT,
                           "macOS 15 and newer ask before an app may talk to devices on your Wi-Fi.")
        net = ip.rsplit(".", 1)[0] + ".0–255"
        host = self.settings["device_host"]
        if by_hand:
            hint = " If its blue light blinks slowly, join the Wi-Fi Plant-Waterer-Setup (password plantsetup) on this computer, then click Connect."
        elif not give and self.wifi_backend == "mac":
            hint = " If its blue light blinks slowly, type your Wi-Fi name and password, then click Connect."
        else:
            hint = ""
        return problem("Can't find it",
                       f"Check it has power (12 V, or USB while testing), wait a minute, then click Connect again.{hint}",
                       (f"It didn't answer at {host} or anywhere on {net}." if host else f"Nothing on {net} answered.")
                       + " A guest network, or 'AP isolation' in the router's settings, also hides it.")

    async def send_wifi(self, ssid, password):
        """Give a board in setup mode the home Wi-Fi details (what its own setup page does)."""
        ap = self.setup_ap or await probe_setup()
        if not ap:
            raise ValueError("No plant waterer in setup mode found. Join the Wi-Fi called Plant-Waterer-Setup "
                             "on this computer first (password plantsetup).")
        ssid = (ssid or "").strip()
        if not ssid or len(ssid) > 32:
            raise ValueError("Choose your Wi-Fi network, or type its name.")
        if len(password) > 63 or 0 < len(password) < 8:
            raise ValueError("Wi-Fi passwords are 8 to 63 characters. Check it and try again.")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(6.0, connect=3.0)) as client:
                r = await client.get(f"http://{ap['host']}/save",
                                     params={"pick": ssid, "pass": password, "key": self.settings["api_key"]})
        except httpx.HTTPError as e:
            raise ValueError(f"Couldn't reach the plant waterer at {ap['host']} ({e.__class__.__name__}). "
                             f"Is this computer still on Plant-Waterer-Setup?") from e
        if r.status_code != 200 or "Saved" not in r.text:
            raise ValueError("The plant waterer didn't accept those details. Check the password and try again.")
        self.setup_ap, self.setup_fail = None, None
        auto = self.auto_wifi is not None
        self.wifi_sent = {"ssid": ssid, "ts": time.time(), "auto": auto}
        if auto:                                 # the board restarts now; take this computer back to its Wi-Fi
            await self.setup_leave()
            self.found_note = (f"Wi-Fi saved. The plant waterer is joining “{ssid}” and this computer is back on its "
                               f"Wi-Fi: the plant waterer shows up here within a minute.")
        else:
            self.found_note = (f"Wi-Fi saved. Now reconnect this computer to “{ssid}”: the app finds the plant "
                               f"waterer by itself within a minute.")
        self.next_find = time.time() + 6               # then every few seconds until it shows up (auto_find)
        return {"ok": True, "ssid": ssid, "auto": auto}

    def calibrate(self, point):
        """Record the soil reading right now as the dry or just-watered baseline."""
        if point not in ("dry_soil", "wet_soil"):
            raise ValueError("point must be dry_soil or wet_soil")
        if not self.connected or not self.status:
            raise ValueError("The plant waterer isn't connected, so there's no reading to record.")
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
        self.calib_changed()
        return {"point": point, "value": value, "samples": len(vals), "suggest": self.suggest_dry()}

    def suggest_dry(self):
        """A "Dry at" threshold from your baselines: 90% of the way from wet to dry."""
        s = self.settings
        dry, wet = s["dry_soil"] or None, s["wet_soil"] or s["wet_target"]
        if not dry or not wet or dry <= wet + 20:
            return None
        return int(round(wet + 0.9 * (dry - wet)))

    def hand_watered(self, note="", ml=None):
        """You watered by hand: log it so the model knows the soil got wetter without the pump."""
        now = self.clock.now()
        soil = self.status["soil"] if self.status else None
        self.db.add_watering(0.0, int(now * 1000) % 2_000_000_000, now, now, 0.0, 1, "U", soil)
        if ml:
            self.db.x("INSERT OR REPLACE INTO hand_ml(ts, ml) VALUES(?, ?)", (round(now, 3), float(ml)))
        self.health_cache = None
        entries = self.db.get_setting("calib_log", []) or []
        entries.append({"ts": now, "point": "hand_watered", "value": soil, "note": note[:200]})
        self.db.set_setting("calib_log", entries[-200:])
        return {"ok": True, "ts": now, "soil_before": soil, "wet_reading_in_s": 60}

    def _offline(self, err, now):
        real_now = time.time()
        if mac_lan_blocked(err):
            err = f"{err}. {MAC_LAN_HINT}"
        self.connected, self.error = False, err
        if self.fail_since is None:
            self.fail_since = real_now
        if real_now - self.fail_since >= self.settings["offline_alert_min"] * 60:
            self.alert("offline", "Can't reach the plant waterer",
                       f"Click Connect (Status, on the Dashboard): it says what to fix if it can't find it."
                       f"\nWhy: no answer for {self.settings['offline_alert_min']} minutes ({err}). It "
                       f"keeps watering on its own, but nothing is being logged.", ref=f"offline:{int(self.fail_since)}")

    # ------------------------------------------------------------------ model
    def refit(self):
        self.refit_running = True
        try:
            s = self.settings
            now = self.clock.now()
            self.evaluate_adjustments(now)
            since = now - s["retention_days"] * 86400
            snap = M.fit_all(self.db.readings(since), self.pot_waterings(since), self.db.adjustments(), now)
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

    # ------------------------------------------------------------------ plant, plan and responses
    def flow(self):
        """The pump's rate: from your own measurements, else this kit's (see health.KIT_FLOW)."""
        return H.flow_fit(self.db.flows()) or H.kit_flow()

    def plan_to_controller(self, plan=None, plant=None):
        """The board's settings for a watering plan: pump time from the volume (needs the flow calibration),
        the schedule in minutes, and whether the soil sensor triggers waterings."""
        s = self.settings
        plan = plan or s["plan"]
        flow = self.flow()
        ctrl = {}
        mode = plan["mode"]
        ctrl["auto"] = mode != "off"
        ctrl["sensor"] = mode in ("sensor", "both")
        ctrl["every_min"] = int(round(plan["every_days"] * 1440)) if mode in ("schedule", "both") else 0
        if plan.get("water_ml") and flow:
            ctrl["pump_s"] = max(1.0, min(900.0, round(plan["water_ml"] / flow["ml_per_s"], 1)))
        return ctrl

    def save_plan(self, plan):
        if plan.get("mode") in ("schedule", "both") and self.connected and not caps(self.status)["schedule"]:
            raise ValueError("This plant waterer's program can't water on a schedule yet: update it on the Setup tab "
                             "(Plant waterer program), then choose this again.")
        cur = self.save_settings({"plan": dict(plan)})
        self.save_settings({"controller": self.plan_to_controller(cur["plan"])})
        self.health_cache = None
        return self.settings

    def current_features(self, t_end=None):
        s = self.settings
        now = self.clock.now() if t_end is None else t_end
        days = s["lookback_days"]
        since = now - days * 86400 - 3600
        hand = {round(r["ts"], 3): r["ml"] for r in self.db.q("SELECT ts, ml FROM hand_ml WHERE ts>=?", (since,))}
        return H.features(self.db.readings(since, now + 1), self.pot_waterings(since), hand, self.flow(),
                          s["plant"]["soil_l"], s["air"], s["water"], now, days)

    def add_response(self, score, note=""):
        score = float(score)
        if not 1 <= score <= 5:
            raise ValueError("The score is 1 (poor) to 5 (thriving).")
        now = self.clock.now()
        f = self.current_features(now)
        rid = self.db.add_response(now, score, str(note or "")[:500], f)
        self.health_cache = None
        self.db.x("UPDATE alerts SET acked=1 WHERE kind='reminder'")
        return {"id": rid, "ts": now, "features": f}

    def delete_response(self, rid):
        self.db.x("DELETE FROM responses WHERE id=?", (int(rid),))
        self.health_cache = None
        return {"ok": True}

    def check_reminder(self, now):
        s = self.settings
        days = s["response_reminder_days"]
        rs = self.db.q("SELECT MAX(ts) AS t FROM responses")
        last = rs[0]["t"] if rs and rs[0]["t"] else self.db.get_setting("first_seen", None)
        if last is None:
            self.db.set_setting("first_seen", now)
            return
        if now - last >= days * 86400:
            self.alert("reminder", "How's the plant looking?",
                       f"Score it 1–5 on the Dashboard.\nWhy: it's been {days} days since the last "
                       f"score, and the model learns what keeps the plant healthy only from these.",
                       ref=f"remind:{int(last)}")

    def health(self):
        """Everything the Model tab shows. Cached until something changes (fits take a moment)."""
        s = self.settings
        now = self.clock.now()
        key = (len(self.db.responses()), round(now / 600), json.dumps(s["plan"]), s["plant"]["soil_l"],
               len(self.db.flows()))
        if self.health_cache and self.health_cache[0] == key:
            return self.health_cache[1]
        flow = self.flow()
        responses = self.db.responses()
        model = H.fit(responses, flow, s["plant"]["soil_l"])
        now_f = self.current_features(now)
        plan = dict(s["plan"])
        recs = H.recommend(model, now_f, plan, flow, s["plant"]["soil_l"], responses, s["response_reminder_days"], now)
        # water per day, for the chart under the health scores
        days = {}
        for w in self.pot_waterings(now - s["retention_days"] * 86400):
            if w["dir"] > 0 and w["src"] in H.WATER_SRC and w["dur_s"] >= 1:
                d = time.strftime("%Y-%m-%d", time.localtime(w["ts_start"]))
                days[d] = days.get(d, 0.0) + (w["dur_s"] * flow["ml_per_s"] if flow else w["dur_s"])
        out = {"model": {k: v for k, v in model.items() if k != "rows"}, "rows": model["rows"],
               "now": now_f, "recs": recs, "plan": plan, "plant": s["plant"],
               "defaults": H.default_plan(s["plant"]["soil_l"]), "flow": flow,
               "water_days": [{"day": d, "amount": round(v, 1)} for d, v in sorted(days.items())],
               "water_unit": "mL" if flow else "s",
               "predictors": [{"key": k, "label": lab, "unit": u, "actionable": act}
                              for k, lab, u, act, _ in H.predictors()],
               "scores": H.SCORES, "plugin": plugins.info()}
        self.health_cache = (key, out)
        return out

    # ------------------------------------------------------------------ pump flow calibration
    async def flow_start(self, direction=1):
        """Run the pump until flow_stop(): for timing how long a measured amount takes."""
        if self.device is None or not self.connected:
            raise ValueError("Connect the plant waterer first.")
        limit = min(600.0, caps(self.status)["run_max_s"])
        st = await self.cmd("run", int(limit * 1000), direction)
        self.flow_run = {"ts": time.time(), "speed": st.get("cfg", {}).get("speed"), "seq": st.get("last_seq", 0),
                         "limit_s": limit, "clock": self.clock.now()}
        return {"ok": True, "limit_s": limit}

    async def flow_stop(self, ml=None):
        """Stop the run; with ml, save how long it took as a calibration point."""
        run, self.flow_run = self.flow_run, None
        await self.cmd("stop")
        if not run:
            raise ValueError("No calibration run was going.")
        secs = None
        try:                                    # the board timed the run itself: use that
            async with self.lock:
                ev = await self.device.events(run["seq"])
            runs = [e for e in ev["events"] if e["src"] == "M"]
            if runs:
                secs = runs[-1]["dur_ms"] / 1000
        except DeviceError:
            pass
        if secs is None:
            secs = time.time() - run["ts"]
        if self.sim:
            secs = secs / self.clock.speed
        self.not_pot(run.get("clock", self.clock.now()) - 300, self.clock.now() + 5)   # into a jug (and the priming before)
        out = {"secs": round(secs, 2)}
        if ml:
            out.update(self.flow_add(secs, ml, run.get("speed")))
        return out

    def flow_add(self, secs, ml, speed=None, jug_run=False):
        secs, ml = float(secs), float(ml)
        if not 0.5 <= secs <= 3600 or not 1 <= ml <= 20000:
            raise ValueError("Give a time of 0.5 s or more and a volume of 1 mL or more.")
        if jug_run:                              # a hold just now, caught in a jug: not a watering
            now = self.clock.now()
            self.not_pot(now - (secs + 60) * (self.clock.speed if self.sim else 1), now)
        if speed is None:
            speed = self.settings["controller"]["speed"]
        fid = self.db.add_flow(self.clock.now(), secs, ml, int(speed))
        self.save_settings({"controller": self.plan_to_controller()})   # pump time follows the new rate
        self.calib_changed()
        self.health_cache = None
        return {"id": fid, "flow": self.flow()}

    # runs that went into a measuring jug, not the pot: left out of the alerts and the models
    def not_pot(self, t0, t1):
        spans = (self.db.get_setting("not_pot", []) or [])[-199:]
        spans.append([t0, t1])
        self.db.set_setting("not_pot", spans)
        self.health_cache = None

    def into_pot(self, w):
        return not any(a <= w["ts_start"] <= b for a, b in (self.db.get_setting("not_pot", []) or []))

    def pot_waterings(self, since=0.0):
        spans = self.db.get_setting("not_pot", []) or []
        return [w for w in self.db.waterings(since) if not any(a <= w["ts_start"] <= b for a, b in spans)]

    def flow_delete(self, fid):
        self.db.x("DELETE FROM flow_cal WHERE id=?", (int(fid),))
        self.save_settings({"controller": self.plan_to_controller()})
        self.calib_changed()
        self.health_cache = None
        return {"flow": self.flow()}

    async def pump_volume(self, ml, direction=1):
        flow = self.flow()
        if not flow:
            raise ValueError("Set the pump rate first (2 Calibrate tab), so the app knows how long a volume takes.")
        secs = H.ml_to_seconds(ml, flow)
        limit = caps(self.status)["run_max_s"] if self.status else 120
        if secs > limit:
            raise ValueError(f"{ml:g} mL takes {secs / 60:.1f} minutes at this pump's rate; the longest run this "
                             f"board allows is {limit / 60:.0f} minutes. Use a smaller volume, or update the board's "
                             f"program (Setup tab) for longer runs.")
        st = await self.cmd("run", int(secs * 1000), direction)
        return {"ok": True, "secs": round(secs, 1), "status": st}

    # ------------------------------------------------------------------ baselines (the Calibrate tab)
    BASELINES = ("water", "dry_soil", "air", "wet_soil")

    async def record_baseline(self, kind, seconds=10):
        """Average the board's soil reading over a few seconds and save it as a baseline."""
        if kind not in self.BASELINES:
            raise ValueError("Unknown baseline.")
        if self.device is None or not self.connected:
            raise ValueError("The plant waterer isn't connected, so there's no reading to record.")
        vals, temps, hums = [], [], []
        seconds = max(3, min(30, int(seconds)))
        for i in range(seconds):
            async with self.lock:
                st = await self.device.status()
            if st.get("soil") is not None:
                vals.append(float(st["soil"]))
            if st.get("temp") is not None:
                temps.append(st["temp"])
            if st.get("hum") is not None:
                hums.append(st["hum"])
            if i < seconds - 1:
                await asyncio.sleep(1)
        if not vals:
            raise ValueError("No soil readings came back.")
        value = round(sum(vals) / len(vals), 1)
        sd = round(float((sum((v - value) ** 2 for v in vals) / len(vals)) ** 0.5), 1)
        temp = round(sum(temps) / len(temps), 1) if temps else None
        hum = round(sum(hums) / len(hums), 1) if hums else None
        now = self.clock.now()
        self.db.add_baseline(now, kind, value, sd, len(vals), temp, hum)
        patch = {"water": {"water": round(value)}, "air": {"air": round(value)},
                 "dry_soil": {"dry_soil": round(value)}, "wet_soil": {"wet_soil": round(value), "wet_target": round(value)}}[kind]
        self.save_settings(patch)
        self.calib_changed()
        self.health_cache = None
        return {"kind": kind, "value": value, "sd": sd, "n": len(vals), "temp": temp, "hum": hum, "ts": now,
                "suggest": self.suggest_dry()}

    # ------------------------------------------------------------------ the calibration copy on the board
    # The board (esp32-1.7 and later) keeps a copy of the calibration, so a new computer, or the person you give
    # the plant waterer to, gets it without calibrating again. Changes made here are saved here and then copied
    # over the board's. A copy on the board that is newer than this computer's (made from another computer) is
    # loaded instead. Loading only adds: no reading or pump measurement saved here is deleted.
    def calib_ts(self):
        """When this computer's calibration last changed (its clock), 0 = never calibrated."""
        ts = self.db.get_setting("calib_ts", None)
        if ts is None:                           # before 2026.12.29: from what's been recorded
            rows = [r["ts"] for r in self.db.baselines()] + [r["ts"] for r in self.db.flows()] + \
                   [e["ts"] for e in (self.db.get_setting("calib_log", []) or [])]
            ts = float(max(rows)) if rows else 0.0
            self.db.set_setting("calib_ts", ts)
        return float(ts)

    def calib_changed(self):
        self.db.set_setting("calib_ts", max(self.clock.now(), self.calib_ts() + 1))
        self.calib_note, self.calib_err, self.calib_next = None, None, 0.0

    def calib_payload(self):
        s = self.settings
        r1 = lambda v: None if v is None else round(float(v), 1)
        latest = {}
        for b in self.db.baselines():
            latest[b["kind"]] = b
        data = {"v": 1, "app": U.current_version(), "soil": {k: s[k] for k in CAL_KEYS},
                "base": [[b["kind"], round(b["ts"]), r1(b["value"]), r1(b["sd"]), b["n"], r1(b["temp"]), r1(b["hum"])]
                         for b in latest.values()],
                "flow": [[round(f["ts"]), r1(f["secs"]), r1(f["ml"]), f["speed"], f["dir"]] for f in self.db.flows()][-20:]}
        while len(json.dumps(data, separators=(",", ":"))) > 2900 and data["flow"]:
            data["flow"] = data["flow"][1:]
        return data

    def calib_adopt(self, data, ts):
        """Load a copy from the board: its numbers, plus any readings and pump measurements not here yet."""
        if not isinstance(data, dict):
            raise ValueError("the copy on the plant waterer isn't one this app can read")
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
        soil = data.get("soil") or {}
        patch = {k: soil[k] for k in CAL_KEYS if num(soil.get(k))}
        have = {(b["kind"], round(b["ts"])) for b in self.db.baselines()}
        for row in data.get("base") or []:
            kind, bts, value, sd, n, temp, hum = (list(row) + [None] * 7)[:7]
            if kind in self.BASELINES and num(bts) and num(value) and (kind, round(bts)) not in have:
                self.db.add_baseline(bts, kind, value, sd, n, temp, hum, "copied from the plant waterer")
        have = {round(f["ts"]) for f in self.db.flows()}
        added = 0
        for row in data.get("flow") or []:
            fts, secs, ml, speed, direction = (list(row) + [None] * 5)[:5]
            if num(fts) and num(secs) and num(ml) and secs > 0 and ml > 0 and round(fts) not in have:
                self.db.add_flow(fts, secs, ml, int(speed or 255), -1 if (direction or 1) < 0 else 1)
                added += 1
        if patch:
            self.save_settings(patch)
        if added:
            self.save_settings({"controller": self.plan_to_controller()})
        self.db.set_setting("calib_ts", float(ts))
        self.health_cache = None

    async def sync_calib(self, st):
        """Called with each status: copy the calibration to the board, or load the board's if it's newer."""
        board_ts = st.get("calib_ts")
        if board_ts is None or self.device is None or time.time() < self.calib_next:
            return
        board_ts, local = int(board_ts), self.calib_ts()
        if board_ts == int(local):
            return
        try:
            if board_ts > local:
                async with self.lock:
                    got = await self.device.calib_get()
                if int(got.get("calib_ts") or 0) == board_ts and got.get("calib"):
                    self.calib_adopt(got["calib"], board_ts)
                    self.calib_note = {"ts": board_ts, "text": "Loaded the calibration kept on the plant waterer."}
                    log.info("calibration loaded from the plant waterer (made %s)", time.strftime("%Y-%m-%d %H:%M", time.localtime(board_ts)))
                    return
                if local <= 0:                   # it says it has one but sent none: nothing to load or send
                    self.calib_next = time.time() + 300
                    return
            async with self.lock:
                await self.device.calib_put(int(local), self.calib_payload())
            st["calib_ts"] = int(local)
            self.calib_err = None
            log.info("calibration copied to the plant waterer")
        except (DeviceError, ValueError, TypeError, KeyError) as e:
            self.calib_err = str(e)
            self.calib_next = time.time() + 60
            log.warning("couldn't copy the calibration to or from the plant waterer: %s", e)

    def calib_state(self):
        st = self.status if self.connected else None
        board_ts = (st or {}).get("calib_ts")
        local = self.calib_ts()
        return {"local_ts": local or None, "board_ts": board_ts or None,
                "on_board": None if st is None else board_ts is not None,
                "same": board_ts is not None and int(board_ts) == int(local),
                "note": self.calib_note, "error": self.calib_err}

    def baselines_state(self):
        rows = self.db.baselines()
        latest = {}
        for r in rows:
            latest[r["kind"]] = r
        return {"latest": latest, "history": rows[-60:], "suggest_dry": self.suggest_dry()}

    # ------------------------------------------------------------------ Wi-Fi change on a connected board
    async def change_wifi(self, ssid, password):
        """Send a connected board a different Wi-Fi. It tries it and goes back to the old one if it can't join."""
        ssid = (ssid or "").strip()
        if not ssid or len(ssid) > 32:
            raise ValueError("Type the Wi-Fi name (up to 32 characters).")
        if len(password) > 63 or 0 < len(password) < 8:
            raise ValueError("Wi-Fi passwords are 8 to 63 characters. Check it and try again.")
        if self.setup_ap or (not self.connected and await probe_setup()):
            return await self.send_wifi(ssid, password)      # it's in setup mode: the setup route
        if not self.connected or self.device is None:
            raise ValueError("The plant waterer isn't connected. Click Connect (top of this tab) first.")
        if not caps(self.status)["wifi_change"]:
            raise ValueError("This plant waterer's program can't change Wi-Fi while connected: update it first "
                             "(Plant waterer program, below).")
        old = (self.status or {}).get("wifi")
        async with self.lock:
            res = await self.device.wifi_change(ssid, password)
        self.wifi_change = {"ssid": ssid, "back_to": old, "ts": time.time()}
        self.wifi_note = {"ok": None, "text": f"The plant waterer is restarting to try “{ssid}”. If it can't join "
                                              f"within about 40 seconds it goes back to “{old}” by itself."}
        return {"ok": True, **res}

    async def change_key(self, new):
        """Setup -> Address and key -> Change its key: on the plant waterer and in this app together."""
        new = (new or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9._-]{4,32}", new):
            raise ValueError("Use 4 to 32 letters or numbers (dots, dashes and underscores are fine too), no spaces.")
        if new == self.settings["api_key"]:
            return {"ok": True, "text": "That's already its key."}
        if not self.sim:
            if not self.connected or self.device is None:
                raise ValueError("It isn't connected: click Connect first, so the app can tell it the new key.")
            if not caps(self.status)["key_change"]:
                raise ValueError("Its program can't change its key yet: update it first (Plant waterer program, below).")
            try:
                async with self.lock:
                    await self.device.set_key(new)
            except DeviceError as e:
                # the answer may have been lost after it saved the new key: ask with the new key before giving up
                try:
                    async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=2.0)) as client:
                        r = await client.get(f"http://{self.settings['device_host']}/status", params={"k": new})
                    took = ours(r) == "ok"
                except httpx.HTTPError:
                    took = False
                if not took:
                    raise ValueError(f"The plant waterer didn't take the new key ({e}). Its key is unchanged.") from e
        self.save_settings({"api_key": new})       # this app now uses it too (and reconnects with it)
        return {"ok": True, "text": f"Changed: the plant waterer and this app now both use “{new}”."}

    KEEP_ON_CLEAR = ("device_host", "api_key", "auto_find", "auto_update")   # how to reach it, and app updates

    def clear_local(self):
        """Setup -> Clear this computer's data: every reading, watering, plant score, alert, model fit and setting
        goes, except how to reach the plant waterer and the auto-update choice. The watering plan goes back to Off
        (the board follows the app's settings). The calibration and pump rate come back from the plant waterer,
        which keeps a copy, the next time it connects."""
        s = self.settings
        keep = {k: s[k] for k in self.KEEP_ON_CLEAR}
        self.db.clear_data(["plan_default_off", "auto_update_last", "boot"])
        self.secrets.clear()                       # and the Wi-Fi passwords it kept
        self.pending_secret = None
        self.db.set_setting("settings", keep)
        if self.boot is not None and self.status:
            self.db.set_setting("seq_floor", {"boot": self.boot, "seq": int(self.status.get("last_seq") or 0)})
            self.db.set_setting("rd_floor", {"boot": self.boot, "seq": int(self.status.get("rd_seq") or 0)})
        self.recent.clear()
        self.health_cache = None
        self.calib_note = self.calib_err = None
        self.calib_next = 0.0
        self.flow_run = None
        self.last_store = 0.0
        log.info("this computer's data was cleared")
        return {"ok": True}

    def wifi_networks(self, rescan=False):
        """Networks this computer can see (Linux), and the one it's on, for the Wi-Fi name's list."""
        if self.sim:
            return {"networks": [{"ssid": "simulated-2G", "band": "2.4"}, {"ssid": "simulated-5G", "band": "5"}],
                    "current": "simulated-5G"}
        return {"networks": hostwifi.visible_networks(rescan), "current": hostwifi.current()[1]}

    # ------------------------------------------------------------------ background
    def background_state(self):
        st = BG.status()
        st["this_is_background"] = self.background_proc
        st["this_port"] = self.port
        st.update(runlog.report(self.data_dir))
        return st

    def keep_after_logout(self):
        """Setup -> Run in the background -> Keep it running after I log out (Linux)."""
        if self.sim:
            raise ValueError("Not in simulator mode.")
        if BG.kind() != "systemd":
            raise ValueError("Only on Linux: on a Mac the background app runs while you're logged in.")
        if not BG.keep_after_logout():
            raise ValueError(f"This computer wants an administrator for that. Open a Terminal and run: {BG.LINGER_CMD}")
        return self.background_state()

    def set_background(self, on):
        if self.sim:
            raise ValueError("Not in simulator mode.")
        if on:
            st = BG.enable(BG.PORT, self.data_dir)
        else:
            st = BG.disable()
        st["this_is_background"] = self.background_proc
        st.update(runlog.report(self.data_dir))
        return st

    # ------------------------------------------------------------------ pump commands
    async def cmd(self, name, *args):
        if self.device is None:
            raise DeviceError("No plant waterer found yet: see the setup steps at the top of the page.")
        async with self.lock:
            st = await getattr(self.device, name)(*args)
        self.status = st
        return st


# ---------------------------------------------------------------------- finding the board

SETUP_HOSTS = ("192.168.4.1",)                   # the ESP32's address on its own setup Wi-Fi
MDNS_NAME = "plantwaterer.local"


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))        # no packet is sent; just picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def ours(r):
    """Is this HTTP answer from a plant waterer? Returns 'ok', 'key' (wrong key), 'setup' or None."""
    if r.status_code == 403 and "wrong key" in r.text:
        return "key"
    if r.status_code != 200 or "giga-waterer" not in r.text:
        return None
    try:
        return "setup" if r.json().get("setup") else "ok"
    except ValueError:
        return None


def mdns_query(name=MDNS_NAME, timeout=1.5):
    """Ask the local network who is `name` (multicast DNS), without needing Avahi or Bonjour. Returns IPv4 strings."""
    qid = random.randint(1, 0xFFFF)
    qname = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    packet = struct.pack(">HHHHHH", qid, 0, 1, 0, 0, 0) + qname + struct.pack(">HH", 1, 0x8001)  # A, IN + unicast reply
    found = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        ip = local_ip()
        if ip:
            with contextlib.suppress(OSError):
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
        sock.settimeout(timeout)
        sock.sendto(packet, ("224.0.0.251", 5353))
        end = time.time() + timeout
        while time.time() < end and not found:
            sock.settimeout(max(0.05, end - time.time()))
            try:
                data, _ = sock.recvfrom(2048)
            except (socket.timeout, OSError):
                break
            found += parse_a_records(data, qname)
    except OSError:
        pass
    finally:
        sock.close()
    return found


def parse_a_records(data, qname):
    """The IPv4 addresses for qname in a DNS answer (good enough for a one-question mDNS reply)."""
    out = []
    try:
        _, flags, qd, an, ns, ar = struct.unpack(">HHHHHH", data[:12])
        if not flags & 0x8000:
            return out
        pos = 12

        def skip_name(p):
            while True:
                n = data[p]
                if n == 0:
                    return p + 1
                if n & 0xC0 == 0xC0:
                    return p + 2
                p += n + 1
        for _ in range(qd):
            pos = skip_name(pos) + 4
        for _ in range(an + ns + ar):
            pos = skip_name(pos)
            rtype, _, _, rdlen = struct.unpack(">HHIH", data[pos:pos + 10])
            pos += 10
            if rtype == 1 and rdlen == 4:
                out.append(socket.inet_ntoa(data[pos:pos + 4]))
            pos += rdlen
    except (IndexError, struct.error):
        pass
    return out


async def resolve_name(name=MDNS_NAME):
    """plantwaterer.local through the computer's own resolver (macOS, Linux with Avahi), else a direct mDNS query."""
    hosts = []
    with contextlib.suppress(OSError, UnicodeError, asyncio.TimeoutError):
        infos = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(name, 80, family=socket.AF_INET), 3)
        hosts = [i[4][0] for i in infos]
    if not hosts:
        hosts = await asyncio.to_thread(mdns_query, name)
    return list(dict.fromkeys(hosts))


async def find_by_name(key="", name=MDNS_NAME):
    """The ESP32 announces itself as plantwaterer.local; try that before scanning."""
    for host in await resolve_name(name):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(2.0, connect=1.5)) as client:
                r = await client.get(f"http://{host}/status", params={"k": key} if key else None)
            kind = ours(r)
            if kind in ("ok", "key"):
                return {"ip": local_ip(), "found": [{"host": host, "key_ok": kind == "ok"}]}
        except httpx.HTTPError:
            pass
    return None


async def probe_setup():
    """A board in Wi-Fi setup mode, if this computer has joined its Plant-Waterer-Setup network."""
    async with httpx.AsyncClient(timeout=httpx.Timeout(1.5, connect=1.0)) as client:
        for host in SETUP_HOSTS:
            try:
                r = await client.get(f"http://{host}/status")
            except httpx.HTTPError:
                continue
            if ours(r) == "setup":
                j = r.json()
                nets = sorted({n["ssid"]: n for n in j.get("networks", []) if n.get("ssid")}.values(),
                              key=lambda n: -n.get("rssi", -100))
                return {"host": host, "board": j.get("board", "esp32"), "networks": nets}
            if r.status_code == 200 and ("Plant-Waterer" in r.text or "plant waterer" in r.text.lower()):
                return {"host": host, "board": "esp32", "networks": []}
    return None


async def locate(key=""):
    return await find_by_name(key) or await scan(key)


async def scan(key=""):
    """Look for the board on this computer's /24 network."""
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
                    kind = ours(r)
                    if kind in ("ok", "key"):
                        found.append({"host": str(host), "key_ok": kind == "ok"})
                except (httpx.HTTPError, ValueError):
                    pass
        await asyncio.gather(*(probe(h) for h in net.hosts() if str(h) != ip))
    return {"ip": ip, "found": found}
