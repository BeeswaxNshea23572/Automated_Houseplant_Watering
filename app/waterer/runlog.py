"""Keeps the background copy alive and remembers how its last run ended (Setup -> Run in the background).

* The self-check: every minute the background copy asks itself for /api/ping. If it hasn't answered three
  times running (it hung, or ran out of something), it writes down why and exits, and systemd (Linux) or
  launchd (Mac) starts it again within seconds. They only restart a program that exits, not one that hangs.
* <data>/run.json: when the background copy started, when it last answered, and whether it stopped cleanly.
  A run that didn't stop cleanly (a crash, the self-check, the computer losing power) is shown on the Setup
  tab the next time, with its reason, so a stop isn't a mystery.
"""

import faulthandler
import json
import logging
import os
import threading
import time

import httpx

log = logging.getLogger("waterer")

_path = None
_lock = threading.Lock()


def _read(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(rec):
    tmp = _path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f)
    os.replace(tmp, _path)


def start(data_dir, port, version):
    """The background copy is starting: note it, and keep the last unexpected stop (if any) to show."""
    global _path
    _path = os.path.join(data_dir, "run.json")
    with _lock:
        prev = _read(_path) or {}
        unexpected = prev.get("unexpected")
        if prev.get("started") and not prev.get("clean"):
            unexpected = {"started": prev["started"], "last_seen": prev.get("alive") or prev["started"],
                          "restarted": time.time(), "reason": prev.get("reason"), "version": prev.get("version")}
            log.warning("the last background run (started %s) didn't stop cleanly%s",
                        time.strftime("%Y-%m-%d %H:%M", time.localtime(prev["started"])),
                        f": {prev['reason']}" if prev.get("reason") else "")
        _write({"pid": os.getpid(), "started": time.time(), "alive": time.time(), "port": port,
                "version": version, "clean": False, "reason": None, "unexpected": unexpected})


def alive():
    if _path:
        with _lock:
            rec = _read(_path) or {}
            if rec.get("pid") == os.getpid():
                rec["alive"] = time.time()
                _write(rec)


def stop(clean=True, reason=None):
    """Note how this run ended. A clean stop: quit, logged out, shut down, turned off, restarted for an update."""
    if _path:
        with _lock:
            rec = _read(_path) or {}
            if rec.get("pid") == os.getpid():
                rec.update(clean=clean, reason=reason, alive=time.time())
                _write(rec)


def report(data_dir):
    """For the Setup tab: this run's start, and the last unexpected stop in the past 14 days."""
    rec = _read(os.path.join(data_dir, "run.json")) or {}
    u = rec.get("unexpected")
    if u and time.time() - u.get("restarted", 0) > 14 * 86400:
        u = None
    return {"started": rec.get("started"), "unexpected": u}


def watchdog(port, every=60.0, timeout=None, fails_needed=3, on_fail=None):
    """Run in a thread. Exits the process if the app stops answering (see the module notes)."""
    timeout = timeout or min(20.0, every)
    fails, armed, last_ok = 0, False, time.time()
    url = f"http://127.0.0.1:{port}/api/ping"
    while True:
        t0 = time.time()
        time.sleep(every)
        if time.time() - t0 > every * 2.5:     # the computer was asleep: give the app a fresh start
            fails, last_ok = 0, time.time()
            continue
        try:
            ok = httpx.get(url, timeout=timeout).status_code == 200
        except Exception:                       # including "too many open files"
            ok = False
        if ok:
            fails, armed, last_ok = 0, True, time.time()
            try:
                alive()
            except OSError:
                pass
            continue
        if not armed:                           # still starting up
            continue
        fails += 1
        log.warning("self-check: the app didn't answer (%d of %d)", fails, fails_needed)
        if fails >= fails_needed:
            mins = max(1, round((time.time() - last_ok) / 60))
            reason = f"it stopped answering for {mins} minute{'s' if mins != 1 else ''}, so it restarted itself"
            log.error("self-check: %s; what each part was doing:", reason)
            for h in logging.getLogger().handlers:
                stream = getattr(h, "stream", None)
                if stream:
                    try:
                        h.flush()
                        faulthandler.dump_traceback(stream, all_threads=True)
                    except (OSError, ValueError, AttributeError):
                        pass
            stop(clean=False, reason=reason)
            if on_fail:
                return on_fail()
            logging.shutdown()
            os._exit(3)                         # systemd / launchd start it again
