"""The Dashboard's CSV download: one table, one row per record, oldest first.

Every reading (saved once a minute) is a row; so is each pump run, each hand watering and each plant score.
The "Record" column says which, and the columns that don't apply to a record are left empty, so a spreadsheet
can filter or sort it. Dates and times are this computer's local time; the Timestamp column adds the UTC offset.
"""
import csv
import io
from datetime import datetime

from . import health as H

COLUMNS = [
    "Date", "Time", "Timestamp (ISO 8601)", "Record",
    "Soil sensor (raw)", "Soil moisture (%)", "Temperature (°C)", "Humidity (%)", "Board state", "Pump running",
    "Water (mL)", "Pump time (s)", "Pump direction", "Watering source", "Into the pot", "Soil before watering (raw)",
    "Plant score (1-5)", "Note",
]
STATES = {"wet": "moist", "dry_wait": "dry, waiting", "watering": "watering", "soak": "soaking in",
          "lockout": "paused (soil stayed dry)"}
SOURCES = {"A": "automatic (soil sensor)", "S": "schedule", "H": "hold button", "M": "timed run or amount",
           "U": "by hand"}
WHAT = ("readings", "waterings", "scores")


def _num(v, nd=1):
    if v is None:
        return ""
    return int(round(float(v))) if nd == 0 else round(float(v), nd)


def rows(service, start, end, what=WHAT):
    """The export's rows, as lists in COLUMNS order, for start <= time < end (seconds since 1970)."""
    s = service.settings
    air, water = s["air"], s["water"]
    flow = service.flow()
    out = []

    def row(ts, record, **kv):
        d = datetime.fromtimestamp(ts).astimezone()
        r = {c: "" for c in COLUMNS}
        r.update({"Date": d.strftime("%Y-%m-%d"), "Time": d.strftime("%H:%M:%S"),
                  "Timestamp (ISO 8601)": d.isoformat(timespec="seconds"), "Record": record})
        r.update(kv)
        out.append((ts, [r[c] for c in COLUMNS]))

    if "readings" in what:
        for r in service.db.readings(start, end):
            row(r["ts"], "reading", **{
                "Soil sensor (raw)": _num(r["soil"], 0), "Soil moisture (%)": _num(H.moisture_pct(r["soil"], air, water)),
                "Temperature (°C)": _num(r["temp"]), "Humidity (%)": _num(r["hum"]),
                "Board state": STATES.get(r["state"], r["state"] or ""), "Pump running": "yes" if r["pumping"] else "no"})
    if "waterings" in what:
        spans = service.db.get_setting("not_pot", []) or []
        hand = {round(r["ts"], 3): r["ml"] for r in service.db.q("SELECT ts, ml FROM hand_ml WHERE ts>=? AND ts<?", (start - 1, end + 1))}
        for w in service.db.waterings(start):
            if w["ts_start"] >= end:
                continue
            by_hand = w["src"] == "U"
            ml = hand.get(round(w["ts_start"], 3)) if by_hand else (w["dur_s"] * flow["ml_per_s"] if flow else None)
            in_pot = not any(a <= w["ts_start"] <= b for a, b in spans)
            row(w["ts_start"], "hand watering" if by_hand else "pump run", **{
                "Water (mL)": _num(ml, 0), "Pump time (s)": "" if by_hand else _num(w["dur_s"]),
                "Pump direction": "" if by_hand else ("forward" if w["dir"] > 0 else "backward"),
                "Watering source": SOURCES.get(w["src"], w["src"]),
                "Into the pot": "yes" if in_pot else "no (measuring jug)",
                "Soil before watering (raw)": _num(w["soil_before"], 0)})
    if "scores" in what:
        for r in service.db.responses():
            if start <= r["ts"] < end:
                sc = _num(r["score"])
                row(r["ts"], "plant score", **{"Plant score (1-5)": int(sc) if sc == int(sc) else sc, "Note": r["note"] or ""})
    out.sort(key=lambda t: t[0])
    return [r for _, r in out]


def csv_text(service, start, end, what=WHAT):
    buf = io.StringIO()
    buf.write("\ufeff")                      # a byte-order mark, so Excel reads °C and other symbols right
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(COLUMNS)
    data = rows(service, start, end, what)
    w.writerows(data)
    return buf.getvalue(), len(data)


def filename(service, start, end):
    name = "".join(ch if ch.isalnum() else "-" for ch in (service.settings["plant"].get("name") or "")).strip("-").lower()
    first = service.db.q("SELECT MIN(ts) AS t FROM readings")[0]["t"]
    start = max(start, first or start)                # "everything" starts at the first reading, not 1970
    f = lambda t: datetime.fromtimestamp(t).strftime("%Y-%m-%d_%H%M")
    return f"plant-waterer{('_' + name) if name else ''}_{f(start)}_to_{f(end)}.csv"
