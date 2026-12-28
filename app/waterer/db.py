"""SQLite storage: readings, pump runs, user adjustments, model snapshots and settings."""

import bisect
import json
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    ts REAL NOT NULL, soil REAL, temp REAL, hum REAL, state TEXT, pumping INTEGER
);
CREATE INDEX IF NOT EXISTS readings_ts ON readings(ts);

CREATE TABLE IF NOT EXISTS waterings (
    id INTEGER PRIMARY KEY, boot REAL NOT NULL, seq INTEGER NOT NULL,
    ts_start REAL NOT NULL, ts_end REAL NOT NULL, dur_s REAL NOT NULL,
    dir INTEGER NOT NULL, src TEXT NOT NULL, soil_before REAL,
    UNIQUE(boot, seq)
);
CREATE INDEX IF NOT EXISTS waterings_ts ON waterings(ts_end);

CREATE TABLE IF NOT EXISTS adjustments (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, pct REAL NOT NULL,
    source TEXT NOT NULL, before_json TEXT, after_json TEXT, note TEXT,
    baseline_score REAL,
    outcome TEXT, outcome_ts REAL, outcome_note TEXT,
    auto_score REAL, auto_outcome TEXT, auto_ts REAL
);

CREATE TABLE IF NOT EXISTS models (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
    message TEXT NOT NULL, ref TEXT, acked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY, value TEXT NOT NULL
);

-- how the plant looks (1-5), with the predictors for the days before it (kept when old readings are deleted)
CREATE TABLE IF NOT EXISTS responses (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, score REAL NOT NULL, note TEXT, features_json TEXT
);

-- pump flow calibration: this many seconds of pumping moved this many mL
CREATE TABLE IF NOT EXISTS flow_cal (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, secs REAL NOT NULL, ml REAL NOT NULL, speed INTEGER, dir INTEGER NOT NULL DEFAULT 1
);

-- soil sensor baselines: water, dry_soil, air, wet_soil (with the temperature and humidity at the time)
CREATE TABLE IF NOT EXISTS baselines (
    id INTEGER PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, value REAL NOT NULL, sd REAL, n INTEGER,
    temp REAL, hum REAL, note TEXT
);

-- volume of hand waterings, when you typed it (keyed like waterings)
CREATE TABLE IF NOT EXISTS hand_ml (
    ts REAL PRIMARY KEY, ml REAL NOT NULL
);
"""


class DB:
    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(self.path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        with self.lock:
            self.con.executescript(SCHEMA)
            self._migrate()
            self.con.commit()

    def _migrate(self):
        """Changes for databases made by older versions of the app."""
        cols = {r[1] for r in self.con.execute("PRAGMA table_info(alerts)")}
        if "count" not in cols:                  # one alert per problem: repeats are counted, not added
            self.con.execute("ALTER TABLE alerts ADD COLUMN count INTEGER NOT NULL DEFAULT 1")
            self.con.execute("ALTER TABLE alerts ADD COLUMN last_ts REAL")
            # merge the open alerts older versions raised again and again: keep the first, with the newest text
            for (kind,) in self.con.execute("SELECT kind FROM alerts WHERE acked=0 GROUP BY kind HAVING COUNT(*)>1").fetchall():
                rows = self.con.execute("SELECT id, ts, title, message FROM alerts WHERE kind=? AND acked=0 ORDER BY ts",
                                        (kind,)).fetchall()
                first, last = rows[0], rows[-1]
                self.con.execute("UPDATE alerts SET count=?, last_ts=?, title=?, message=? WHERE id=?",
                                 (len(rows), last[1], last[2], last[3], first[0]))
                self.con.executemany("UPDATE alerts SET acked=2 WHERE id=?", [(r[0],) for r in rows[1:]])
            # wording from before the water container had a stopper
            self.con.execute("UPDATE alerts SET message=replace(message, 'Check the water bag has water,', "
                             "'Check the water container has water and its black stopper is in,') WHERE acked=0")

    # -- generic helpers
    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, args).fetchall()]

    def x(self, sql, args=()):
        with self.lock:
            cur = self.con.execute(sql, args)
            self.con.commit()
            return cur.lastrowid

    def many(self, sql, rows):
        with self.lock:
            self.con.executemany(sql, rows)
            self.con.commit()

    DATA_TABLES = ("readings", "waterings", "adjustments", "models", "alerts", "responses", "flow_cal", "baselines", "hand_ml")

    def clear_data(self, keep_keys):
        """Delete every record, and every setting except keep_keys (Setup -> Clear this computer's data)."""
        with self.lock:
            for t in self.DATA_TABLES:
                self.con.execute(f"DELETE FROM {t}")
            self.con.execute(f"DELETE FROM settings WHERE key NOT IN ({','.join('?' * len(keep_keys))})", tuple(keep_keys))
            self.con.commit()
            self.con.execute("VACUUM")          # give the space back

    # -- settings
    def get_setting(self, key, default=None):
        rows = self.q("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    def set_setting(self, key, value):
        self.x("INSERT INTO settings(key, value) VALUES(?, ?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

    # -- readings
    def add_reading(self, ts, soil, temp, hum, state, pumping):
        self.x("INSERT INTO readings VALUES(?,?,?,?,?,?)", (ts, soil, temp, hum, state, int(bool(pumping))))

    def fill_readings(self, rows, near):
        """Add readings the plant waterer kept (ts, soil, temp, hum, state, pumping), except where this app already
        has one within `near` seconds: they fill the hours it wasn't recording and nothing else. Returns how many."""
        if not rows:
            return 0
        lo, hi = min(r[0] for r in rows) - near, max(r[0] for r in rows) + near
        have = [r["ts"] for r in self.q("SELECT ts FROM readings WHERE ts>=? AND ts<=? ORDER BY ts", (lo, hi))]
        new = []
        for r in rows:
            i = bisect.bisect_left(have, r[0] - near)
            if not (i < len(have) and have[i] <= r[0] + near):
                new.append(r)
        if new:
            self.many("INSERT INTO readings VALUES(?,?,?,?,?,?)",
                      [(ts, soil, temp, hum, state, int(bool(p))) for ts, soil, temp, hum, state, p in new])
        return len(new)

    def readings(self, since=0.0, until=None):
        if until is None:
            return self.q("SELECT * FROM readings WHERE ts>=? ORDER BY ts", (since,))
        return self.q("SELECT * FROM readings WHERE ts>=? AND ts<? ORDER BY ts", (since, until))

    # -- pump runs
    def add_watering(self, boot, seq, ts_start, ts_end, dur_s, direction, src, soil_before):
        self.x("INSERT OR IGNORE INTO waterings(boot, seq, ts_start, ts_end, dur_s, dir, src, soil_before) "
               "VALUES(?,?,?,?,?,?,?,?)", (boot, seq, ts_start, ts_end, dur_s, direction, src, soil_before))

    def max_seq(self, boot):
        rows = self.q("SELECT MAX(seq) AS m FROM waterings WHERE boot=?", (boot,))
        return rows[0]["m"] or 0

    def waterings(self, since=0.0):
        return self.q("SELECT * FROM waterings WHERE ts_end>=? ORDER BY ts_end", (since,))

    # -- adjustments
    def add_adjustment(self, ts, kind, pct, source, before, after, note, baseline_score):
        return self.x(
            "INSERT INTO adjustments(ts, kind, pct, source, before_json, after_json, note, baseline_score) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (ts, kind, pct, source, json.dumps(before), json.dumps(after), note, baseline_score))

    def adjustments(self):
        rows = self.q("SELECT * FROM adjustments ORDER BY ts DESC")
        for r in rows:
            r["before"] = json.loads(r.pop("before_json") or "{}")
            r["after"] = json.loads(r.pop("after_json") or "{}")
        return rows

    # -- models
    def add_model(self, ts, snapshot):
        self.x("INSERT INTO models(ts, json) VALUES(?, ?)", (ts, json.dumps(snapshot)))

    def latest_model(self):
        rows = self.q("SELECT json FROM models ORDER BY ts DESC LIMIT 1")
        return json.loads(rows[0]["json"]) if rows else None

    def model_history(self, limit=60):
        rows = self.q("SELECT ts, json FROM models ORDER BY ts DESC LIMIT ?", (limit,))
        out = []
        for r in reversed(rows):
            m = json.loads(r["json"])
            d = m.get("drying") or {}
            out.append({"ts": r["ts"], "r2": d.get("r2"), "n": d.get("n"),
                        "coef": d.get("coef_per_unit"), "per_s": (m.get("response") or {}).get("per_s")})
        return out

    # -- plant responses
    def add_response(self, ts, score, note, features):
        return self.x("INSERT INTO responses(ts, score, note, features_json) VALUES(?,?,?,?)",
                      (ts, score, note, json.dumps(features)))

    def responses(self):
        rows = self.q("SELECT * FROM responses ORDER BY ts")
        for r in rows:
            r["features"] = json.loads(r.pop("features_json") or "{}")
        return rows

    # -- pump flow calibration
    def add_flow(self, ts, secs, ml, speed, direction=1):
        return self.x("INSERT INTO flow_cal(ts, secs, ml, speed, dir) VALUES(?,?,?,?,?)", (ts, secs, ml, speed, direction))

    def flows(self):
        return self.q("SELECT * FROM flow_cal ORDER BY ts")

    # -- baselines
    def add_baseline(self, ts, kind, value, sd, n, temp, hum, note=""):
        return self.x("INSERT INTO baselines(ts, kind, value, sd, n, temp, hum, note) VALUES(?,?,?,?,?,?,?,?)",
                      (ts, kind, value, sd, n, temp, hum, note))

    def baselines(self, kind=None):
        if kind:
            return self.q("SELECT * FROM baselines WHERE kind=? ORDER BY ts", (kind,))
        return self.q("SELECT * FROM baselines ORDER BY ts")

    # -- alerts
    def add_alert(self, ts, kind, title, message, ref=None):
        """Raise an alert. One open alert per kind: if this problem is already showing, it's counted there
        (newest details, the time it was last seen) instead of adding another. Returns the new alert's id,
        or None if it was a repeat (so no second desktop pop-up)."""
        with self.lock:
            if ref is not None and self.q("SELECT id FROM alerts WHERE kind=? AND ref=?", (kind, ref)):
                return None                              # already raised for this pump run
            open_ = self.q("SELECT id FROM alerts WHERE kind=? AND acked=0 ORDER BY ts LIMIT 1", (kind,))
            if open_:
                self.con.execute("UPDATE alerts SET count=count+1, last_ts=?, title=?, message=? WHERE id=?",
                                 (ts, title, message, open_[0]["id"]))
                # kept (hidden) so this pump run isn't raised twice
                self.con.execute("INSERT INTO alerts(ts, kind, title, message, ref, acked) VALUES(?,?,?,?,?,2)",
                                 (ts, kind, title, message, ref))
                self.con.commit()
                return None
            return self.x("INSERT INTO alerts(ts, kind, title, message, ref) VALUES(?,?,?,?,?)",
                          (ts, kind, title, message, ref))

    def alerts(self, include_acked=False, limit=50):
        where = "" if include_acked else "WHERE acked=0"
        return self.q(f"SELECT * FROM alerts {where} ORDER BY ts DESC LIMIT ?", (limit,))

    def ack_kind(self, kind):
        self.x("UPDATE alerts SET acked=1 WHERE kind=? AND acked=0", (kind,))

    def ack_alert(self, alert_id=None):
        if alert_id is None:
            self.x("UPDATE alerts SET acked=1")
        else:
            self.x("UPDATE alerts SET acked=1 WHERE id=?", (alert_id,))

    # -- retention
    def prune(self, before_ts):
        with self.lock:
            for table, col in (("readings", "ts"), ("waterings", "ts_end"), ("models", "ts"),
                               ("adjustments", "ts"), ("alerts", "COALESCE(last_ts, ts)")):
                self.con.execute(f"DELETE FROM {table} WHERE {col}<?", (before_ts,))
            self.con.commit()
