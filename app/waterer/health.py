"""Plant health: the app's side of the Model tab.

The model itself (what predicts how well the plant does, and what to try next) is a plugin:
app/plugins/model/plant_health.py, or a newer one installed from the Model tab (see waterer/plugins.py).
Here: the features the model learns from, the to-dos the app adds, planter volume, starting-point watering,
and the pump's flow calibration.
"""

import math
import time

import numpy as np

SCORES = {1: "Poor", 2: "Struggling", 3: "OK", 4: "Good", 5: "Thriving"}
WATER_SRC = ("A", "S", "M", "U")          # automatic, scheduled, timed run, by hand (not hold-button presses)


# ---------------------------------------------------------------------------- planter and starting point

def cylinder_litres(diameter_cm, height_cm):
    """Inside volume of a round planter: pi * r^2 * h."""
    d, h = float(diameter_cm or 0), float(height_cm or 0)
    if d <= 0 or h <= 0:
        return 0.0
    return math.pi * (d / 2) ** 2 * h / 1000.0


# Starting points by kind of plant: share of the soil volume per watering, and how often. Rules of thumb for a pot
# with a drainage hole; adjust from how the plant does (the scores).
PLANT_TYPES = [
    {"key": "succulent", "name": "Succulents and cacti", "share": 0.15, "every_days": 14, "tip": "let the soil dry out completely between waterings"},
    {"key": "tough", "name": "Snake plant, ZZ plant", "share": 0.15, "every_days": 10, "tip": "let the top half of the soil dry out"},
    {"key": "foliage", "name": "Most leafy houseplants (pothos, philodendron, monstera, spider plant)", "share": 0.20, "every_days": 7, "tip": "let the top few cm dry out"},
    {"key": "moist", "name": "Moisture lovers (ferns, peace lily, calathea)", "share": 0.10, "every_days": 3, "tip": "keep it evenly moist, never soggy"},
    {"key": "herb", "name": "Herbs (basil, mint, parsley)", "share": 0.12, "every_days": 3, "tip": "moist but not wet; more often in summer"},
]


def plant_type_plans(soil_l):
    if not soil_l or soil_l <= 0:
        return []
    return [dict(t, water_ml=max(10, int(round(t["share"] * soil_l * 1000 / 10.0)) * 10)) for t in PLANT_TYPES]


def default_plan(soil_l):
    """A starting point, not a rule: about a fifth of the soil volume, once a week."""
    if not soil_l or soil_l <= 0:
        return {"water_ml": 200, "every_days": 7.0, "why": "no planter size yet: 200 mL once a week"}
    ml = max(20, int(round(0.2 * soil_l * 1000 / 10.0)) * 10)
    return {"water_ml": ml, "every_days": 7.0,
            "why": f"about 20 % of the soil volume ({soil_l:.1f} L), once a week"}


# ---------------------------------------------------------------------------- pump flow

def flow_fit(points):
    """mL per second from calibration runs (forward only), as a line through zero.
    Prime the tube first, so the time is all flow."""
    pts = [p for p in points if p["secs"] > 0 and p["ml"] > 0 and (p.get("dir") or 1) > 0]
    if not pts:
        return None
    secs = np.array([p["secs"] for p in pts], float)
    ml = np.array([p["ml"] for p in pts], float)
    rate = float((ml * secs).sum() / (secs ** 2).sum())
    each = ml / secs
    spread = float(np.max(np.abs(each / rate - 1)) * 100) if len(pts) > 1 else None
    return {"ml_per_s": rate, "ml_per_min": rate * 60, "n": len(pts), "speed": pts[-1].get("speed"),
            "spread_pct": spread}


# This kit's pump (12 V, silicone tube, full speed), measured: 200 mL in 140 s. Used until you save your own.
KIT_FLOW = {"ml": 200.0, "secs": 140.0, "speed": 255}


def kit_flow():
    rate = KIT_FLOW["ml"] / KIT_FLOW["secs"]
    return {"ml_per_s": rate, "ml_per_min": rate * 60, "n": 0, "speed": KIT_FLOW["speed"], "spread_pct": None,
            "kit": True, "kit_ml": KIT_FLOW["ml"], "kit_secs": KIT_FLOW["secs"]}


def ml_to_seconds(ml, flow):
    return float(ml) / flow["ml_per_s"] if flow and flow["ml_per_s"] > 0 else None


# ---------------------------------------------------------------------------- predictors

def moisture_pct(soil, air, water):
    if soil is None or air == water:
        return None
    return max(0.0, min(100.0, (air - soil) / (air - water) * 100.0))


def features(readings, waterings, hand_ml, flow, soil_l, air, water, t_end, days=14.0):
    """The predictors for the `days` before t_end. readings/waterings may cover more; they are cut here."""
    t0 = t_end - days * 86400
    rd = [r for r in readings if t0 <= r["ts"] <= t_end and r["soil"] is not None]
    ws = [w for w in waterings if t0 <= w["ts_start"] <= t_end and w["dir"] > 0 and w["src"] in WATER_SRC
          and (w["dur_s"] >= 1 or w["src"] == "U")]
    first = min([r["ts"] for r in rd] + [w["ts_start"] for w in ws] + [t_end])
    span = max(1.0, (t_end - max(t0, first)) / 86400)
    rate = flow["ml_per_s"] if flow else None
    mls, pump_s = [], []
    for w in ws:
        if w["src"] == "U":
            v = hand_ml.get(round(w["ts_start"], 3))
            if v:
                mls.append(v)
        else:
            pump_s.append(w["dur_s"])
            if rate:
                mls.append(w["dur_s"] * rate)
    f = {"span_days": round(span, 2), "n_waterings": len(ws), "n_readings": len(rd),
         "freq_week": len(ws) / span * 7,
         "pump_s_watering": float(np.mean(pump_s)) if pump_s else None,
         "ml_watering": float(np.mean(mls)) if mls else None,
         "soil_l": soil_l or None,
         "doy": time.localtime(t_end).tm_yday}
    f["ml_week"] = f["ml_watering"] * f["freq_week"] if f["ml_watering"] is not None else None
    f["ml_l_week"] = f["ml_week"] / soil_l if (f["ml_week"] is not None and soil_l) else None
    temps = [r["temp"] for r in rd if r["temp"] is not None]
    hums = [r["hum"] for r in rd if r["hum"] is not None]
    f["temp"] = float(np.mean(temps)) if temps else None
    f["hum"] = float(np.mean(hums)) if hums else None
    moist = [moisture_pct(r["soil"], air, water) for r in rd]
    moist = [m for m in moist if m is not None]
    f["moist"] = float(np.mean(moist)) if moist else None
    # how wet each watering got the soil: the wettest reading 2-30 minutes after it
    peaks = []
    for w in ws:
        after = [moisture_pct(r["soil"], air, water) for r in rd if w["ts_end"] + 120 <= r["ts"] <= w["ts_end"] + 1800]
        after = [m for m in after if m is not None]
        if after:
            peaks.append(max(after))
    f["wet_moist"] = float(np.mean(peaks)) if peaks else None
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in f.items()}


def refresh_volume(f, flow, soil_l_now=None):
    """Records made before the pump was calibrated have pump seconds but no mL: fill them in now."""
    f = dict(f)
    if f.get("ml_watering") is None and f.get("pump_s_watering") and flow:
        f["ml_watering"] = f["pump_s_watering"] * flow["ml_per_s"]
        f["ml_week"] = f["ml_watering"] * f["freq_week"]
    soil = f.get("soil_l") or soil_l_now
    if f.get("ml_week") is not None and soil:
        f["ml_l_week"] = f["ml_week"] / soil
    return f


# ---------------------------------------------------------------------------- the model (a plugin)

def _plugin():
    from . import plugins
    return plugins.active()


def predictors():
    return _plugin().PREDICTORS


def fit(responses, flow=None, soil_l_now=None):
    """Prepare one row per score (features brought up to date), then let the model plugin fit them."""
    rows = []
    for r in responses:
        f = refresh_volume(r.get("features") or {}, flow, soil_l_now)
        if f.get("doy") is None:
            f["doy"] = time.localtime(r["ts"]).tm_yday
        rows.append({**f, "ts": r["ts"], "score": float(r["score"]), "id": r.get("id"), "note": r.get("note") or ""})
    return _plugin().fit(rows)


def recommend(model, now_f, plan, flow, soil_l, responses, reminder_days, now):
    """The app's to-dos (planter size, pump, score reminders), then what the model plugin suggests."""
    recs = []
    n = len(responses)
    last = responses[-1]["ts"] if responses else None
    need = int(getattr(_plugin(), "MIN_RESPONSES", 5))
    if not soil_l:
        recs.append({"kind": "todo", "title": "Enter the planter size",
                     "text": "2 Calibrate tab, Planter: type its inside diameter and soil depth, then Save planter.",
                     "why": "The soil volume sets a starting amount of water and is one of the predictors.", "tab": "calibrate"})
    if not flow:
        recs.append({"kind": "todo", "title": "Calibrate the pump",
                     "text": "2 Calibrate tab, Pump rate: time how long it takes to fill a measuring jug to a mark.",
                     "why": "Then watering is set in mL, and the model can compare amounts.", "tab": "calibrate"})
    if last is None or now - last > reminder_days * 86400:
        recs.append({"kind": "todo", "title": "Score how the plant looks",
                     "text": "Dashboard: pick 1–5 and click Save. Then every 2 days to 2 weeks, or when a change is clear.",
                     "why": "The model learns only from these scores.", "tab": "score"})
    if n < need:
        recs.append({"kind": "todo", "title": f"{need - n} more score{'s' if need - n != 1 else ''} until the model starts",
                     "text": "Keep scoring every 2 days to 2 weeks; meanwhile use a starting-point Watering plan on the 3 Pump tab.",
                     "why": f"It needs at least {need} scores to start comparing.", "tab": "pump"})
    try:
        recs += _plugin().recommend(model, now_f, plan, flow, soil_l, n) or []
    except Exception as e:                       # a plugin's mistake must not break the Model tab
        recs.append({"kind": "rule", "title": "The model plugin couldn't make suggestions",
                     "text": f"{e.__class__.__name__}: {e}. Model tab → Model plugin: go back to the previous model."})
    return recs
