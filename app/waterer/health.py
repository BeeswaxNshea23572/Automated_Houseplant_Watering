"""Plant health: what predicts how well the plant does, and what to try next.

You record how the plant looks (1 = poor ... 5 = thriving). For each record the app works out
the watering and conditions in the days before it (the predictors): how often it was watered,
how much each time, water per litre of soil, temperature, humidity, soil moisture, how wet a
watering got the soil, and the time of year.

The fit is a ridge regression on standardised predictors. Ridge shrinks every effect toward
zero, which keeps a handful of records from producing wild numbers; the amount of shrinkage is
picked by leave-one-out cross-validation (each record predicted by a fit that never saw it).
Bootstrap refits give an 80 % range for every effect. With few records the ranges are wide, and
the page says so: these are associations in your own data, not proof.

Also here: planter volume, starting-point watering, and the pump's flow calibration.
"""

import math
import time

import numpy as np

# key, label, unit, can you set it directly?, a natural step for "per ..." effects
PREDICTORS = [
    ("freq_week", "Waterings per week", "per week", True, 1.0),
    ("ml_watering", "Water per watering", "mL", True, 100.0),
    ("ml_l_week", "Water per litre of soil per week", "mL/L/week", False, 50.0),
    ("soil_l", "Soil volume", "L", False, 1.0),
    ("temp", "Temperature", "°C", False, 2.0),
    ("hum", "Humidity", "%", False, 10.0),
    ("moist", "Average soil moisture", "%", False, 10.0),
    ("wet_moist", "Moisture after watering", "%", False, 10.0),
    ("doy", "Time of year", "day", False, 30.0),
]
LABELS = {k: lab for k, lab, *_ in PREDICTORS}
UNITS = {k: u for k, _, u, *_ in PREDICTORS}
STEPS = {k: st for k, _, _, _, st in PREDICTORS}
ACTIONABLE = {k for k, _, _, act, _ in PREDICTORS if act}
SCORES = {1: "Poor", 2: "Struggling", 3: "OK", 4: "Good", 5: "Thriving"}
WATER_SRC = ("A", "S", "M", "U")          # automatic, scheduled, timed run, by hand (not hold-button presses)
MIN_RESPONSES = 5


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


# ---------------------------------------------------------------------------- the fit

def _columns(rows):
    """Which predictors can be used: present in most records and not constant. Time of year only
    once the records span three months (before that it can't be told apart from everything else)."""
    cols = []
    for k, *_ in PREDICTORS:
        if k == "doy":
            continue
        vals = [r[k] for r in rows if r.get(k) is not None]
        if len(vals) < max(3, 0.7 * len(rows)):
            continue
        if np.std(vals) < 1e-6 * (abs(np.mean(vals)) + 1):
            continue
        cols.append(k)
    span = (max(r["ts"] for r in rows) - min(r["ts"] for r in rows)) / 86400 if rows else 0
    if span >= 90:
        cols += ["season_sin", "season_cos"]
    return cols


def _matrix(rows, cols, fill=None):
    X = np.full((len(rows), len(cols)), np.nan)
    for i, r in enumerate(rows):
        for j, c in enumerate(cols):
            if c in ("season_sin", "season_cos"):
                a = 2 * math.pi * r["doy"] / 365.25
                X[i, j] = math.sin(a) if c == "season_sin" else math.cos(a)
            elif r.get(c) is not None:
                X[i, j] = r[c]
    if fill is None:
        fill = np.nanmean(X, axis=0)
    idx = np.where(np.isnan(X))
    X[idx] = np.take(fill, idx[1])
    return X, fill


def _ridge(Z, y, alpha):
    k = Z.shape[1]
    ym = y.mean()
    A = Z.T @ Z + alpha * np.eye(k)
    w = np.linalg.solve(A, Z.T @ (y - ym))
    return ym, w


def _loo_press(Z, y, alpha):
    """Leave-one-out squared error for ridge, without refitting n times."""
    n, k = Z.shape
    Zc = np.column_stack([np.ones(n), Z])
    P = np.diag([0.0] + [alpha] * k)
    H = Zc @ np.linalg.solve(Zc.T @ Zc + P, Zc.T)
    resid = y - H @ y
    h = np.clip(np.diag(H), 0, 0.999)
    return float(((resid / (1 - h)) ** 2).sum())


def fit(responses, flow=None, soil_l_now=None, boots=300, seed=7):
    """Fit health score ~ predictors. responses: [{ts, score, features}]."""
    rows = []
    for r in responses:
        f = refresh_volume(r.get("features") or {}, flow, soil_l_now)
        if f.get("doy") is None:
            f["doy"] = time.localtime(r["ts"]).tm_yday
        rows.append({**f, "ts": r["ts"], "score": float(r["score"]), "id": r.get("id"), "note": r.get("note") or ""})
    n = len(rows)
    out = {"n": n, "need": MIN_RESPONSES, "rows": rows}
    if n < MIN_RESPONSES:
        out.update(ok=False, message=f"{MIN_RESPONSES - n} more score{'s' if MIN_RESPONSES - n != 1 else ''} "
                                     f"before the model can say anything ({n} so far).")
        return out
    cols = _columns(rows)
    if not cols:
        out.update(ok=False, message="The predictors haven't changed between your records yet, so there's nothing to "
                                     "compare. Try a different watering for a couple of weeks.")
        return out
    X, fill = _matrix(rows, cols)
    y = np.array([r["score"] for r in rows])
    mu, sd = X.mean(axis=0), X.std(axis=0)
    sd = np.where(sd < 1e-9, 1.0, sd)
    Z = (X - mu) / sd
    sst = float(((y - y.mean()) ** 2).sum()) or 1e-9
    grid = [0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
    press = {a: _loo_press(Z, y, a) for a in grid}
    alpha = min(press, key=press.get)
    b0, w = _ridge(Z, y, alpha)
    pred = b0 + Z @ w
    r2_in = 1 - float(((y - pred) ** 2).sum()) / sst
    loo_r2 = 1 - press[alpha] / sst
    rng = np.random.default_rng(seed)
    bw = []
    for _ in range(boots):
        i = rng.integers(0, n, n)
        if np.std(y[i]) < 1e-9:
            continue
        Zi = (X[i] - mu) / sd
        bw.append(_ridge(Zi, y[i], alpha)[1])
    bw = np.array(bw) if bw else np.zeros((1, len(cols)))
    corr = {}
    for j, c in enumerate(cols):
        if np.std(X[:, j]) > 0 and np.std(y) > 0:
            corr[c] = float(np.corrcoef(X[:, j], y)[0, 1])
    effects = []
    for j, c in enumerate(cols):
        if c in ("season_sin", "season_cos"):
            continue
        lo, hi = np.percentile(bw[:, j], [10, 90])
        effects.append({"key": c, "label": LABELS[c], "unit": UNITS[c], "actionable": c in ACTIONABLE,
                        "per_sd": float(w[j]), "lo": float(lo), "hi": float(hi), "sd": float(sd[j]),
                        "step": STEPS[c], "per_step": float(w[j] / sd[j] * STEPS[c]), "corr": corr.get(c)})
    if "season_sin" in cols:
        js, jc = cols.index("season_sin"), cols.index("season_cos")
        amp = math.hypot(w[js] / sd[js], w[jc] / sd[jc])
        bamp = np.hypot(bw[:, js] / sd[js], bw[:, jc] / sd[jc])
        best = (math.degrees(math.atan2(w[js] / sd[js], w[jc] / sd[jc])) % 360) / 360 * 365.25
        effects.append({"key": "doy", "label": LABELS["doy"], "unit": "", "actionable": False,
                        "per_sd": float(amp), "lo": float(np.percentile(bamp, 10)), "hi": float(np.percentile(bamp, 90)),
                        "season": True, "best_doy": float(best), "corr": None})
    effects.sort(key=lambda e: -abs(e["per_sd"]))
    out.update(ok=True, cols=cols, mu=mu.tolist(), sd=sd.tolist(), fill=fill.tolist(), b0=float(b0),
               w=w.tolist(), alpha=alpha, r2_in=r2_in, loo_r2=loo_r2, effects=effects,
               boot=np.round(bw, 4).tolist(), fitted=pred.tolist(),
               strength=("none yet" if loo_r2 < 0.05 else "weak" if loo_r2 < 0.25 else
                         "moderate" if loo_r2 < 0.5 else "strong"))
    return out


def _clip3(p):
    """A (prediction, low, high) triple kept on the 1-5 score scale."""
    return tuple(min(5.0, max(1.0, v)) for v in p)


def predict(model, f, boot=False):
    """Predicted score for predictor values f (missing ones take the average of your records)."""
    cols, mu, sd, fill = model["cols"], np.array(model["mu"]), np.array(model["sd"]), np.array(model["fill"])
    X, _ = _matrix([f], cols, fill)
    z = (X[0] - mu) / sd
    p = model["b0"] + float(z @ np.array(model["w"]))
    if not boot:
        return p
    bp = model["b0"] + np.array(model["boot"]) @ z
    return p, float(np.percentile(bp, 10)), float(np.percentile(bp, 90))


# ---------------------------------------------------------------------------- recommendations

def recommend(model, now_f, plan, flow, soil_l, responses, reminder_days, now):
    """What to do next: things to set up, what the model suggests, and rules of thumb."""
    recs = []
    n = len(responses)
    last = responses[-1]["ts"] if responses else None
    if not soil_l:
        recs.append({"kind": "todo", "title": "Enter the planter size",
                     "text": "Home tab: type its inside diameter and soil depth, then Save planter.",
                     "why": "The soil volume sets a starting amount of water and is one of the predictors.", "tab": "home"})
    if not flow:
        recs.append({"kind": "todo", "title": "Calibrate the pump",
                     "text": "Pump tab: time how long it takes to fill a measuring jug to a mark.",
                     "why": "Then watering is set in mL, and the model can compare amounts.", "tab": "pump"})
    if last is None or now - last > reminder_days * 86400:
        recs.append({"kind": "todo", "title": "Score how the plant looks",
                     "text": "Home tab: pick 1–5 and click Save. Then every 2 days to 2 weeks, or when a change is clear.",
                     "why": "The model learns only from these scores.", "tab": "score"})
    if n < MIN_RESPONSES:
        recs.append({"kind": "todo", "title": f"{MIN_RESPONSES - n} more score{'s' if MIN_RESPONSES - n != 1 else ''} "
                                              f"until the model starts",
                     "text": "Keep scoring every 2 days to 2 weeks; meanwhile use the starting-point watering on the Home tab.",
                     "why": f"It needs at least {MIN_RESPONSES} scores to start comparing.", "tab": "home"})

    # model-based: search the waterings you've actually tried (a little beyond), others held at today's values
    if model.get("ok") and model["loo_r2"] >= 0.05 and n >= 6:
        rows = model["rows"]
        have = [c for c in ("freq_week", "ml_watering") if c in model["cols"]]
        if have:
            rng = {}
            for c in have:
                vals = [r[c] for r in rows if r.get(c) is not None]
                lo, hi = min(vals), max(vals)
                pad = 0.1 * (hi - lo)
                rng[c] = np.linspace(max(0.01, lo - pad), hi + pad, 13)
            base = dict(now_f)
            on_schedule = plan.get("mode") in ("schedule", "both") and plan.get("every_days")
            cur_freq = 7.0 / plan["every_days"] if on_schedule else base.get("freq_week")
            cur_ml = (plan.get("water_ml") if flow else None) or base.get("ml_watering")
            base.update({"freq_week": cur_freq, "ml_watering": cur_ml})
            cur = _clip3(predict(model, base, boot=True))
            # only combinations close to ones you've recorded: a linear model is only trustworthy near its data
            span = {c: (max(r[c] for r in rows if r.get(c) is not None) - min(r[c] for r in rows if r.get(c) is not None)) or 1.0
                    for c in have}
            pts = [r for r in rows if all(r.get(c) is not None for c in have)]
            wk = [r["ml_l_week"] for r in rows if r.get("ml_l_week") is not None]
            def near(f):
                if pts and min(sum(((f[c] - r[c]) / span[c]) ** 2 for c in have) ** 0.5 for r in pts) > 0.25:
                    return False
                if wk and f.get("ml_l_week") is not None:
                    lo, hi = min(wk), max(wk)
                    if not lo - 0.1 * (hi - lo) <= f["ml_l_week"] <= hi + 0.1 * (hi - lo):
                        return False
                return True
            best, best_p = None, -1e9
            for fq in rng.get("freq_week", [cur_freq]):
                for ml in rng.get("ml_watering", [cur_ml]):
                    # round to what you'd actually set: half days, 10 mL
                    if "freq_week" in have and fq:
                        fq = 7.0 / max(0.5, round(7.0 / fq * 2) / 2)
                    if "ml_watering" in have and ml:
                        ml = max(10.0, round(ml / 10.0) * 10)
                    f = dict(base, freq_week=fq, ml_watering=ml)
                    if soil_l and fq and ml:
                        f["ml_l_week"] = fq * ml / soil_l
                    if not near(f):
                        continue
                    p = min(5.0, predict(model, f))
                    if p > best_p + 1e-9:
                        best, best_p = f, p
            if best is None:
                best = base
            bp = _clip3(predict(model, best, boot=True))
            if bp[0] - cur[0] >= 0.2:
                every = round(7.0 / best["freq_week"], 1) if best.get("freq_week") else plan.get("every_days")
                ml = int(round((best.get("ml_watering") or cur_ml or 0) / 10.0)) * 10
                parts = []
                if "freq_week" in have:
                    parts.append(f"every {every:g} days")
                if "ml_watering" in have and ml:
                    parts.append(f"{ml} mL each time")
                recs.append({"kind": "model", "title": "Try " + ", ".join(parts),
                             "text": f"Predicted health {bp[0]:.1f} (likely {bp[1]:.1f}–{bp[2]:.1f}) against "
                                     f"{cur[0]:.1f} for the current watering, from {n} records ({model['strength']} "
                                     f"fit). It's close to waterings you've already tried; keep recording to check it.",
                             "action": {"every_days": every if "freq_week" in have else None,
                                        "water_ml": ml if "ml_watering" in have else None}})
            else:
                recs.append({"kind": "model", "title": "Keep the current watering",
                             "text": f"Nothing you've tried is predicted to do clearly better (predicted health "
                                     f"{cur[0]:.1f}, likely {cur[1]:.1f}–{cur[2]:.1f}; {model['strength']} fit from "
                                     f"{n} records)."})
    elif model.get("ok") and n >= 6:
        recs.append({"kind": "model", "title": "No clear pattern yet",
                     "text": "Your records don't predict each other better than the average does. That's normal "
                             "early on, or if the watering hasn't changed much between records."})

    # learning needs variation
    if n >= MIN_RESPONSES and model.get("rows"):
        def spread(c):
            vals = [r[c] for r in model["rows"] if r.get(c) is not None]
            return (np.std(vals) / (abs(np.mean(vals)) + 1e-9)) if len(vals) > 2 else 0
        if spread("freq_week") < 0.08 and spread("ml_watering") < 0.08:
            recs.append({"kind": "rule", "title": "Vary the watering to learn what works",
                         "text": "Every record so far had about the same watering, so the model can't compare. "
                                 "Change one thing for two weeks at a time (for example 25 % more water per "
                                 "watering), and keep recording."})

    # rules of thumb from the last two weeks
    f = now_f or {}
    if f.get("wet_moist") is not None and f["wet_moist"] < 50 and f.get("n_waterings"):
        recs.append({"kind": "rule", "title": "Waterings barely wet the soil at the sensor",
                     "text": f"After watering, moisture only reached {f['wet_moist']:.0f} % on average. Try more water "
                             f"per watering, or move the sensor nearer where the water goes in."})
    if f.get("moist") is not None and f["moist"] > 85 and f.get("span_days", 0) >= 5:
        recs.append({"kind": "rule", "title": "The soil has stayed very wet",
                     "text": f"Average moisture {f['moist']:.0f} % over {f['span_days']:.0f} days. Most houseplants "
                             f"want the top of the soil to dry a little between waterings: water less often."})
    if f.get("moist") is not None and f["moist"] < 15 and f.get("span_days", 0) >= 5:
        recs.append({"kind": "rule", "title": "The soil has been very dry",
                     "text": f"Average moisture {f['moist']:.0f} %. Water more, or more often, unless this plant "
                             f"likes to dry out (cacti and succulents)."})
    if soil_l and plan.get("water_ml") and plan["water_ml"] > 0.4 * soil_l * 1000:
        recs.append({"kind": "rule", "title": "Big waterings for this pot",
                     "text": f"{plan['water_ml']} mL is over 40 % of the soil volume each time. Check excess water "
                             f"can drain, so the roots don't sit in water."})
    if f.get("hum") is not None and f["hum"] < 30:
        recs.append({"kind": "rule", "title": "Dry air",
                     "text": f"Humidity has averaged {f['hum']:.0f} %. Many houseplants prefer 40–60 %: grouping "
                             f"plants or a tray of wet pebbles helps."})
    if f.get("temp") is not None and (f["temp"] < 15 or f["temp"] > 30):
        recs.append({"kind": "rule", "title": "Temperature outside the usual range",
                     "text": f"It has averaged {f['temp']:.1f} °C. Most houseplants do best at about 18–27 °C."})
    return recs
