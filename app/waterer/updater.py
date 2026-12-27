"""Update the app itself from GitHub (Setup -> This app -> Update the app).

What it changes: only the downloaded app folder (the one with run.sh in it, and the repository folder around it).
What it never touches: ~/.giga-waterer, where your readings, scores, calibration, settings and the model's data live.
Before changing anything it also
  * saves a copy of the database in ~/.giga-waterer/backups/ (the last 5 are kept), and
  * keeps the old app folder in ~/.giga-waterer/app-before-update/ so you can go back.

Two ways to update:
  * the folder is a git clone  ->  git fetch origin main, then a fast-forward merge (works with a private
                                  repository if git can sign in)
  * the folder came from a ZIP ->  download the repository ZIP from GitHub and copy its files over this folder.
    That needs the repository to be public: GitHub answers 404 to a private one without a sign-in.

For testing, WATERER_UPDATE_SOURCE=http://host:port points both downloads somewhere else
({source}/app/VERSION and {source}/archive.zip).
"""
import io
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile

import httpx

log = logging.getLogger("waterer.update")

REPO = "BeeswaxNshea23572/Automated_Houseplant_Watering"
BRANCH = "main"
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # .../app
ROOT = os.path.dirname(APP_DIR)                                         # the downloaded repository folder
SKIP = {".venv", ".git", "__pycache__", "arduino_secrets.h", ".DS_Store"}
MAX_ZIP = 300 * 1024 * 1024
KEEP_BACKUPS = 5


def repo_url():
    return f"https://github.com/{REPO}"


def _source():
    return os.environ.get("WATERER_UPDATE_SOURCE", "").rstrip("/")


def head_commit(timeout=10.0):
    """The newest commit on the main branch, from GitHub's API, or None if GitHub won't say (offline, or its limit of
    60 questions an hour from one address). Why: GitHub keeps copies of the branch's files for up to 5 minutes, so
    right after a new version is pushed, asking for main/app/VERSION can still answer the old number. A file read
    at its commit's own address is never out of date, and the API's answer is at most a minute old."""
    if _source():
        return None
    try:
        r = httpx.get(f"https://api.github.com/repos/{REPO}/commits/{BRANCH}", timeout=timeout,
                      headers={"Accept": "application/vnd.github.sha"})
    except httpx.HTTPError:
        return None
    sha = r.text.strip()
    return sha if r.status_code == 200 and len(sha) == 40 and all(c in "0123456789abcdef" for c in sha) else None


def raw_url(path, commit=None):
    """A file of the repository: at the given commit if known (never out of date), else on the main branch."""
    s = _source()
    return f"{s}/{path}" if s else f"https://raw.githubusercontent.com/{REPO}/{commit or BRANCH}/{path}"


def version_url(commit=None):
    return raw_url("app/VERSION", commit)


def zip_url(commit=None):
    s = _source()
    if s:
        return f"{s}/archive.zip"
    return f"https://codeload.github.com/{REPO}/zip/{commit}" if commit else f"https://codeload.github.com/{REPO}/zip/refs/heads/{BRANCH}"


def current_version():
    try:
        with open(os.path.join(APP_DIR, "VERSION")) as f:
            return f.read().strip() or "0"
    except OSError:
        return "0"


def vtuple(v):
    out = []
    for part in str(v or "0").strip().split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out)


def how():
    """'git' when the folder is a git clone and git is installed, else 'zip'."""
    if os.path.isdir(os.path.join(ROOT, ".git")) and shutil.which("git"):
        return "git"
    return "zip"


def _not_found_text():
    return (f"GitHub didn't find the app at {repo_url()}. If that repository is private, the app can't see it "
            f"without a sign-in: make it public, or download the ZIP again yourself (your data is kept).")


def check(timeout=10.0):
    """Ask GitHub for the newest version number. Never raises: problems come back in 'error'."""
    cur = current_version()
    out = {"current": cur, "latest": None, "newer": False, "how": how(), "repo": repo_url(), "error": None,
           "checked": time.time(), "commit": None}
    commit = head_commit(timeout)
    try:
        r = httpx.get(version_url(commit), timeout=timeout, follow_redirects=True)
        if commit and r.status_code != 200:             # odd answer for that commit: ask the branch instead
            commit = None
            r = httpx.get(version_url(), timeout=timeout, follow_redirects=True)
    except httpx.HTTPError as e:
        out["error"] = f"Couldn't reach GitHub ({e.__class__.__name__}). Check this computer is online, then try again."
        return out
    if r.status_code == 404:
        out["error"] = _not_found_text()
        return out
    if r.status_code != 200:
        out["error"] = f"GitHub answered {r.status_code}. Try again later."
        return out
    latest = r.text.strip().splitlines()[0].strip() if r.text.strip() else ""
    if not latest or not any(ch.isdigit() for ch in latest) or len(latest) > 40:
        out["error"] = "GitHub sent something that isn't a version number. Try again later."
        return out
    out["latest"] = latest
    out["newer"] = vtuple(latest) > vtuple(cur)
    out["commit"] = commit
    return out


# ---------------------------------------------------------------------------------------------- safety copies
def backup_database(data_dir):
    """Copy waterer.db into data_dir/backups with SQLite's own backup (safe while the app is using it)."""
    src = os.path.join(data_dir, "waterer.db")
    if not os.path.exists(src):
        return None
    bdir = os.path.join(data_dir, "backups")
    os.makedirs(bdir, exist_ok=True)
    dst = os.path.join(bdir, time.strftime("waterer-before-update-%Y%m%d-%H%M%S.db"))
    a = sqlite3.connect(src)
    b = sqlite3.connect(dst)
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()
    olds = sorted(f for f in os.listdir(bdir) if f.startswith("waterer-before-update-") and f.endswith(".db"))
    for f in olds[:-KEEP_BACKUPS]:
        try:
            os.remove(os.path.join(bdir, f))
        except OSError:
            pass
    return dst


def _copy_tree(src, dst):
    """Copy files from src over dst. Adds and replaces; never deletes. Skips SKIP names."""
    n = 0
    for base, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in SKIP]
        rel = os.path.relpath(base, src)
        tdir = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(tdir, exist_ok=True)
        for f in files:
            if f in SKIP:
                continue
            s, t = os.path.join(base, f), os.path.join(tdir, f)
            tmp = t + ".updating"
            shutil.copy2(s, tmp)
            os.replace(tmp, t)               # each file swaps in whole: never half-written
            n += 1
    return n


def keep_old_app(data_dir):
    """Keep a copy of the app folder as it is now (without .venv) in data_dir/app-before-update/."""
    dst = os.path.join(data_dir, "app-before-update")
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    shutil.copytree(APP_DIR, dst, ignore=shutil.ignore_patterns(*SKIP))
    with open(os.path.join(dst, "KEPT.txt"), "w") as f:
        f.write(f"The app folder as it was before updating from version {current_version()} on "
                f"{time.strftime('%Y-%m-%d %H:%M')}.\nTo go back, copy these files over the app folder "
                f"(the one with run.sh in it) and start the app again.\n")
    return dst


# ---------------------------------------------------------------------------------------------- the update
def _download_zip():
    url = zip_url(head_commit())                         # the newest commit's own ZIP when GitHub says which it is
    try:
        with httpx.stream("GET", url, timeout=httpx.Timeout(120.0, connect=10.0), follow_redirects=True) as r:
            if r.status_code == 404:
                raise ValueError(_not_found_text())
            if r.status_code != 200:
                raise ValueError(f"GitHub answered {r.status_code} to the download. Try again later.")
            buf = io.BytesIO()
            for chunk in r.iter_bytes():
                buf.write(chunk)
                if buf.tell() > MAX_ZIP:
                    raise ValueError("The download is far bigger than expected, so it was stopped.")
    except httpx.HTTPError as e:
        raise ValueError(f"The download didn't finish ({e.__class__.__name__}). Check this computer is online, "
                         f"then try again. Nothing was changed.") from e
    try:
        return zipfile.ZipFile(buf)
    except zipfile.BadZipFile as e:
        raise ValueError("The download wasn't a ZIP file. Try again later. Nothing was changed.") from e


def _extract(z, into):
    """Extract a GitHub ZIP safely; return the path of its one top folder."""
    tops = set()
    for info in z.infolist():
        name = info.filename
        if name.startswith("/") or "\\" in name or any(p == ".." for p in name.split("/")):
            raise ValueError("The download has an unsafe file name in it, so it wasn't used. Nothing was changed.")
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            continue                                     # skip symbolic links
        tops.add(name.split("/")[0])
        z.extract(info, into)
    if len(tops) != 1:
        raise ValueError("The download isn't laid out like this app. Nothing was changed.")
    top = os.path.join(into, tops.pop())
    if not os.path.isfile(os.path.join(top, "app", "waterer", "__main__.py")) or \
            not os.path.isfile(os.path.join(top, "app", "VERSION")):
        raise ValueError("The download doesn't contain the app. Nothing was changed.")
    return top


def _install_requirements(req_path):
    """Install the new version's libraries into this app's .venv before any file changes."""
    stamp = os.path.join(APP_DIR, ".venv", ".installed-requirements")
    try:
        with open(req_path, "rb") as a:
            new = a.read()
        with open(stamp, "rb") as b:
            if b.read() == new:
                return False
    except OSError:
        pass
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", req_path],
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        log.warning("pip failed: %s", (r.stderr or r.stdout)[-800:])
        raise ValueError("Couldn't download the new version's libraries, so nothing was changed. Check this computer "
                         "is online, then try again.")
    if os.path.isdir(os.path.dirname(stamp)):
        shutil.copyfile(req_path, stamp)
    return True


def _git(*args, timeout=300):
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, timeout=timeout)


def _git_fail(r, what):
    tail = (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]
    return ValueError(f"git couldn't {what} ({tail[0][:200]}). Nothing was changed. If you edited files in this "
                      f"folder, commit or undo them, then try again.")


def apply(data_dir):
    """Update the app folder to the newest version. Raises ValueError with a plain message if it can't.
    Order: get and check the new version first, then save copies of your data and the old app, then change files."""
    old = current_version()
    if how() == "git":
        b = _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if b != BRANCH:
            raise ValueError(f"This folder is on the branch \"{b}\"; updates come from {BRANCH}. Switch with "
                             f"git checkout {BRANCH}, then try again. Nothing was changed.")
        r = _git("fetch", "-q", "origin", BRANCH)
        if r.returncode != 0:
            raise _git_fail(r, "download the new version")
        req = _git("show", f"origin/{BRANCH}:app/requirements.txt")
        if req.returncode != 0:
            raise _git_fail(req, "read the new version")
        db_copy = backup_database(data_dir)
        kept = keep_old_app(data_dir)
        tmp = os.path.join(data_dir, "update-requirements.txt")
        with open(tmp, "w") as f:
            f.write(req.stdout)
        try:
            libs = _install_requirements(tmp)
        finally:
            os.remove(tmp)
        r = _git("merge", "--ff-only", f"origin/{BRANCH}")
        if r.returncode != 0:
            raise _git_fail(r, "update this folder")
        files = None
    else:
        z = _download_zip()
        tmp = os.path.join(data_dir, "update-download")
        if os.path.isdir(tmp):
            shutil.rmtree(tmp)
        os.makedirs(tmp)
        try:
            top = _extract(z, tmp)
            db_copy = backup_database(data_dir)
            kept = keep_old_app(data_dir)
            libs = _install_requirements(os.path.join(top, "app", "requirements.txt"))
            files = _copy_tree(top, ROOT)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    new = current_version()
    log.info("app updated from %s to %s (%s)", old, new, how())
    return {"ok": True, "from": old, "to": new, "how": how(), "files": files, "libraries": libs,
            "db_backup": db_copy, "old_app": kept, "data_dir": data_dir}


def restart_args():
    """The command that starts this same app again, without opening another browser window."""
    args = [a for a in sys.argv[1:] if a != "--no-browser"]
    return [sys.executable, "-m", "waterer", "--no-browser"] + args


def restart():
    """Replace this process with a fresh copy of the (updated) app: same port, same options."""
    from . import runlog
    runlog.stop(clean=True, reason="restarted to update")     # not an unexpected stop
    os.chdir(APP_DIR)
    logging.shutdown()
    os.execv(sys.executable, restart_args())


if __name__ == "__main__":                      # python -m waterer.updater  -> show what check() sees
    print(json.dumps(check(), indent=2))
