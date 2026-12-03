"""Auto-updater for VLK Username Logger.

Updates come only from the GitHub repo set in Settings ("owner/repo" or "owner/repo@branch").
The repo needs a version.json like:
    {"version": "2.1.0", "notes": "What changed", "files": ["ui.html", "vlk_app.py", ...]}
Only the app's own files (MANAGED) can be replaced. Every file is downloaded first;
the current files are copied to backup/<version>/ before anything is overwritten.
"""
import json
import os
import re
import shutil
import time
import urllib.request
from urllib.error import HTTPError

HERE = os.path.dirname(os.path.abspath(__file__))
MANAGED = ("ui.html", "vlk_app.py", "fortnite.py", "roblox_names.py", "lookups.py", "updater.py",
           "KuromiUL.bat", "version.json", "icon.svg", "shop_image.py")
# old file -> the file that replaced it; the old one is removed (after its backup) once the new one exists
RETIRED = {"VLK Username Logger.bat": "KuromiUL.bat"}
REPO_RE = re.compile(r"([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:@([A-Za-z0-9._/-]+))?")


def current_version():
    try:
        with open(os.path.join(HERE, "version.json"), encoding="utf-8") as f:
            return json.load(f).get("version", "0.0.0")
    except (OSError, ValueError):
        return "0.0.0"


def _parse(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3]) or (0,)


def _raw_url(repo, path):
    m = REPO_RE.fullmatch(repo.strip())
    if not m:
        raise ValueError("Repo must look like owner/name (optionally owner/name@branch)")
    owner, name, branch = m.group(1), m.group(2), m.group(3) or "main"
    return f"https://raw.githubusercontent.com/{owner}/{name}/{branch}/{urllib.request.quote(path)}?t={int(time.time())}"


def _fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "VLKUsernameLogger-updater", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read()
    except HTTPError as e:
        raise OSError(f"GitHub answered HTTP {e.code} for {url.split('?')[0]}") from None


def check(repo):
    """-> {current, latest, notes, update} or {error}."""
    try:
        remote = json.loads(_fetch(_raw_url(repo, "version.json")))
    except (OSError, ValueError) as e:
        return {"error": str(e), "current": current_version()}
    latest = str(remote.get("version", "0.0.0"))
    return {"current": current_version(), "latest": latest, "notes": str(remote.get("notes", ""))[:2000],
            "update": _parse(latest) > _parse(current_version())}


def install(repo):
    """Download every listed file, back up the current ones, then swap them in."""
    try:
        remote = json.loads(_fetch(_raw_url(repo, "version.json")))
        files = [f for f in remote.get("files", []) if f in MANAGED and f != "version.json"]
        if not files:
            return {"error": "version.json lists no app files to update"}
        staged = {f: _fetch(_raw_url(repo, f)) for f in files}
        staged["version.json"] = json.dumps(remote, indent=1).encode()
    except (OSError, ValueError) as e:
        return {"error": f"Download failed, nothing was changed ({e})"}
    if b"<html" not in staged.get("ui.html", b"<html") or any(len(b) == 0 for b in staged.values()):
        return {"error": "A downloaded file looks broken, nothing was changed"}
    backup = os.path.join(HERE, "backup", current_version())
    os.makedirs(backup, exist_ok=True)
    for f in staged:
        if os.path.exists(os.path.join(HERE, f)):
            shutil.copy2(os.path.join(HERE, f), os.path.join(backup, f))
    for f, data in staged.items():
        tmp = os.path.join(HERE, f + ".new")
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, os.path.join(HERE, f))
    for old, new in RETIRED.items():
        if os.path.exists(os.path.join(HERE, old)) and os.path.exists(os.path.join(HERE, new)):
            shutil.copy2(os.path.join(HERE, old), os.path.join(backup, old))
            os.remove(os.path.join(HERE, old))
    return {"ok": True, "version": str(remote.get("version")), "backup": backup}
