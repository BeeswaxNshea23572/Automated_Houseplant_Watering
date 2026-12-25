"""Plant health model: a plugin for the Plant Waterer app.

What it does: learns, from your 1-5 scores of how the plant looks, which watering and conditions go with a
healthy plant, and suggests a watering to try.

How: a ridge regression on standardised predictors. Ridge shrinks every effect toward zero, which keeps a
handful of records from producing wild numbers; the amount of shrinkage is picked by leave-one-out
cross-validation (each record predicted by a fit that never saw it). Bootstrap refits give an 80 % range for
every effect. With few records the ranges are wide, and the page says so: these are associations in your own
data, not proof.

------------------------------------------------------------------------------------------- the plugin contract
A model plugin is ONE Python file. The app reads it, checks it, tests it on made-up data in a separate process,
then uses it. It must have:

  PLUGIN       a dict literal: api (1), id, name, version ("1.2.3"), author, summary
  PREDICTORS   [(key, label, unit, can you set it directly?, a natural step for "per ..." effects), ...]
               keys from the features below
  MIN_RESPONSES  how many scores before fit() can say anything
  fit(rows)    -> {"n", "need", "rows", "ok", "message" (when not ok)}, and when ok also
                  "effects" [{"key", "label", "unit", "actionable", "per_sd", "lo", "hi", ...}],
                  "strength" (text), "loo_r2", "r2_in", "fitted",
                  and a linear summary the page draws its what-if charts from:
                  "cols", "mu", "sd", "fill", "b0", "w", "boot" (predicted score = b0 + sum(w * (x - mu) / sd);
                  "season_sin" / "season_cos" in cols are worked out from the day of the year)
  recommend(model, now_f, plan, flow, soil_l, n) -> [{"kind": "model" or "rule", "title", "text", ...}]

Features the app works out for the days before each score (any may be None):
  freq_week, ml_watering, ml_week, ml_l_week, pump_s_watering, n_waterings, n_readings, span_days, soil_l,
  temp, hum, moist, wet_moist, doy

Only these modules may be imported: math, time, statistics, random, collections, itertools, functools,
bisect, numpy. No files, network or other programs: the app refuses a plugin that reaches for them.
"""

import math

import numpy as np

PLUGIN = {
    "api": 1,
    "id": "plant-health-ridge",
    "name": "Plant health: ridge regression",
    "version": "1.0.0",
    "author": "Automated Houseplant Watering",
    "summary": "Learns which watering, temperature and humidity go with a healthy plant from your 1-5 scores, "
               "and suggests a watering to try.",
}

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
MIN_RESPONSES = 5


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


def fit(rows, boots=300, seed=7):
    """Fit health score ~ predictors. rows: one per score, oldest first, prepared by the app:
    {"ts", "score" (1-5), "id", "note", and the feature keys listed in the module docstring}."""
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

def recommend(model, now_f, plan, flow, soil_l, n):
    """What to try next, from the fit (kind "model") and rules of thumb (kind "rule").
    model: what fit() returned. now_f: the features for the last two weeks. plan: the watering plan
    ({"mode", "every_days", "water_ml"}). flow: the pump rate ({"ml_per_s"}) or None. soil_l: litres of soil
    or 0. n: how many scores there are. Returns [{"kind", "title", "text", optional "action":
    {"every_days", "water_ml"}}]."""
    recs = []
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
