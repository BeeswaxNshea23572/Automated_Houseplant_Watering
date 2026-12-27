"""Model plugins: the plant-health model is one Python file that can be updated, swapped and shared.

Where plugins live
  * built in:   app/plugins/model/plant_health.py (comes with the app; app updates bring newer ones)
  * installed:  <data>/plugins/model/<id>-<version>.py (downloaded from GitHub, or a file someone sent you).
                <data> is ~/.giga-waterer, so installed models survive app updates.
  <data>/plugins/model/state.json says which one is in use and which was in use before it (for "go back").
  If the built-in model is a newer version of the same plugin, the built-in one is used.

Before any plugin is used, the app
  1. reads it without running it (Python's ast): a PLUGIN dict, fit() and recommend(), only allowed imports,
     no open/eval/exec/__import__ and no double-underscore tricks. These are checks, not a sandbox: a model is
     code, so only install ones from people you trust.
  2. tests it in a separate Python process on made-up data, with a time limit: fit() and recommend() must
     return what the Model tab needs, and nothing may crash.

Sharing: "Propose it on GitHub" opens GitHub's new-file page for app/plugins/model/contrib/<id>-<version>.py
with the code copied to the clipboard; GitHub then makes the pull request (forking first if you can't write
to the repository). Your readings and scores are never part of a plugin.
"""
import ast
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import types
import urllib.parse

import httpx

from . import updater as U

log = logging.getLogger("waterer.plugins")

API = 1
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUNDLED = os.path.join(APP_DIR, "plugins", "model", "plant_health.py")
CLOUD_PATH = "app/plugins/model/plant_health.py"          # in the repository: the newest model
CONTRIB_DIR = "app/plugins/model/contrib"                 # where proposed models go
MAX_BYTES = 200_000
ALLOWED_IMPORTS = {"math", "time", "statistics", "random", "collections", "itertools", "functools", "bisect",
                   "numpy"}
BANNED_NAMES = {"eval", "exec", "compile", "open", "__import__", "globals", "locals", "vars", "getattr", "setattr",
                "delattr", "input", "breakpoint", "exit", "quit", "memoryview", "help"}
FEATURES = {"freq_week", "ml_watering", "ml_week", "ml_l_week", "pump_s_watering", "n_waterings", "n_readings",
            "span_days", "soil_l", "temp", "hum", "moist", "wet_moist", "doy"}
MANIFEST_KEYS = ("api", "id", "name", "version", "author", "summary")
PREFILL_MAX = 7500                                        # longer links than this may be refused by GitHub


class PluginError(ValueError):
    """A plain-language reason a plugin can't be used. Nothing was changed."""


_lock = threading.RLock()
_state = {"data_dir": os.path.expanduser("~/.giga-waterer"), "mod": None, "info": None}


def setup(data_dir):
    with _lock:
        _state.update(data_dir=data_dir, mod=None, info=None)


def user_dir():
    return os.path.join(_state["data_dir"], "plugins", "model")


def _state_path():
    return os.path.join(user_dir(), "state.json")


def _read_state():
    try:
        with open(_state_path()) as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(st):
    os.makedirs(user_dir(), exist_ok=True)
    tmp = _state_path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, _state_path())


# ---------------------------------------------------------------------------------------------- 1. read it
def inspect(source):
    """Check a plugin's text without running it. Returns its manifest (plus sha256 and size)."""
    if isinstance(source, bytes):
        try:
            source = source.decode("utf-8")
        except UnicodeDecodeError as e:
            raise PluginError("That file isn't text (UTF-8), so it can't be a model plugin.") from e
    if len(source.encode("utf-8")) > MAX_BYTES:
        raise PluginError(f"That file is over {MAX_BYTES // 1000} kB: too big for a model plugin.")
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        raise PluginError(f"That file isn't valid Python (line {e.lineno}: {e.msg}).") from e
    manifest, defs, assigns = None, set(), set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            defs.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    assigns.add(t.id)
                    if t.id == "PLUGIN":
                        try:
                            manifest = ast.literal_eval(node.value)
                        except ValueError as e:
                            raise PluginError("PLUGIN must be written out as a plain dict of text and numbers.") from e
    if not isinstance(manifest, dict):
        raise PluginError("That file has no PLUGIN = {...} description, so it isn't a model plugin.")
    for k in MANIFEST_KEYS:
        if k not in manifest:
            raise PluginError(f"The PLUGIN description is missing \"{k}\".")
    if manifest["api"] != API:
        raise PluginError(f"That plugin is written for plugin version {manifest['api']}; this app takes version {API}. "
                          f"Update the app, or ask for a plugin for version {API}.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,48}", str(manifest["id"])):
        raise PluginError("The plugin's id must be short, lower-case letters, digits and dashes.")
    if not re.fullmatch(r"\d+(\.\d+){0,3}", str(manifest["version"])):
        raise PluginError("The plugin's version must look like 1.2.3.")
    for k in ("name", "author", "summary"):
        if not isinstance(manifest[k], str) or not manifest[k].strip() or len(manifest[k]) > 300:
            raise PluginError(f"The plugin's {k} must be a short piece of text.")
    for name in ("fit", "recommend"):
        if name not in defs:
            raise PluginError(f"The plugin has no {name}() function.")
    for name in ("PREDICTORS", "MIN_RESPONSES"):
        if name not in assigns:
            raise PluginError(f"The plugin doesn't set {name}.")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in ALLOWED_IMPORTS:
                    raise PluginError(f"The plugin imports {a.name}; a model may only use "
                                      f"{', '.join(sorted(ALLOWED_IMPORTS))}.")
        elif isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "").split(".")[0] not in ALLOWED_IMPORTS:
                raise PluginError(f"The plugin imports from {node.module or '.'}; a model may only use "
                                  f"{', '.join(sorted(ALLOWED_IMPORTS))}.")
        elif isinstance(node, ast.Name) and (node.id in BANNED_NAMES or node.id.startswith("__")):
            raise PluginError(f"The plugin uses {node.id}, which a model has no need for, so it wasn't used.")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise PluginError(f"The plugin uses .{node.attr}, which a model has no need for, so it wasn't used.")
    out = {k: manifest[k] for k in MANIFEST_KEYS}
    out["version"] = str(out["version"])
    out["sha256"] = hashlib.sha256(source.encode("utf-8")).hexdigest()
    out["bytes"] = len(source.encode("utf-8"))
    return out


# ---------------------------------------------------------------------------------------------- 2. test it
# Runs in a separate Python process (python -I), with the plugin's text on stdin. Prints one JSON line.
_RUNNER = r'''
import json, math, random, sys, types
src = sys.stdin.read()
FEATURES = set(json.loads(sys.argv[1]))
def check(cond, why):
    if not cond:
        raise AssertionError(why)
def num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
try:
    mod = types.ModuleType("model_plugin")
    exec(compile(src, "model_plugin.py", "exec"), mod.__dict__)
    P = mod.PREDICTORS
    check(isinstance(P, (list, tuple)) and P, "PREDICTORS must be a non-empty list")
    for p in P:
        check(isinstance(p, (list, tuple)) and len(p) == 5, "each predictor must be (key, label, unit, settable, step)")
        check(p[0] in FEATURES, "unknown feature in PREDICTORS: %r" % (p[0],))
        check(isinstance(p[1], str) and isinstance(p[2], str) and num(p[4]), "predictor %r: label, unit or step" % (p[0],))
    need = mod.MIN_RESPONSES
    check(isinstance(need, int) and 2 <= need <= 100, "MIN_RESPONSES must be a whole number from 2 to 100")
    rng = random.Random(3)
    rows = []
    t0 = 1_780_000_000
    for i in range(16):
        fq = rng.choice([1.0, 1.5, 2.0, 3.5]); ml = rng.choice([150.0, 250.0, 350.0])
        f = {"freq_week": fq, "ml_watering": ml, "ml_week": fq * ml, "ml_l_week": fq * ml / 2.0,
             "pump_s_watering": ml / 1.43, "n_waterings": int(fq * 2), "n_readings": 20000, "span_days": 14.0,
             "soil_l": 2.0, "temp": 20 + rng.random() * 4, "hum": 40 + rng.random() * 20,
             "moist": 30 + rng.random() * 40, "wet_moist": 60 + rng.random() * 30, "doy": 1 + (i * 9) % 365}
        if i % 5 == 0:
            f["temp"] = None
        score = max(1, min(5, round(2 + 0.4 * fq + 0.004 * ml + rng.gauss(0, 0.5))))
        rows.append(dict(f, ts=t0 + i * 3 * 86400, score=float(score), id=i + 1, note=""))
    few = mod.fit(rows[:1])
    check(isinstance(few, dict) and few.get("ok") is False and isinstance(few.get("message"), str),
          "fit() with too few scores must return ok False and a message")
    m = mod.fit(rows)
    check(isinstance(m, dict), "fit() must return a dict")
    for k in ("n", "need", "rows", "ok"):
        check(k in m, "fit() result is missing %r" % k)
    json.dumps(m)
    if m["ok"]:
        for k in ("effects", "strength", "loo_r2", "r2_in", "fitted", "cols", "mu", "sd", "fill", "b0", "w", "boot"):
            check(k in m, "fit() result is missing %r" % k)
        k = len(m["cols"])
        check(k > 0 and all(len(m[x]) == k for x in ("mu", "sd", "fill", "w")), "cols, mu, sd, fill and w must be the same length")
        check(all(num(v) for x in ("mu", "sd", "fill", "w") for v in m[x]) and num(m["b0"]), "the linear summary must be numbers")
        check(all(v != 0 for v in m["sd"]), "sd must not contain 0")
        check(isinstance(m["boot"], list) and all(len(b) == k for b in m["boot"]), "each boot row must have one number per col")
        check(isinstance(m["strength"], str) and num(m["loo_r2"]), "strength must be text and loo_r2 a number")
        for e in m["effects"]:
            check(isinstance(e, dict) and isinstance(e.get("label"), str) and "key" in e and num(e.get("per_sd", 0)),
                  "each effect needs key, label and per_sd")
    now_f = dict(rows[-1]); [now_f.pop(x) for x in ("ts", "score", "id", "note")]
    for n_scores in (1, len(rows)):
        recs = mod.recommend(m if n_scores > 1 else few, now_f, {"mode": "schedule", "every_days": 3, "water_ml": 250},
                             {"ml_per_s": 1.43}, 2.0, n_scores)
        check(isinstance(recs, list), "recommend() must return a list")
        for r in recs:
            check(isinstance(r, dict) and isinstance(r.get("title"), str) and isinstance(r.get("text"), str),
                  "each suggestion needs a title and text")
        json.dumps(recs)
    print(json.dumps({"ok": True, "fit_ok": bool(m["ok"]), "recs": len(recs)}))
except Exception as e:
    print(json.dumps({"ok": False, "error": "%s: %s" % (e.__class__.__name__, e)}))
'''


def self_test(source, timeout=90):
    """Run the plugin on made-up data in a separate process. Raises PluginError if anything is wrong."""
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _RUNNER, json.dumps(sorted(FEATURES))], input=source,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise PluginError(f"The plugin took over {timeout} s on a small test, so it wasn't used.") from e
    line = (r.stdout or "").strip().splitlines()[-1:] or [""]
    try:
        res = json.loads(line[0])
    except ValueError as e:
        raise PluginError(f"The plugin's test didn't finish ({(r.stderr or '').strip()[-200:] or 'no output'}).") from e
    if not res.get("ok"):
        raise PluginError(f"The plugin failed its test on made-up data ({res.get('error')}), so it wasn't used.")
    return res


# ---------------------------------------------------------------------------------------------- 3. use it
def _load(source, label):
    mod = types.ModuleType("model_plugin")
    mod.__file__ = label
    exec(compile(source, label, "exec"), mod.__dict__)
    return mod


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _candidates():
    """(path, manifest, origin) of the one to use, and of the previous one (or None)."""
    bundled_src = _read(BUNDLED)
    bundled = (BUNDLED, inspect(bundled_src), "built in")
    st = _read_state()

    def get(name):
        if not name or name == "bundled":
            return bundled
        path = os.path.join(user_dir(), os.path.basename(name))
        try:
            return (path, inspect(_read(path)), (st.get("origin") or {}).get(os.path.basename(name), "installed"))
        except (OSError, PluginError) as e:
            log.warning("installed model %s can't be used (%s): using the built-in one", name, e)
            return None

    cur = get(st.get("active")) or bundled
    if cur is not bundled and cur[1]["id"] == bundled[1]["id"] and U.vtuple(bundled[1]["version"]) > U.vtuple(cur[1]["version"]):
        log.info("the built-in model %s is newer than the installed %s: using it", bundled[1]["version"], cur[1]["version"])
        st.update(previous=os.path.basename(cur[0]), active="bundled")
        _write_state(st)
        cur = bundled
    prev_name = st.get("previous")
    prev = get(prev_name) if prev_name else None
    if prev and prev[0] == cur[0]:
        prev = None
    return cur, prev


def active():
    """The model plugin in use (loaded once, again after any change)."""
    with _lock:
        if _state["mod"] is None:
            cur, prev = _candidates()
            try:
                mod = _load(_read(cur[0]), cur[0])
            except Exception as e:                   # an installed file that breaks on load: fall back
                if cur[0] == BUNDLED:
                    raise
                log.warning("model %s failed to load (%s): using the built-in one", cur[0], e)
                cur, prev = (BUNDLED, inspect(_read(BUNDLED)), "built in"), None
                mod = _load(_read(BUNDLED), BUNDLED)
            _state["mod"] = mod
            _state["info"] = {**cur[1], "origin": cur[2], "file": os.path.basename(cur[0]), "builtin": cur[0] == BUNDLED,
                              "previous": ({**prev[1], "origin": prev[2]} if prev else None),
                              "builtin_version": inspect(_read(BUNDLED))["version"]}
        return _state["mod"]


def info():
    active()
    return dict(_state["info"])


def _reload():
    _state["mod"] = None
    _state["info"] = None
    active()


def install(source, origin):
    """Check, test and switch to a plugin. origin: 'downloaded' or 'from a file'. The previous one is kept."""
    man = inspect(source)
    self_test(source)
    with _lock:
        cur = info()
        os.makedirs(user_dir(), exist_ok=True)
        name = f"{man['id']}-{man['version']}.py"
        path = os.path.join(user_dir(), name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(source)
        os.replace(tmp, path)
        st = _read_state()
        st.setdefault("origin", {})[name] = origin
        st["previous"] = "bundled" if cur["builtin"] else cur["file"]
        st["active"] = name
        _write_state(st)
        _reload()
        log.info("model plugin %s %s installed (%s)", man["id"], man["version"], origin)
        return info()


def go_back():
    """Swap to the model that was in use before this one."""
    with _lock:
        cur = info()
        if not cur["previous"]:
            raise PluginError("There's no previous model to go back to.")
        st = _read_state()
        back = st.get("previous") or "bundled"
        st["previous"] = "bundled" if cur["builtin"] else cur["file"]
        st["active"] = back
        _write_state(st)
        _reload()
        return info()


def cloud_url(commit=None):
    return U.raw_url(CLOUD_PATH, commit)


def _fetch_cloud():
    """The model file on GitHub's main branch, read at its newest commit (never out of date; see updater.head_commit)."""
    commit = U.head_commit()
    try:
        r = httpx.get(cloud_url(commit), timeout=15.0, follow_redirects=True)
        if commit and r.status_code != 200:
            r = httpx.get(cloud_url(), timeout=15.0, follow_redirects=True)
    except httpx.HTTPError as e:
        raise PluginError(f"Couldn't reach GitHub ({e.__class__.__name__}). Check this computer is online.") from e
    if r.status_code == 404:
        raise PluginError(f"GitHub didn't find the model at {U.repo_url()}. If that repository is private, the app "
                          f"can't see it: make it public, or get the model file from its owner and use Install a "
                          f"model file.")
    if r.status_code != 200:
        raise PluginError(f"GitHub answered {r.status_code}. Try again later.")
    return r.text


def check_cloud():
    """The newest model on GitHub, read but not run. Never raises: problems come back in 'error'."""
    cur = info()
    out = {"current": cur["version"], "latest": None, "newer": False, "error": None, "name": None}
    try:
        man = inspect(_fetch_cloud())
    except PluginError as e:
        out["error"] = str(e)
        return out
    out.update(latest=man["version"], name=man["name"], id=man["id"],
               newer=man["id"] != cur["id"] or U.vtuple(man["version"]) > U.vtuple(cur["version"]))
    if man["sha256"] == cur["sha256"]:
        out["newer"] = False
    return out


def update_from_cloud():
    return install(_fetch_cloud(), "downloaded")


def source():
    """(file name, text) of the model in use, for saving or sharing."""
    cur = info()
    path = BUNDLED if cur["builtin"] else os.path.join(user_dir(), cur["file"])
    return f"{cur['id']}-{cur['version']}.py", _read(path)


def proposal():
    """What 'Propose it on GitHub' needs: GitHub's new-file page for this model, and its text to paste."""
    name, text = source()
    cur = info()
    path = f"{CONTRIB_DIR}/{name}"
    msg = f"Model plugin: {cur['name']} {cur['version']}"
    q = {"filename": path, "message": msg,
         "description": f"{cur['summary']}\n\nProposed from the Plant Waterer app. Only the model's code is "
                        f"included: no readings or scores."}
    base = f"https://github.com/{U.REPO}/new/{U.BRANCH}?"
    short = base + urllib.parse.urlencode(q)
    full = base + urllib.parse.urlencode({**q, "value": text})
    return {"url": full if len(full) <= PREFILL_MAX else short, "prefilled": len(full) <= PREFILL_MAX,
            "path": path, "title": msg, "source": text, "repo": U.repo_url()}
