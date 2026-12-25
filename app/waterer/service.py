"""The background service: polls the plant waterer (ESP32 or GIGA), logs data, refits the model, checks pump runs,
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
    "air": 855,                # soil reading in air (bone dry)
    "water": 317,              # soil reading in water
    "wet_target": 470,         # reading a good watering should reach
    "check_min": 30,           # minutes after a pump run to check the soil got wetter
    "min_drop": 8,             # smallest drop in the reading that counts as "wetter"
    "offline_alert_min": 5,    # alert if the board can't be reached for this long
    "desktop_notify": True,    # pop-up notifications from the operating system
    "dry_soil": 0,             # your recorded "this is dry" reading (0 = not recorded yet)
    "wet_soil": 0,             # your recorded "just watered" reading
    "auto_find": True,         # look for the board on the network when it isn't answering
    "controller": {"dry": 640, "hold_min": 0.0, "pump_s": 30.0, "soak_min": 5.0, "speed": 255,
                   "max_temp": 35.0, "max_tries": 3, "auto": True},
}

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
    """'giga-waterer/esp32-1.4' -> (1, 4); None if it isn't an ESP32 version."""
    m = re.search(r"esp32-(\d+)\.(\d+)", fw or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


# The ESP32 + capacitive sensor on 3.3 V reads lower than the GIGA build: about 640 in air and 0 in water.
# These replace the GIGA numbers above the first time an ESP32 answers, unless they were changed by hand.
GIGA_CAL, GIGA_DRY = {"air": 855, "water": 317, "wet_target": 470}, 640
ESP32_CAL, ESP32_DRY = {"air": 640, "water": 0, "wet_target": 180}, 385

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
            self.error = self.found_note or "Looking for your plant waterer on this network..."
            await self.auto_find()
            return
        try:
            async with self.lock:
                st = await self.device.status()
        except DeviceError as e:
            self._offline(str(e), now)
            if time.time() - (self.fail_since or time.time()) > 15:
                await self.auto_find()           # it may have a new address after a router restart
            return
        real_now = time.time()
        if self.fail_since and real_now - self.fail_since > 60:
            log.info("plant waterer back online")
        self.connected, self.error, self.last_ok, self.fail_since = True, None, real_now, None
        self.setup_ap, self.wifi_sent, self.found_note, self.setup_fail = None, None, None, None
        if self.auto_wifi is not None:           # connected again: don't leave this computer on the setup Wi-Fi
            await self.setup_leave()
        self.status = st
        if st.get("board") == "esp32":
            self.adopt_board_defaults("esp32")
            s = self.settings
        up = st["uptime_ms"] / 1000

        # which boot of the board is this? (its event numbers restart after a reset)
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

        # keep the board's settings in step with the app's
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
                       f"The plant waterer watered {st['cfg']['max_tries']} times in a row and the soil is still dry, so "
                       f"it stopped (its light flashes fast). Refill the water bag and check the tubing, then press "
                       f"'Clear stop' in the app.", ref=f"{self.boot}:{st['last_seq']}")

        self.check_pump_effect(now)

        if now - self.last_prune > 3600:
            self.db.prune(now - s["retention_days"] * 86400)
            self.last_prune = now

        latest = self.db.latest_model()
        if (latest is None or now - latest["ts"] >= s["refit_hours"] * 3600) and not self.refit_running:
            await asyncio.to_thread(self.refit)

    def adopt_board_defaults(self, board):
        """Once per board type: swap GIGA default numbers still in place for the ESP32's (never hand-set ones)."""
        if self.db.get_setting("defaults_for", None) == board:
            return
        s, patch = self.settings, {}
        for k, v in GIGA_CAL.items():
            if s[k] == v:
                patch[k] = ESP32_CAL[k]
        if s["controller"]["dry"] == GIGA_DRY:
            patch["controller"] = {"dry": ESP32_DRY}
        if patch:
            log.info("using the ESP32 sensor defaults: %s", patch)
            self.save_settings(patch)
        self.db.set_setting("defaults_for", board)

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
                                   f"is 5 GHz only). Click Set up its Wi-Fi and try again.")
        elif age > 150:
            self.wifi_sent = None
            self.setup_fail = (f"The plant waterer hasn't shown up on “{sent['ssid']}”. If its blue light blinks slowly "
                               f"again, it couldn't join: the password was probably wrong. Try the setup again.")

    def firmware_state(self):
        """What the Settings card shows: the board's program, the one that came with the app, and whether to offer it."""
        st = self.status or {}
        if not self.connected or self.sim or st.get("board") != "esp32":
            return None
        b = bundled_firmware()
        have, new = fw_version(st.get("fw")), fw_version(b and b["fw"])
        return {"board": st.get("fw"), "bundled": b and b["fw"], "newer": bool(have and new and new > have),
                "can_update": bool(have and have >= (1, 4))}

    async def update_firmware(self):
        """Settings -> 'Update the plant waterer': send the program that came with the app to the board over Wi-Fi.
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
                             f"into this computer by USB and run: bash setup-giga.sh --esp32 (build deck Step 13). "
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
            raise ValueError("The plant waterer refused the key: check the App key in Settings matches the board's.")
        if r.status_code == 404:
            raise ValueError("This plant waterer's program is too old to update from the app. Once, plug it into this "
                             "computer by USB and run: bash setup-giga.sh --esp32 (build deck Step 13).")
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

    async def setup_start(self):
        """The 'Set up its Wi-Fi' button: put this computer on Plant-Waterer-Setup and read the board's network list."""
        if self.sim:
            raise ValueError("Not available in simulator mode.")
        ap = await probe_setup()
        if ap:                                   # already on it (joined by hand)
            self.setup_ap, self.setup_fail = ap, None
            return {"setup": ap}
        if not self.wifi_backend:
            raise ValueError("The app can't switch Wi-Fi on this computer. Open the Wi-Fi menu and join "
                             "“Plant-Waterer-Setup” (password plantsetup): this page then shows the form.")
        if await asyncio.to_thread(hostwifi.can_see_setup) is False:
            raise ValueError("This computer can't see the Wi-Fi “Plant-Waterer-Setup” right now. Is the plant waterer "
                             "plugged in, with its blue light blinking slowly? Every 10 minutes it spends a minute "
                             "retrying its old Wi-Fi (light off): wait until it blinks, then try again.")
        prev, home = await asyncio.to_thread(hostwifi.current)
        self.setup_fail, self.wifi_sent = None, None
        try:
            await asyncio.to_thread(hostwifi.join_setup)
        except hostwifi.WifiError as e:
            raise ValueError(f"{e}. Is the plant waterer's blue light blinking slowly? If not, wait until it blinks, "
                             f"then try again.") from e
        self.auto_wifi = {"prev": prev, "home": home}
        for _ in range(20):
            ap = await probe_setup()
            if ap:
                break
            await asyncio.sleep(1)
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
                               f"type its key in Settings.")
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
        self.next_find = time.time() + 15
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
            self.alert("offline", "Can't reach the plant waterer",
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
            raise DeviceError("No plant waterer found yet: see the setup steps at the top of the page.")
        async with self.lock:
            st = await getattr(self.device, name)(*args)
        self.status = st
        return st


# ---------------------------------------------------------------------- finding the board

SETUP_HOSTS = ("192.168.4.1", "192.168.3.1")     # ESP32 and GIGA setup-mode addresses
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
                return {"host": host, "board": "giga" if host.endswith(".3.1") else "esp32", "networks": []}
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
