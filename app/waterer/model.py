"""The plant model.

Soil moisture changes for two reasons: it dries between waterings, and watering wets it.
So the model has three parts:

1. Drying model (ridge regression on hourly data, waterings excluded):
       drying rate [counts/hour] = b0 + bT*temp + bH*humidity
                                   + bS*sin(season) + bC*cos(season) + bM*soil
   Higher soil counts mean drier soil, so a positive rate means the pot is drying.
2. Watering response: how many counts one second of pumping lowers the reading.
3. Preference layer: your adjustments and whether they worked. Changes that worked
   pull the next recommendations the same way; changes that failed push the other way.

Together they predict when the soil will next be dry, and recommend pump time and
dry-hold time. With under ~6 months of data the season terms are held near zero,
because a few months can't separate "season" from "this month's weather".
"""

import math
import time

import numpy as np

FEATURES = ["temp", "hum", "season_sin", "season_cos", "soil"]
LABELS = {"temp": "temperature (°C)", "hum": "humidity (%)", "season_sin": "season (sin)",
          "season_cos": "season (cos)", "soil": "soil reading"}


def day_of_year(ts):
    return time.localtime(ts).tm_yday + time.localtime(ts).tm_hour / 24


def season_terms(doy):
    a = 2 * math.pi * np.asarray(doy, dtype=float) / 365.25
    return np.sin(a), np.cos(a)


# ---------------------------------------------------------------------------- data shaping

def hourly(readings):
    """Hourly means: list of dicts with ts (bin middle), soil, temp, hum, n."""
    bins = {}
    for r in readings:
        if r["soil"] is None:
            continue
        b = int(r["ts"] // 3600)
        d = bins.setdefault(b, {"soil": [], "temp": [], "hum": []})
        d["soil"].append(r["soil"])
        if r["temp"] is not None:
            d["temp"].append(r["temp"])
        if r["hum"] is not None:
            d["hum"].append(r["hum"])
    out = []
    for b in sorted(bins):
        d = bins[b]
        if len(d["soil"]) < 2 or not d["temp"] or not d["hum"]:
            continue
        out.append({"bin": b, "ts": b * 3600 + 1800, "soil": float(np.mean(d["soil"])),
                    "temp": float(np.mean(d["temp"])), "hum": float(np.mean(d["hum"])), "n": len(d["soil"])})
    return out


def drying_samples(readings, waterings, soak_hours=2.0):
    """Hour-to-hour changes in the soil reading, skipping any hour near a forward pump run."""
    hrs = hourly(readings)
    fwd = [(w["ts_start"], w["ts_end"]) for w in waterings if w["dir"] > 0 and (w["dur_s"] > 0.5 or w["src"] == "U")]
    out = []
    for a, b in zip(hrs, hrs[1:]):
        if b["bin"] != a["bin"] + 1:
            continue
        lo, hi = a["bin"] * 3600, (b["bin"] + 1) * 3600
        if any(s <= hi and e >= lo - soak_hours * 3600 for s, e in fwd):
            continue
        out.append({"ts": (a["ts"] + b["ts"]) / 2, "rate": b["soil"] - a["soil"],
                    "temp": (a["temp"] + b["temp"]) / 2, "hum": (a["hum"] + b["hum"]) / 2,
                    "soil": (a["soil"] + b["soil"]) / 2})
    return out


def design(rows):
    doy = [day_of_year(r["ts"]) for r in rows]
    s, c = season_terms(doy)
    return np.column_stack([[r["temp"] for r in rows], [r["hum"] for r in rows], s, c,
                            [r["soil"] for r in rows]])


# ---------------------------------------------------------------------------- fitting

def ridge(X, y, alphas):
    mu, sd = X.mean(axis=0), X.std(axis=0)
    sd = np.where(sd < 1e-9, 1.0, sd)
    Z = (X - mu) / sd
    ym = y.mean()
    A = Z.T @ Z + np.diag(alphas)
    w = np.linalg.solve(A, Z.T @ (y - ym))
    b = w / sd
    b0 = ym - float(b @ mu)
    return b0, b, w, mu, sd


def fit_drying(readings, waterings):
    rows = drying_samples(readings, waterings)
    n = len(rows)
    if n < 24:
        return {"ok": False, "n": n,
                "message": f"Needs at least 24 dry-spell hours to fit; has {n}. Keep the app running."}
    X = design(rows)
    y = np.array([r["rate"] for r in rows])
    span_days = (rows[-1]["ts"] - rows[0]["ts"]) / 86400
    season_alpha = n * (0.05 if span_days >= 300 else 5.0 if span_days >= 120 else 50.0)
    alphas = np.array([0.02 * n, 0.02 * n, season_alpha, season_alpha, 0.02 * n])
    b0, b, w, mu, sd = ridge(X, y, alphas)
    pred = b0 + X @ b
    sst = float(((y - y.mean()) ** 2).sum()) or 1e-9
    r2 = 1 - float(((y - pred) ** 2).sum()) / sst
    rmse = float(np.sqrt(((y - pred) ** 2).mean()))

    # honest check: fit on the first 80 % of time, score on the last 20 %
    r2_holdout = None
    if n >= 60:
        k = int(n * 0.8)
        hb0, hb, *_ = ridge(X[:k], y[:k], alphas * 0.8)
        yt, pt = y[k:], hb0 + X[k:] @ hb
        sst_t = float(((yt - yt.mean()) ** 2).sum())
        if sst_t > 1e-9:
            r2_holdout = 1 - float(((yt - pt) ** 2).sum()) / sst_t

    coef = {"intercept": float(b0)}
    coef.update({f: float(v) for f, v in zip(FEATURES, b)})
    std_effect = {f: float(v) for f, v in zip(FEATURES, w)}   # counts/hour per 1 standard deviation

    # partial dependence: vary one input, hold the rest at their averages
    def curve(i, xs):
        base = np.tile(mu, (len(xs), 1))
        base[:, i] = xs
        return (b0 + base @ b).tolist()

    pd_ = {}
    for i, f in ((0, "temp"), (1, "hum"), (4, "soil")):
        lo, hi = np.percentile(X[:, i], [3, 97])
        if hi - lo < 1e-6:
            lo, hi = lo - 1, hi + 1
        xs = np.linspace(lo, hi, 30)
        pd_[f] = {"x": xs.tolist(), "y": curve(i, xs)}
    days = np.arange(1, 366, 4)
    s, c = season_terms(days)
    base = np.tile(mu, (len(days), 1))
    base[:, 2], base[:, 3] = s, c
    pd_["doy"] = {"x": days.tolist(), "y": (b0 + base @ b).tolist(),
                  "observed": [float(min(day_of_year(r["ts"]) for r in rows)),
                               float(max(day_of_year(r["ts"]) for r in rows))]}

    idx = np.linspace(0, n - 1, min(n, 600)).astype(int)
    return {
        "ok": True, "n": n, "span_days": span_days, "r2": r2, "r2_holdout": r2_holdout, "rmse": rmse,
        "coef_per_unit": coef, "std_effect": std_effect,
        "means": {f: float(m) for f, m in zip(FEATURES, mu)},
        "sds": {f: float(v) for f, v in zip(FEATURES, sd)},
        "season_held": span_days < 300,
        "mean_rate": float(y.mean()),
        "pred_vs_actual": {"pred": pred[idx].round(3).tolist(), "actual": y[idx].round(3).tolist(),
                           "ts": [rows[i]["ts"] for i in idx]},
        "partial": pd_,
    }


def predict_rate(drying, temp, hum, ts, soil):
    if not drying or not drying.get("ok"):
        return None
    c = drying["coef_per_unit"]
    s, co = season_terms([day_of_year(ts)])
    return (c["intercept"] + c["temp"] * temp + c["hum"] * hum + c["season_sin"] * float(s[0])
            + c["season_cos"] * float(co[0]) + c["soil"] * soil)


def fit_response(readings, waterings):
    """Counts the soil reading drops per second of forward pumping, from each pump run."""
    ts = np.array([r["ts"] for r in readings]) if readings else np.array([])
    soil = np.array([r["soil"] if r["soil"] is not None else np.nan for r in readings]) if readings else np.array([])
    fwd = [w for w in waterings if w["dir"] > 0 and w["dur_s"] >= 2]
    starts = sorted(w["ts_start"] for w in waterings)
    events = []
    for w in fwd:
        before = soil[(ts >= w["ts_start"] - 900) & (ts < w["ts_start"])]
        a0, a1 = w["ts_end"] + 1200, w["ts_end"] + 3000
        if any(a0 - 1200 < s <= a1 for s in starts if s != w["ts_start"]):
            continue                      # another pump run muddies the "after" reading
        after = soil[(ts >= a0) & (ts <= a1)]
        before, after = before[~np.isnan(before)], after[~np.isnan(after)]
        if len(before) < 1 or len(after) < 2:
            continue
        drop = float(before.mean() - after.mean())
        events.append({"ts": w["ts_end"], "dur_s": w["dur_s"], "drop": drop, "per_s": drop / w["dur_s"]})
    good = [e["per_s"] for e in events if e["per_s"] > 0]
    return {"n": len(good), "per_s": float(np.median(good)) if good else None, "events": events[-60:]}


def preference(adjustments, n0=2.0):
    """Learned bias per kind (amount, frequency), in percent."""
    out = {}
    for kind in ("amount", "frequency"):
        num = den = 0.0
        wins = losses = pending = 0
        for a in adjustments:
            if a["kind"] != kind or a.get("source") != "user":
                continue                  # only your own feedback teaches the preference layer
            if a.get("outcome") in ("success", "failure"):
                s, w = (1 if a["outcome"] == "success" else -1), 1.0
            elif a.get("auto_outcome") in ("success", "failure"):
                s, w = (1 if a["auto_outcome"] == "success" else -1), 0.5
            else:
                pending += 1
                continue
            wins += s > 0
            losses += s < 0
            num += w * s * a["pct"]
            den += w
        out[kind] = {"pct": num / (n0 + den), "wins": wins, "losses": losses, "pending": pending}
    return out


def fit_all(readings, waterings, adjustments, now=None):
    now = now or time.time()
    return {"ts": now,
            "data": {"readings": len(readings), "waterings": len(waterings),
                     "first_ts": readings[0]["ts"] if readings else None},
            "drying": fit_drying(readings, waterings),
            "response": fit_response(readings, waterings),
            "preference": preference(adjustments)}


# ---------------------------------------------------------------------------- using the model

def dry_span_hours(model, ctrl, wet_target, temp=None, hum=None, ts=None):
    """Hours for the pot to dry from wet_target to the DRY threshold under given (or average) conditions."""
    d = (model or {}).get("drying") or {}
    if not d.get("ok"):
        return None
    m = d["means"]
    temp = m["temp"] if temp is None else temp
    hum = m["hum"] if hum is None else hum
    ts = time.time() if ts is None else ts
    span = ctrl["dry"] - wet_target
    if span <= 0:
        return 0.0
    # integrate in 10 steps because the rate depends on the soil level
    hours, steps = 0.0, 10
    for i in range(steps):
        level = wet_target + span * (i + 0.5) / steps
        r = predict_rate(d, temp, hum, ts, level)
        if r is None or r <= 0.05:
            return None
        hours += span / steps / r
    return hours


def recommend(model, ctrl, wet_target, status=None, now=None):
    now = now or time.time()
    out = {"pump_s": None, "hold_min": None, "next_water_h": None, "rate_now": None, "dry_span_h": None,
           "notes": []}
    if not model:
        out["notes"].append("No model yet.")
        return out
    pref = model.get("preference", {})
    pa = pref.get("amount", {}).get("pct", 0.0)
    pf = pref.get("frequency", {}).get("pct", 0.0)

    resp = model.get("response") or {}
    if resp.get("per_s"):
        need = max(0.0, ctrl["dry"] - wet_target)
        out["pump_s"] = float(np.clip(need / resp["per_s"] * (1 + pa / 100), 2, 120))
    else:
        out["notes"].append("Pump time needs a few waterings to learn how much each second of pumping wets the soil.")

    span = dry_span_hours(model, ctrl, wet_target)
    out["dry_span_h"] = span
    hold_h = ctrl["hold_min"] / 60
    if span is not None:
        total = span + hold_h
        target = total / (1 + pf / 100)
        out["hold_min"] = max(0.0, target - span) * 60
    else:
        out["notes"].append("Hold time needs the drying model (about a day of data without watering).")

    if status and status.get("soil") is not None and status.get("temp") is not None:
        r = predict_rate(model.get("drying"), status["temp"], status["hum"], now, status["soil"])
        out["rate_now"] = r
        if r is not None:
            if status["soil"] < ctrl["dry"]:
                out["next_water_h"] = ((ctrl["dry"] - status["soil"]) / r + hold_h) if r > 0.05 else None
            else:
                left = max(0.0, hold_h - status.get("dry_for_ms", 0) / 3600000)
                out["next_water_h"] = left
    return out


def apply_adjustment(ctrl, kind, pct, model, wet_target):
    """Return a new controller config with watering amount or frequency changed by pct percent."""
    new = dict(ctrl)
    f = 1 + pct / 100
    if f <= 0.05:
        raise ValueError("percentage too negative")
    if kind == "amount":
        new["pump_s"] = round(float(np.clip(ctrl["pump_s"] * f, 1, 120)), 1)
    elif kind == "frequency":
        span = dry_span_hours(model, ctrl, wet_target) or 24.0    # assume a day if the model isn't ready
        hold_h = ctrl["hold_min"] / 60
        target = (span + hold_h) / f
        new_hold = target - span
        if new_hold >= 0:
            new["hold_min"] = round(new_hold * 60, 1)
        else:
            # can't shorten the hold below zero: water at a wetter reading instead
            new["hold_min"] = 0.0
            frac = max(0.1, (span + new_hold) / span)
            new["dry"] = int(round(max(wet_target + 30, wet_target + (ctrl["dry"] - wet_target) * frac)))
    else:
        raise ValueError("kind must be amount or frequency")
    return new


def band_score(readings, ctrl, wet_target):
    """Share of readings in the healthy band: not much drier than DRY, not soggier than the wet target."""
    vals = [r["soil"] for r in readings if r["soil"] is not None]
    if len(vals) < 10:
        return None
    lo, hi = wet_target - 40, ctrl["dry"] + 25
    return sum(lo <= v <= hi for v in vals) / len(vals)


# ---------------------------------------------------------------------------- correlations

def correlations(readings, waterings):
    hrs = hourly(readings)
    rates = {round(r["ts"] - 1800): r["rate"] for r in drying_samples(readings, waterings)}
    names = ["soil", "temp", "hum", "drying_rate", "day_of_year"]
    rows = []
    for h in hrs:
        rows.append([h["soil"], h["temp"], h["hum"], rates.get(round(h["ts"]), np.nan), day_of_year(h["ts"])])
    M = np.array(rows, dtype=float) if rows else np.zeros((0, 5))
    mat = [[None] * 5 for _ in range(5)]
    for i in range(5):
        for j in range(5):
            ok = ~np.isnan(M[:, i]) & ~np.isnan(M[:, j]) if len(M) else np.array([], bool)
            if ok.sum() >= 8 and M[ok, i].std() > 1e-9 and M[ok, j].std() > 1e-9:
                mat[i][j] = float(np.corrcoef(M[ok, i], M[ok, j])[0, 1])
    idx = np.linspace(0, len(hrs) - 1, min(len(hrs), 2000)).astype(int) if hrs else []
    pts = {"ts": [hrs[i]["ts"] for i in idx], "soil": [hrs[i]["soil"] for i in idx],
           "temp": [hrs[i]["temp"] for i in idx], "hum": [hrs[i]["hum"] for i in idx],
           "rate": [None if np.isnan(M[i, 3]) else float(M[i, 3]) for i in idx]}
    return {"names": names, "matrix": mat, "n_hours": len(hrs), "points": pts}
