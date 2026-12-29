"""Talking to the plant waterer (ESP32) over Wi-Fi, plus a simulated one for trying the app without hardware.

Both expose the same async methods: status, events, config, hold, run, stop, reset.
"""

import collections
import copy
import json
import math
import random
import time

import httpx


class Clock:
    """Wall-clock time, optionally sped up (simulator only)."""

    def __init__(self, speed=1.0, start=None):
        self.speed = speed
        self.real0 = time.time()
        self.t0 = start if start is not None else self.real0

    def now(self):
        return self.t0 + (time.time() - self.real0) * self.speed


class ManualClock:
    """A clock you set by hand, for generating history quickly."""

    speed = 1.0

    def __init__(self, t):
        self.t = t

    def now(self):
        return self.t


class DeviceError(Exception):
    pass


class HttpDevice:
    """The real board (ESP32). Every call is a short HTTP GET to the sketch's tiny web server."""

    def __init__(self, host, key=""):
        self.host = host.strip()
        self.key = key
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=2.0))

    @property
    def base(self):
        h = self.host
        return h if h.startswith("http") else f"http://{h}"

    async def _get(self, path, _body=None, **params):
        if self.key:
            params["k"] = self.key
        try:
            if _body is None:
                r = await self.client.get(self.base + path, params=params)
            else:
                r = await self.client.post(self.base + path, params=params, content=_body,
                                           headers={"Content-Type": "application/json"})
        except httpx.HTTPError as e:
            raise DeviceError(f"can't reach the plant waterer at {self.host}: {e.__class__.__name__}") from e
        if r.status_code == 403:
            raise DeviceError("the plant waterer refused the key: check the key under Setup → Connect → Address and key matches the board's")
        if r.status_code != 200:
            raise DeviceError(f"the plant waterer answered {r.status_code}")
        return r.json()

    async def status(self):
        return await self._get("/status")

    async def events(self, since):
        return await self._get("/events", since=since)

    async def readings_log(self, since, n=120):
        """The readings the board kept for the app (esp32-2.0): one every 5 minutes, the last 4 days, oldest first."""
        return await self._get("/log", since=since, n=n)

    async def config(self, **cfg):
        params = {}
        for k, v in cfg.items():
            if isinstance(v, bool):
                v = int(v)
            params[k] = v
        return await self._get("/config", **params)

    async def hold(self, direction=1, speed=None):
        p = {"dir": -1 if direction < 0 else 1}
        if speed:
            p["speed"] = int(speed)
        return await self._get("/hold", **p)

    async def run(self, ms, direction=1):
        return await self._get("/run", ms=int(ms), dir=-1 if direction < 0 else 1)

    async def stop(self):
        return await self._get("/stop")

    async def reset(self):
        return await self._get("/reset")

    async def calib_get(self):
        """The calibration copy kept on the board (esp32-1.7 and later): {"calib_ts", "calib"}."""
        return await self._get("/calib")

    async def calib_put(self, ts, data):
        """Store this app's calibration on the board, replacing its copy."""
        return await self._get("/calib", _body=json.dumps(data, separators=(",", ":")), ts=int(ts))

    async def set_key(self, new):
        """Give the board a new key (esp32-1.9); this request still carries the current one."""
        return await self._get("/key", new=new)

    async def wifi_forget(self):
        """Wipe the board for the next person; it restarts into setup mode. esp32-1.8 and later erase everything
        saved on it but the calibration copy (Wi-Fi, app key, watering settings and plan, last watering); older
        programs forget only the Wi-Fi."""
        try:
            return await self._get("/wifi", forget=1)
        except DeviceError:
            return {"ok": True}               # it restarts as it answers, so the reply can get cut off

    async def wifi_change(self, ssid, password):
        """Try another Wi-Fi (esp32-1.5 and later). The board restarts; if it can't join, it goes back."""
        try:
            return await self._get("/wifi", ssid=ssid, **{"pass": password})
        except DeviceError as e:
            if "answered 400" in str(e):
                raise ValueError("The plant waterer didn't accept that Wi-Fi name or password.") from e
            return {"ok": True}               # it restarts as it answers, so the reply can get cut off

    async def close(self):
        await self.client.aclose()


# ---------------------------------------------------------------------------- simulator

STATE_NAMES = ["wet", "dry_wait", "watering", "soak", "lockout"]
WET, DRY_WAIT, WATERING, SOAK, LOCKOUT = range(5)


class SimPlant:
    """A made-up pot: dries faster when warm and dry air, slower in humid air; watering wets it."""

    AIR, WATER = 640.0, 0.0          # the ESP32 + capacitive sensor's scale

    def __init__(self, seed=1):
        self.rng = random.Random(seed)
        self.soil = 180.0
        self.pending = 0.0           # water still soaking in (counts)
        self.true_per_s = 7.1        # counts per second of pumping at full speed

    def env(self, t):
        lt = time.localtime(t)
        hour = lt.tm_hour + lt.tm_min / 60
        doy = lt.tm_yday
        season = math.sin(2 * math.pi * (doy - 110) / 365)          # warm mid-summer
        temp = 21 + 4 * season + 3 * math.sin(2 * math.pi * (hour - 9) / 24)
        hum = 50 - 8 * season - 10 * math.sin(2 * math.pi * (hour - 9) / 24)
        # slow weather swings over a few days
        weather = math.sin(t / (3.3 * 86400)) + 0.5 * math.sin(t / (1.7 * 86400))
        rain = math.sin(t / (2.1 * 86400) + 1.3) + 0.6 * math.sin(t / (0.9 * 86400))   # humid spells
        temp += 1.5 * weather
        hum += -3 * weather + 9 * rain
        return temp, max(15.0, min(95.0, hum))

    def drying_rate(self, temp, hum):
        """counts per hour"""
        level = max(0.05, (self.AIR - self.soil) / (self.AIR - self.WATER))
        return 8.3 * (1 + 0.07 * (temp - 21)) * (1.25 - 0.9 * hum / 100) * level ** 0.6

    def step(self, t, dt, pump_speed_fwd):
        temp, hum = self.env(t)
        self.soil += self.drying_rate(temp, hum) * dt / 3600
        if pump_speed_fwd > 0:
            self.pending += self.true_per_s * pump_speed_fwd / 255 * dt
        absorbed = self.pending * (1 - math.exp(-dt / 360))
        self.pending -= absorbed
        self.soil = max(self.WATER + 30, min(self.AIR, self.soil - absorbed))

    def read(self, t):
        temp, hum = self.env(t)
        return (self.soil + self.rng.gauss(0, 3.0),
                temp + self.rng.gauss(0, 0.15), hum + self.rng.gauss(0, 0.8))


class SimBoard:
    """The sketch's logic ported to Python, running against SimPlant."""

    def __init__(self, clock, seed=1):
        self.clock = clock
        self.plant = SimPlant(seed)
        self.boot = clock.now()
        self.t = self.boot
        self.cfg = {"dry": 385, "hold_ms": 0, "pump_ms": 30000, "soak_ms": 300000, "speed": 255,
                    "max_temp": 35.0, "max_tries": 3, "auto": True, "every_min": 0, "sensor": True,
                    "run_max_ms": 900000}
        self.last_auto = 0              # ms: last automatic watering (the schedule counts from it)
        self.wifi = "simulated"
        self.calib, self.calib_ts = None, 0      # the app's calibration copy (esp32-1.7)
        self.state = WET
        self.dry_since = 0
        self.soak_start = 0
        self.tries = 0
        self.pumping = False
        self.src = "-"
        self.dir = 1
        self.pump_start = 0
        self.pump_until = 0
        self.soil_at_start = 0
        self.speed_now = 0
        self.evlog = []
        self.seq = 0
        self.rdlog = collections.deque(maxlen=4 * 24 * 12)   # like esp32-2.0: a reading every 5 minutes, 4 days
        self.rd_seq, self.last_rd = 0, None
        self.soil, self.temp, self.hum = self.plant.read(self.t)

    def ms(self, t=None):
        return int(((self.t if t is None else t) - self.boot) * 1000)

    # -- pump
    def _start(self, direction, speed, dur_ms, src):
        if self.pumping:
            self._stop()
        self.pumping, self.src, self.dir = True, src, (1 if direction >= 0 else -1)
        self.pump_start = self.ms()
        self.pump_until = self.pump_start + dur_ms
        self.soil_at_start = int(self.soil)
        self.speed_now = speed

    def _stop(self, at_ms=None):
        if not self.pumping:
            return
        end = self.ms() if at_ms is None else at_ms
        self.seq += 1
        self.evlog.append({"seq": self.seq, "end_ms": end, "dur_ms": end - self.pump_start, "dir": self.dir,
                            "src": self.src, "soil_before": self.soil_at_start})
        self.evlog = self.evlog[-16:]
        self.pumping, self.src = False, "-"

    # -- control loop, same as the sketch
    def _control(self):
        c, now = self.cfg, self.ms()
        dry = self.soil > c["dry"]
        wet = self.soil < c["dry"] - 18
        hot = self.temp is not None and self.temp > c["max_temp"]
        if (c["auto"] and c["every_min"] and not hot and not self.pumping and self.state not in (WATERING, SOAK, LOCKOUT)
                and now - self.last_auto >= c["every_min"] * 60000):
            self._start(1, c["speed"], c["pump_ms"], "S")
            self.last_auto = now
            self.tries, self.state = 1, WATERING
            return
        if self.state == WET:
            if dry:
                self.state, self.dry_since = DRY_WAIT, now
        elif self.state == DRY_WAIT:
            if wet:
                self.state, self.tries = WET, 0
            elif c["auto"] and c["sensor"] and not hot and not self.pumping and now - self.dry_since >= c["hold_ms"]:
                self._start(1, c["speed"], c["pump_ms"], "A")
                self.last_auto = now
                self.tries, self.state = 1, WATERING
        elif self.state == WATERING:
            if not self.pumping or self.src not in ("A", "S"):
                self.state, self.soak_start = SOAK, now
        elif self.state == SOAK:
            if now - self.soak_start >= c["soak_ms"]:
                if not dry:
                    self.state, self.tries = WET, 0
                elif not c["sensor"] or not c["auto"]:
                    self.state, self.dry_since = DRY_WAIT, now
                elif self.tries >= c["max_tries"]:
                    self.state = LOCKOUT
                elif c["auto"] and not hot and not self.pumping:
                    self._start(1, c["speed"], c["pump_ms"], "A")
                    self.tries += 1
                    self.state = WATERING
                else:
                    self.state, self.dry_since = DRY_WAIT, now
        elif self.state == LOCKOUT:                     # paused: ends when wet, on Resume, or when watering is off
            if wet:
                self.state, self.tries = WET, 0
            elif not c["auto"]:
                self.state, self.dry_since, self.tries = DRY_WAIT, now, 0

    def advance(self, until=None):
        until = self.clock.now() if until is None else until
        while self.t < until:
            step = 1.0 if self.pumping else 10.0
            step = min(step, until - self.t)
            fwd = self.speed_now if (self.pumping and self.dir > 0) else 0
            self.plant.step(self.t, step, fwd)
            self.t += step
            if self.pumping and self.ms() >= self.pump_until:
                self._stop(self.pump_until)
            if self.pumping and self.src == "H" and self.ms() - self.pump_start > 60000 * self.clock.speed:
                self._stop()
            s, tt, h = self.plant.read(self.t)
            self.soil = s if self.soil is None else 0.7 * self.soil + 0.3 * s
            self.temp, self.hum = tt, h
            self._control()
            if self.t - self.boot >= 60 and (self.last_rd is None or self.t - self.last_rd >= 300):
                self.last_rd = self.t
                self.rd_seq += 1
                self.rdlog.append((self.rd_seq, self.t, round(self.soil, 1), round(self.temp, 2), round(self.hum, 1),
                                   STATE_NAMES[self.state], int(self.pumping)))

    def _status(self):
        now = self.ms()
        return {
            "id": "giga-waterer", "fw": "sim/1.0", "board": "esp32", "uptime_ms": now,
            "soil": round(self.soil, 1), "soil_raw": int(self.soil), "temp": round(self.temp, 2),
            "hum": round(self.hum, 1), "state": STATE_NAMES[self.state], "dry": self.soil > self.cfg["dry"],
            "dry_for_ms": now - self.dry_since if self.state == DRY_WAIT else 0, "tries": self.tries,
            "pumping": self.pumping, "pump_src": self.src, "pump_dir": self.dir,
            "pump_left_ms": max(0, self.pump_until - now) if self.pumping else 0,
            "last_seq": self.seq, "rssi": -55, "wifi": self.wifi, "wifi_fail": "", "clock": True,
            "calib_ts": self.calib_ts,
            "wipe": 3,
            "baked": False,
            "keyset": 1,
            "rd_seq": self.rd_seq,
            "next_ms": (max(0, self.last_auto + self.cfg["every_min"] * 60000 - now) if self.cfg["every_min"] else -1),
            "cfg": dict(self.cfg),
        }

    # -- the same API as HttpDevice
    async def status(self):
        self.advance()
        return self._status()

    async def events(self, since):
        self.advance()
        return {"uptime_ms": self.ms(), "events": [e for e in self.evlog if e["seq"] > since]}

    async def readings_log(self, since, n=120):
        self.advance()
        rows = [r for r in self.rdlog if r[0] > since][:max(1, min(120, n))]
        return {"last": self.rd_seq, "every_s": 300,
                "r": [[q, int(self.t - t), soil, temp, hum, st, p] for q, t, soil, temp, hum, st, p in rows]}

    async def config(self, **cfg):
        self.advance()
        had_schedule = self.cfg["every_min"]
        for k, v in cfg.items():
            if k in self.cfg:
                self.cfg[k] = bool(int(v)) if k in ("auto", "sensor") else type(self.cfg[k])(v)
        if self.cfg["every_min"] and not had_schedule:
            self.last_auto = self.ms()               # a new schedule: first watering one interval from now
        if not self.cfg["auto"] and self.pumping and self.src in ("A", "S"):
            self._stop()
        return self._status()

    async def hold(self, direction=1, speed=None):
        self.advance()
        d = -1 if direction < 0 else 1
        if self.pumping and self.src == "H" and self.dir == d:
            if self.ms() - self.pump_start < 60000 * self.clock.speed:
                self.pump_until = self.ms() + int(700 * self.clock.speed)
        else:
            self._start(d, speed or self.cfg["speed"], int(700 * self.clock.speed), "H")
        return self._status()

    async def run(self, ms, direction=1):
        self.advance()
        self._start(direction, self.cfg["speed"], int(min(ms, 900000)), "M")
        return self._status()

    async def stop(self):
        self.advance()
        self._stop()
        return self._status()

    async def reset(self):
        self.advance()
        self.tries = 0
        self.state = DRY_WAIT if self.soil > self.cfg["dry"] else WET
        self.dry_since = self.ms()
        return self._status()

    async def calib_get(self):
        return {"calib_ts": self.calib_ts, "calib": copy.deepcopy(self.calib)}

    async def calib_put(self, ts, data):
        if len(json.dumps(data, separators=(",", ":"))) > 3000:
            raise DeviceError("the plant waterer answered 400")
        self.calib, self.calib_ts = copy.deepcopy(data), int(ts)
        return {"ok": True, "calib_ts": self.calib_ts}

    async def set_key(self, new):
        return {"ok": True}

    async def wifi_forget(self):
        """Like esp32-1.8: everything but the calibration copy goes, and watering is off until an app sets a plan."""
        if self.pumping:
            self._stop()
        self.cfg.update(dry=385, hold_ms=0, pump_ms=30000, soak_ms=300000, speed=255, max_temp=35.0, max_tries=3,
                        auto=False, every_min=0, sensor=True)
        self.last_auto, self.tries, self.state = 0, 0, WET
        return {"ok": True, "next": "setup mode", "kept": "calibration", "sim": True}

    async def wifi_change(self, ssid, password):
        self.wifi = ssid
        return {"ok": True, "next": "trying", "sim": True}

    async def close(self):
        pass
