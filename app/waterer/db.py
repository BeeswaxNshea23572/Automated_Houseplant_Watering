"""SQLite storage: readings, pump runs, user adjustments, model snapshots and settings."""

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
"""


class DB:
    def __init__(self, path):
        self.path = str(path)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(self.path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        with self.lock:
            self.con.executescript(SCHEMA)
            self.con.commit()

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

    # -- alerts
    def add_alert(self, ts, kind, title, message, ref=None):
        if ref is not None and self.q("SELECT id FROM alerts WHERE kind=? AND ref=?", (kind, ref)):
            return None                                  # already raised for this pump run
        return self.x("INSERT INTO alerts(ts, kind, title, message, ref) VALUES(?,?,?,?,?)",
                      (ts, kind, title, message, ref))

    def alerts(self, include_acked=False, limit=50):
        where = "" if include_acked else "WHERE acked=0"
        return self.q(f"SELECT * FROM alerts {where} ORDER BY ts DESC LIMIT ?", (limit,))

    def ack_alert(self, alert_id=None):
        if alert_id is None:
            self.x("UPDATE alerts SET acked=1")
        else:
            self.x("UPDATE alerts SET acked=1 WHERE id=?", (alert_id,))

    # -- retention
    def prune(self, before_ts):
        with self.lock:
            for table, col in (("readings", "ts"), ("waterings", "ts_end"), ("models", "ts"),
                               ("adjustments", "ts"), ("alerts", "ts")):
                self.con.execute(f"DELETE FROM {table} WHERE {col}<?", (before_ts,))
            self.con.commit()
