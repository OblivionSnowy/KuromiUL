"""Fortnite lookups for VLK Username Logger.

Epic has no public API for outside apps, so this uses two community sites:
  - fortnite-api.com: Item Shop and news (no key), stats and name checks (free key)
  - api-fortnite.com: account lookups, console names, stats, season dates (free key)
A key from either site works; the code works out which site a key belongs to.
"""
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError

UA = {"User-Agent": "VLKUsernameLogger/1.0"}
FN_API = "https://fortnite-api.com"
API_FN = "https://prod.api-fortnite.com"
provider_for_key = {}  # key -> "fortnite-api.com" | "api-fortnite.com"
_cache = {}
_cache_lock = threading.Lock()


def valid(name):
    """Epic display names: 3-16 chars, letters, digits, space, dot, dash, underscore."""
    return bool(re.fullmatch(r"[A-Za-z0-9._ -]{3,16}", name)) and name == name.strip()


DEBUG_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fortnite_debug.log")


def _log(url, status, body):
    # replies only (never the key), trimmed, and the file is kept small
    if "/v2/shop" in url or "/news" in url:
        return
    try:
        if os.path.exists(DEBUG_LOG) and os.path.getsize(DEBUG_LOG) > 200_000:
            os.remove(DEBUG_LOG)
        with open(DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {status} {url}\n  {json.dumps(body)[:1500]}\n")
    except OSError:
        pass


def _get(url, headers=None):
    """GET url -> (status, parsed JSON or {}). Network errors raise OSError."""
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            status = r.status
    except HTTPError as e:
        raw, status = e.read(), e.code
    try:
        body = json.loads(raw) if raw else {}
    except ValueError:
        body = {"_text": raw[:300].decode("utf-8", "replace")}
    _log(url, status, body)
    return status, body


def _error_text(body):
    if not isinstance(body, dict):
        return ""
    return str(body.get("error") or body.get("title") or body.get("detail") or "")


def _cached(key, seconds, fetch):
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < seconds:
            return hit[1]
    value = fetch()
    with _cache_lock:
        _cache[key] = (time.time(), value)
    return value


def provider(key):
    """Which site issued this key, found with one cheap probe; None if neither accepts it."""
    if not key:
        return None
    if key in provider_for_key:
        return provider_for_key[key]
    status, _ = _get(f"{FN_API}/v2/stats/br/v2?name=Ninja", {"Authorization": key})
    if status != 401:
        provider_for_key[key] = "fortnite-api.com"
        return "fortnite-api.com"
    status, _ = _get(f"{API_FN}/api/v1/season", {"x-api-key": key})
    if status not in (401, 403):
        provider_for_key[key] = "api-fortnite.com"
        return "api-fortnite.com"
    return None


NO_KEY = "Add your free Fortnite API key in Settings"
BAD_KEY = "Neither fortnite-api.com nor api-fortnite.com accepted this key, check it in Settings"


# ---------------------------------------------------------------- name checks
def check(name, key):
    """Is an Epic display name free? Returns (code, message) like roblox_names.check:
    0 free, 1 taken, None error."""
    if not key:
        return None, NO_KEY
    try:
        site = provider(key)
        if site == "fortnite-api.com":
            status, body = _get(f"{FN_API}/v2/stats/br/v2?" + urllib.parse.urlencode({"name": name}),
                                {"Authorization": key})
            if status == 404 and "not exist" in _error_text(body):
                return 0, "No Epic account uses this name"
            if status in (200, 403, 404):  # private stats / never played still means the account exists
                return 1, "Username is already in use"
        elif site == "api-fortnite.com":
            status, _ = _get(f"{API_FN}/api/v1/account/displayName/" + urllib.parse.quote(name), {"x-api-key": key})
            if status in (200, 404):
                return (1, "Username is already in use") if status == 200 else (0, "No Epic account uses this name")
        else:
            return None, BAD_KEY
    except OSError as e:
        return None, str(e)
    if status == 429:
        return None, "Fortnite API is rate limiting, slowing down"
    return None, f"Fortnite API error {status} ({site})"


def console_names(name, key):
    """Is this name used by a console account linked to Epic? {platform: True/False/None}."""
    out = {"psn": None, "xbl": None, "nintendo": None}
    site = provider(key)
    for platform in out:
        try:
            if site == "api-fortnite.com":
                status, _ = _get(f"{API_FN}/api/v1/account/external/{platform}/displayName/"
                                 + urllib.parse.quote(name) + "?caseInsensitive=true", {"x-api-key": key})
                out[platform] = {200: True, 404: False}.get(status)
            elif site == "fortnite-api.com" and platform != "nintendo":  # it only knows PSN and Xbox
                status, body = _get(f"{FN_API}/v2/stats/br/v2?" + urllib.parse.urlencode(
                    {"name": name, "accountType": platform}), {"Authorization": key})
                out[platform] = False if status == 404 and "not exist" in _error_text(body) else (
                    True if status in (200, 403, 404) else None)
        except OSError:
            pass
    return out


# ---------------------------------------------------------------- shop / news / season
def _shop_entry(e):
    items = e.get("brItems") or []
    first = items[0] if items else {}
    bundle = e.get("bundle") or {}
    track = (e.get("tracks") or [{}])[0]
    car = (e.get("cars") or [{}])[0]
    inst = (e.get("instruments") or [{}])[0]
    kit = (e.get("legoKits") or [{}])[0]
    render = ((e.get("newDisplayAsset") or {}).get("renderImages") or [{}])[0].get("image")
    images = first.get("images") or {}
    if bundle:
        kind = "Bundle"
    elif first:
        kind = (first.get("type") or {}).get("displayValue") or "Item"
    elif track:
        kind = "Jam Track"
    elif car:
        kind = "Car"
    elif inst:
        kind = "Instrument"
    else:
        kind = "LEGO" if kit else "Item"
    colors = e.get("colors") or {}
    return {
        "name": bundle.get("name") or first.get("name") or track.get("title") or car.get("name")
                or inst.get("name") or kit.get("name") or e.get("devName", "Item"),
        "type": kind,
        "rarity": ((first.get("rarity") or car.get("rarity") or inst.get("rarity") or {}).get("value") or "common"),
        "image": render or bundle.get("image") or images.get("featured") or images.get("icon")
                 or track.get("albumArt") or ((car.get("images") or {}).get("large"))
                 or ((inst.get("images") or {}).get("large")) or "",
        "price": e.get("finalPrice", 0),
        "regular": e.get("regularPrice", 0),
        "section": ((e.get("layout") or {}).get("name") or "Other").strip(),
        "sectionRank": (e.get("layout") or {}).get("index", 999),
        "colors": [colors.get(k) for k in ("color1", "color2", "color3") if colors.get(k)],
        "outDate": e.get("outDate"),
        "count": len(items) or 1,
    }


def shop():
    def fetch():
        status, body = _get(f"{FN_API}/v2/shop")
        if status != 200:
            raise OSError(f"Item Shop unavailable (HTTP {status})")
        data = body.get("data") or {}
        entries = [_shop_entry(e) for e in data.get("entries") or []]
        return {"date": data.get("date"), "vbuckIcon": data.get("vbuckIcon"), "entries": entries}
    return _cached("shop", 600, fetch)


def news(key):
    def fetch():
        status, body = _get(f"{FN_API}/v2/news/br")
        motds = ((body.get("data") or {}).get("motds") or []) if status == 200 else []
        return [{"title": m.get("title"), "body": m.get("body"), "image": m.get("image") or m.get("tileImage")}
                for m in motds]
    out = {"news": _cached("news", 600, fetch), "season": None}
    if provider(key) == "api-fortnite.com":
        try:
            status, body = _cached("season", 3600, lambda: _get(f"{API_FN}/api/v1/season", {"x-api-key": key}))
            if status == 200:
                out["season"] = {"number": body.get("seasonNumber"), "start": body.get("seasonDateBegin"),
                                 "end": body.get("seasonDateEnd")}
        except OSError:
            pass
    return out


# ---------------------------------------------------------------- stats
MODES = ("overall", "solo", "duo", "squad")


def _empty_mode():
    return {"wins": 0, "kills": 0, "matches": 0, "minutes": 0, "top10": 0, "top25": 0}


def _finish(mode):
    m = dict(mode)
    deaths = max(1, m["matches"] - m["wins"])
    m["kd"] = round(m["kills"] / deaths, 2) if m["matches"] else 0
    m["winRate"] = round(m["wins"] / m["matches"] * 100, 2) if m["matches"] else 0
    return m


def stats(name, account_type, key):
    """Normalised BR stats: {name, level, modes: {overall/solo/duo/squad: {...}}} or {error}."""
    account_type = account_type if account_type in ("epic", "psn", "xbl") else "epic"
    site = provider(key)
    if not key:
        return {"error": NO_KEY}
    if not site:
        return {"error": BAD_KEY}
    if site == "fortnite-api.com":
        status, body = _get(f"{FN_API}/v2/stats/br/v2?" + urllib.parse.urlencode(
            {"name": name, "accountType": account_type}), {"Authorization": key})
        if status == 403:
            return {"error": f"{name} has made their stats private"}
        if status == 404:
            return {"error": "No player found with that name" if "not exist" in _error_text(body)
                    else f"{name} hasn't played any matches yet"}
        if status != 200:
            return {"error": f"Stats unavailable (HTTP {status})"}
        data = body.get("data") or {}
        all_ = (data.get("stats") or {}).get("all") or {}
        modes = {}
        for mode in MODES:
            s = all_.get(mode) or {}
            modes[mode] = _finish({"wins": s.get("wins", 0), "kills": s.get("kills", 0),
                                   "matches": s.get("matches", 0), "minutes": s.get("minutesPlayed", 0),
                                   "top10": s.get("top10", 0) or s.get("top5", 0) or s.get("top3", 0),
                                   "top25": s.get("top25", 0) or s.get("top12", 0) or s.get("top6", 0)})
        return {"name": (data.get("account") or {}).get("name", name),
                "level": (data.get("battlePass") or {}).get("level"), "modes": modes}

    # api-fortnite.com: name -> account id -> raw Epic stats, summed per mode
    path = ("/api/v1/account/displayName/" if account_type == "epic"
            else f"/api/v1/account/external/{account_type}/displayName/")
    status, acc = _get(API_FN + path + urllib.parse.quote(name), {"x-api-key": key})
    if status == 404:
        return {"error": "No player found with that name"}
    if status != 200:
        return {"error": f"Lookup failed (HTTP {status})"}
    acc = acc[0] if isinstance(acc, list) and acc else acc
    account_id = acc.get("id") or acc.get("accountId")
    if not account_id:
        return {"error": "Lookup returned no account id"}
    status, body = _get(f"{API_FN}/api/v2/stats/{account_id}", {"x-api-key": key})
    if status == 403:
        return {"error": f"{name} has made their stats private"}
    if status != 200:
        return {"error": f"Stats unavailable (HTTP {status})"}
    raw = body.get("stats", body) if isinstance(body, dict) else {}
    modes = {m: _empty_mode() for m in MODES}
    stat_map = {"placetop1": "wins", "kills": "kills", "matchesplayed": "matches", "minutesplayed": "minutes",
                "placetop10": "top10", "placetop5": "top10", "placetop3": "top10",
                "placetop25": "top25", "placetop12": "top25", "placetop6": "top25"}
    for k, v in raw.items():
        m = re.fullmatch(r"br_([a-z0-9]+)_[a-z]+_m0_playlist_(\w+)", k)
        if not m or m.group(1) not in stat_map or not isinstance(v, (int, float)):
            continue
        playlist = m.group(2)
        mode = "solo" if "solo" in playlist else "duo" if "duo" in playlist else (
            "squad" if "squad" in playlist or "trio" in playlist else None)
        for target in ("overall", mode):
            if target:
                modes[target][stat_map[m.group(1)]] += v
    # level needs a paid api-fortnite.com plan ("Insufficient plan" on free), so it isn't requested
    return {"name": acc.get("displayName", name), "level": None, "modes": {m: _finish(v) for m, v in modes.items()}}
