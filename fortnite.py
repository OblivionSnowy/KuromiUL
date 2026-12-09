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
        "inDate": e.get("inDate"),
        "thumb": images.get("smallIcon") or images.get("icon") or track.get("albumArt")
                 or ((car.get("images") or {}).get("small")) or ((inst.get("images") or {}).get("small")) or render or "",
        "count": len(items) or 1,
        "video": next((i.get("showcaseVideo") for i in items if i.get("showcaseVideo")), None),
        "big": render or images.get("featured") or images.get("icon") or bundle.get("image") or "",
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


# ---------------------------------------------------------------- cosmetics + shop history
def _history_stats(dates):
    days = sorted({d[:10] for d in dates if isinstance(d, str)})
    if not days:
        return {"times": 0, "first": None, "last": None, "avgGap": None, "recent": []}
    from datetime import date
    ds = [date.fromisoformat(d) for d in days]
    gaps = [(b - a).days for a, b in zip(ds, ds[1:]) if (b - a).days > 1]  # back-to-back days are one appearance
    return {"times": 1 + len(gaps), "first": days[0], "last": days[-1],
            "avgGap": round(sum(gaps) / len(gaps)) if gaps else None, "recent": days[-40:]}


PLATFORMS = {"PS4": "PlayStation", "PS5": "PlayStation", "PSPlus": "PlayStation Plus", "Sony": "PlayStation",
             "XboxHW": "Xbox", "Xbox": "Xbox", "XboxGamePass": "Xbox Game Pass", "Switch": "Nintendo Switch",
             "Nintendo": "Nintendo Switch", "Samsung": "Samsung", "Huawei": "Huawei", "Honor": "Honor",
             "Android": "Android", "iOS": "iOS", "Twitch": "Twitch Prime", "Amazon": "Prime Gaming"}


def item_source(tags, sold):
    """Where a cosmetic came from, from its Cosmetics.Source.* tags: {label, exclusive}."""
    src = [t[len("Cosmetics.Source."):] for t in tags or [] if t.startswith("Cosmetics.Source.")]
    joined = " ".join(src).lower()
    label, exclusive = "Unknown source", False
    plat = next((t.split(".", 1)[1] for t in src if t.startswith("Platform.")), None)
    season = re.search(r"season(\d+)", joined)
    if plat:
        label, exclusive = f"{PLATFORMS.get(plat, plat)} exclusive", True
    elif "battlepass" in joined:
        label, exclusive = "Battle Pass" + (f" · Season {season.group(1)}" if season else ""), True
    elif "seasonshop" in joined:
        label, exclusive = "Season Shop" + (f" · Season {season.group(1)}" if season else ""), True
    elif "crew" in joined or "subscription" in joined:
        label, exclusive = "Fortnite Crew", True
    elif any(k in joined for k in ("starterpack", "starter", "rmt", "founder")):
        label, exclusive = "Real-money pack", True
    elif any(k in joined for k in ("event", "quest", "challenge", "reward", "tournament", "competitive")):
        label, exclusive = "Event / quest reward", True
    elif "promo" in joined:
        label, exclusive = "Promo exclusive", True
    elif "itemshop" in joined:
        label = "Item Shop"
    if sold:  # it really has been sold in the Item Shop, whatever it started as
        exclusive = False
        if label == "Unknown source":
            label = "Item Shop"
    return {"label": label, "exclusive": exclusive}


def cosmetics(query):
    """Search every Battle Royale cosmetic by name, with its Item Shop history."""
    query = query.strip()[:40]
    if len(query) < 2:
        return {"items": []}

    def fetch():
        status, body = _get(f"{FN_API}/v2/cosmetics/br/search/all?" + urllib.parse.urlencode(
            {"name": query, "matchMethod": "contains", "language": "en", "responseFlags": 6}))
        if status == 404:
            return {"items": []}
        if status != 200:
            raise OSError(f"Cosmetics unavailable (HTTP {status})")
        items = []
        for c in (body.get("data") or [])[:80]:
            images = c.get("images") or {}
            items.append({
                "id": c.get("id"), "name": c.get("name", ""), "description": c.get("description", ""),
                "type": (c.get("type") or {}).get("displayValue", ""),
                "rarity": (c.get("rarity") or {}).get("value", "common"),
                "rarityName": (c.get("rarity") or {}).get("displayValue", ""),
                "series": (c.get("series") or {}).get("value"),
                "set": (c.get("set") or {}).get("value"),
                "intro": (c.get("introduction") or {}).get("text"),
                "image": images.get("icon") or images.get("smallIcon") or "",
                "big": images.get("featured") or images.get("icon") or "",
                "added": c.get("added"),
                "history": _history_stats(c.get("shopHistory") or []),
                "source": item_source(c.get("gameplayTags"), bool(c.get("shopHistory"))),
                "video": c.get("showcaseVideo"),
            })
        # exact name first, then names starting with the search, then the rest; newest shop appearance first within each
        q = query.lower()
        items.sort(key=lambda x: x["history"]["last"] or "", reverse=True)
        items.sort(key=lambda x: 0 if x["name"].lower() == q else 1 if x["name"].lower().startswith(q) else 2)
        return {"items": items}
    return _cached("cos3:" + query.lower(), 600, fetch)


# ---------------------------------------------------------------- server status + game version
def server_status():
    """Epic's public status page: overall state plus the Fortnite parts."""
    def fetch():
        status, body = _get("https://status.epicgames.com/api/v2/summary.json")
        if status != 200:
            raise OSError(f"Status page unavailable (HTTP {status})")
        parts = [{"name": c.get("name"), "status": c.get("status")} for c in body.get("components", [])
                 if "fortnite" in str(c.get("name", "")).lower()]
        fn = next((p for p in parts if p["name"] == "Fortnite"), parts[0] if parts else {"status": "unknown"})
        incidents = [{"name": i.get("name"), "status": i.get("status"), "impact": i.get("impact")}
                     for i in body.get("incidents", []) if "fortnite" in json.dumps(i).lower()][:3]
        return {"fortnite": fn.get("status", "unknown"), "parts": parts, "incidents": incidents,
                "summary": (body.get("status") or {}).get("description", "")}
    return _cached("status", 60, fetch)


def game_version():
    """Current Fortnite build from fortnite-api.com (no key), e.g. 43.11."""
    def fetch():
        status, body = _get(f"{FN_API}/v2/aes")
        build = ((body.get("data") or {}).get("build") or "") if status == 200 else ""
        m = re.search(r"Release-(\d+\.\d+)", build)
        return {"build": build, "version": m.group(1) if m else None}
    return _cached("version", 600, fetch)


# ---------------------------------------------------------------- random loadout
LOADOUT_SLOTS = {"outfit": "Outfit", "backpack": "Back Bling", "pickaxe": "Pickaxe", "glider": "Glider", "emote": "Emote"}


def _slot_items(slot):
    """Every cosmetic of one type (name, rarity, icon), cached for a day."""
    def fetch():
        status, body = _get(f"{FN_API}/v2/cosmetics/br/search/all?" + urllib.parse.urlencode({"type": slot, "language": "en"}))
        if status != 200:
            raise OSError(f"Cosmetics unavailable (HTTP {status})")
        out = []
        for c in body.get("data") or []:
            img = (c.get("images") or {}).get("icon") or (c.get("images") or {}).get("smallIcon")
            if c.get("name") and img and not str(c.get("name")).startswith("TBD"):
                out.append({"name": c["name"], "rarity": (c.get("rarity") or {}).get("value", "common"), "image": img,
                            "set": (c.get("set") or {}).get("value")})
        return out
    return _cached("slot:" + slot, 86400, fetch)


def random_loadout(slots=None):
    import random
    picks = {}
    for slot in (slots or LOADOUT_SLOTS):
        if slot in LOADOUT_SLOTS:
            items = _slot_items(slot)
            if items:
                picks[slot] = {**random.choice(items), "type": LOADOUT_SLOTS[slot]}
    return picks


# ---------------------------------------------------------------- new cosmetics, map
def new_cosmetics():
    """Cosmetics added in the latest game update (fortnite-api.com, no key)."""
    def fetch():
        status, body = _get(f"{FN_API}/v2/cosmetics/new?language=en")
        if status != 200:
            raise OSError(f"New cosmetics unavailable (HTTP {status})")
        d = body.get("data") or {}
        groups = d.get("items") or {}
        out = []
        for c in groups.get("br") or []:
            img = (c.get("images") or {})
            if c.get("name") and not str(c["name"]).startswith("TBD"):
                out.append({"name": c["name"], "type": (c.get("type") or {}).get("displayValue", "Item"),
                            "rarity": (c.get("rarity") or {}).get("value", "common"),
                            "image": img.get("icon") or img.get("smallIcon") or "", "thumb": img.get("smallIcon") or img.get("icon") or "",
                            "set": (c.get("set") or {}).get("value") or ""})
        for c in groups.get("tracks") or []:
            out.append({"name": c.get("title", "Track"), "type": "Jam Track", "rarity": "common",
                        "image": c.get("albumArt") or "", "thumb": c.get("albumArt") or "", "set": c.get("artist") or ""})
        for key, label in (("instruments", "Instrument"), ("cars", "Car")):
            for c in groups.get(key) or []:
                img = c.get("images") or {}
                out.append({"name": c.get("name", label), "type": label, "rarity": (c.get("rarity") or {}).get("value", "common"),
                            "image": img.get("large") or img.get("small") or "", "thumb": img.get("small") or "", "set": ""})
        m = re.search(r"Release-(\d+\.\d+)", d.get("build") or "")
        return {"date": d.get("date"), "build": d.get("build") or "", "version": m.group(1) if m else None, "items": out}
    return _cached("newcos", 1800, fetch)


def island_map():
    """Current Battle Royale map images and named locations."""
    def fetch():
        status, body = _get(f"{FN_API}/v1/map?language=en")
        if status != 200:
            raise OSError(f"Map unavailable (HTTP {status})")
        d = body.get("data") or {}
        names = sorted({p["name"] for p in d.get("pois") or [] if p.get("name")})
        return {"images": d.get("images") or {}, "pois": names}
    return _cached("map", 3600, fetch)


# ---------------------------------------------------------------- player stats
STAT_MODES = (("solo", "Solo"), ("duo", "Duos"), ("trio", "Trios"), ("squad", "Squads"))
STAT_FIELDS = {"matchesplayed": "matches", "kills": "kills", "placetop1": "wins", "minutesplayed": "minutes"}


def _blank():
    return {"matches": 0, "kills": 0, "wins": 0, "minutes": 0}


def _finish(name, overall, modes, level=None):
    for m in (overall, *modes.values()):
        m["kd"] = round(m["kills"] / max(1, m["matches"] - m["wins"]), 2)
        m["winRate"] = round(m["wins"] / m["matches"] * 100, 1) if m["matches"] else 0
    return {"name": name, "level": level, "overall": overall,
            "modes": {label: modes[label] for _, label in STAT_MODES if modes[label]["matches"]}}


def _sum_raw(raw):
    """Epic's raw counters (br_<stat>_<input>_m0_playlist_<playlist>) -> totals overall and per mode."""
    overall, modes = _blank(), {label: _blank() for _, label in STAT_MODES}
    for k, v in raw.items():
        m = re.fullmatch(r"br_([a-z0-9]+)_[a-z]+_m0_playlist_(.+)", k)
        if not m or m.group(1) not in STAT_FIELDS or not isinstance(v, (int, float)):
            continue
        playlist = m.group(2)
        if any(x in playlist for x in ("creative", "playground", "battlelab")):  # not real matches
            continue
        field = STAT_FIELDS[m.group(1)]
        overall[field] += v
        mode = next((label for key, label in STAT_MODES if key in playlist), None)
        if mode:
            modes[mode][field] += v
    return overall, modes


def player_stats(name, key):
    """Battle Royale wins, K/D, kills and matches for an Epic name, overall and per mode."""
    if not key:
        return {"error": NO_KEY}
    name = name.strip()[:32]
    if not name:
        return {"error": "Type an Epic name"}

    def fetch():
        site = provider(key)
        if site == "api-fortnite.com":
            status, acc = _get(f"{API_FN}/api/v1/account/displayName/" + urllib.parse.quote(name), {"x-api-key": key})
            if status == 404:
                return {"error": "No Epic account uses this name"}
            if status != 200 or not acc.get("id"):
                return {"error": f"Fortnite API error {status}"}
            shown = acc.get("displayName", name)
            status, body = _get(f"{API_FN}/api/v2/stats/{acc['id']}", {"x-api-key": key})
            if status in (403, 404):
                return {"error": f"{shown} has private stats or hasn't played"}
            if status != 200:
                return {"error": f"Fortnite API error {status}"}
            return _finish(shown, *_sum_raw(body.get("stats") or {}))
        if site == "fortnite-api.com":
            status, body = _get(f"{FN_API}/v2/stats/br/v2?" + urllib.parse.urlencode({"name": name}), {"Authorization": key})
            if status == 404:
                return {"error": "No Epic account uses this name" if "not exist" in _error_text(body)
                        else f"{name} hasn't played Battle Royale"}
            if status == 403:
                return {"error": f"{name} has private stats"}
            if status != 200:
                return {"error": f"Fortnite API error {status}"}
            d = body.get("data") or {}
            every = (d.get("stats") or {}).get("all") or {}

            def pick(o):
                o = o or {}
                return {"matches": o.get("matches", 0), "kills": o.get("kills", 0), "wins": o.get("wins", 0),
                        "minutes": o.get("minutesPlayed", 0)}
            modes = {label: pick(every.get(k)) for k, label in STAT_MODES}
            return _finish((d.get("account") or {}).get("name", name), pick(every.get("overall")), modes,
                           (d.get("battlePass") or {}).get("level"))
        return {"error": BAD_KEY}
    return _cached("stats:" + name.lower(), 120, fetch)
