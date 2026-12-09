"""Extra lookups for VLK Username Logger: GitHub and Steam name checks, Roblox profiles."""
import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError

UA = {"User-Agent": "Mozilla/5.0 VLKUsernameLogger/2.0"}


def _open(url, data=None, timeout=12):
    """-> (status, body bytes). Network errors raise OSError."""
    headers = dict(UA)
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except HTTPError as e:
        return e.code, e.read()


def _json(url, data=None):
    status, body = _open(url, data)
    if status != 200:
        raise OSError(f"HTTP {status}")
    return json.loads(body)


# ---------------------------------------------------------------- GitHub / Steam names
def github_valid(name):
    """1-39 chars, letters/digits and single hyphens, not at either end."""
    return bool(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}", name))


def steam_valid(name):
    """Steam custom URL: 3-32 chars, letters, digits, underscore, hyphen."""
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{3,32}", name))


def check_github(name):
    # the profile page 404s when no user or organisation has the name
    try:
        status, _ = _open("https://github.com/" + urllib.parse.quote(name))
    except OSError as e:
        return None, str(e)
    if status == 404:
        return 0, "No GitHub user or organisation has this name"
    if status == 200:
        return 1, "Username is already in use"
    if status == 429:
        return None, "GitHub is rate limiting, slowing down"
    return None, f"GitHub answered HTTP {status}"


def check_steam(name):
    # the XML profile view says "could not be found" when the custom URL is unused
    try:
        status, body = _open(f"https://steamcommunity.com/id/{urllib.parse.quote(name)}/?xml=1")
    except OSError as e:
        return None, str(e)
    text = body.decode("utf-8", "replace")
    if status == 429:
        return None, "Steam is rate limiting, slowing down"
    if status != 200:
        return None, f"Steam answered HTTP {status}"
    if "could not be found" in text:
        return 0, "No Steam profile uses this custom URL"
    if "<steamID64>" in text:
        return 1, "Custom URL is already in use"
    return None, "Steam gave an unexpected answer"


# ---------------------------------------------------------------- Discord / Snapchat names
def discord_valid(name):
    """2-32 chars, letters (stored lowercase), digits, underscore, period; no '..'."""
    return bool(re.fullmatch(r"[A-Za-z0-9_.]{2,32}", name)) and ".." not in name


def snapchat_valid(name):
    """3-15 chars, starts with a letter, ends with a letter/digit, at most one of - _ ."""
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{1,13}[A-Za-z0-9]", name)) and sum(name.count(c) for c in "-_.") <= 1


def check_discord(name):
    # the same check Discord's sign-up page runs while you type a username
    try:
        status, body = _open("https://discord.com/api/v9/unique-username/username-attempt-unauthed",
                             {"username": name.lower()})
    except OSError as e:
        return None, str(e)
    if status == 429:
        return None, "Discord is rate limiting, slowing down"
    try:
        info = json.loads(body)
    except ValueError:
        info = {}
    if status == 400:  # e.g. names containing "discord" are blocked
        errs = (info.get("errors", {}).get("username", {}).get("_errors") or [{}])
        return 2, errs[0].get("message", "Discord doesn't allow this name")
    if status != 200 or "taken" not in info:
        return None, f"Discord answered HTTP {status}"
    return (1, "Username is already in use") if info["taken"] else (0, "Discord says this username is free")


def invite_valid(code):
    """Invite / vanity URL code: 2-32 letters, digits, hyphens."""
    return bool(re.fullmatch(r"[A-Za-z0-9-]{2,32}", code))


def invite_info(code):
    """{"taken": bool, "guild": {...}} for discord.gg/<code>, or {"error": ...}."""
    if not invite_valid(code):
        return {"error": "Invite codes are 2-32 letters, numbers or hyphens"}
    status, body = _open(f"https://discord.com/api/v9/invites/{urllib.parse.quote(code)}?with_counts=true")
    if status == 404:
        return {"taken": False}
    if status == 429:
        return {"error": "Discord is rate limiting, slowing down"}
    if status != 200:
        return {"error": f"Discord answered HTTP {status}"}
    d = json.loads(body)
    g = d.get("guild") or {}
    cdn = "https://cdn.discordapp.com"
    icon = f"{cdn}/icons/{g['id']}/{g['icon']}.png?size=128" if g.get("id") and g.get("icon") else ""
    banner = f"{cdn}/banners/{g['id']}/{g['banner']}.png?size=600" if g.get("id") and g.get("banner") else ""
    return {"taken": True, "guild": {
        "name": g.get("name", "a server"), "icon": icon, "banner": banner,
        "description": g.get("description") or "",
        "members": d.get("approximate_member_count"), "online": d.get("approximate_presence_count"),
        "boosts": g.get("premium_subscription_count"), "tier": g.get("premium_tier"),
        "vanity": g.get("vanity_url_code") or "", "verification": g.get("verification_level"),
        "features": sorted(GUILD_FEATURES[f] for f in g.get("features") or [] if f in GUILD_FEATURES),
        "channel": (d.get("channel") or {}).get("name", ""),
        "expires": d.get("expires_at")}}


# the invite features worth showing, in plain words
GUILD_FEATURES = {"VERIFIED": "Verified", "PARTNERED": "Partnered", "COMMUNITY": "Community",
                  "DISCOVERABLE": "In Server Discovery", "VANITY_URL": "Custom invite link",
                  "ANIMATED_ICON": "Animated icon", "BANNER": "Banner", "ROLE_ICONS": "Role icons",
                  "MEMBER_VERIFICATION_GATE_ENABLED": "Rules screening", "WELCOME_SCREEN_ENABLED": "Welcome screen"}


def check_invite(code):
    try:
        r = invite_info(code)
    except (OSError, ValueError) as e:
        return None, str(e)
    if "error" in r:
        return None, r["error"]
    return (1, f"Used by {r['guild']['name']}") if r["taken"] else (0, "No server uses this invite link")


def rgroup_valid(name):
    """2-50 chars: letters, digits, single spaces and _ ' . & -, no space at either end."""
    return bool(re.fullmatch(r"[A-Za-z0-9_'.&-]+( [A-Za-z0-9_'.&-]+)*", name)) and 2 <= len(name) <= 50


def check_rgroup(name):
    # shortcut: locked or deleted groups don't show in the lookup, so a "free" name can still be refused on create
    try:
        r = check_group(name)
    except (OSError, ValueError) as e:
        return None, "Roblox is rate limiting, slowing down" if "429" in str(e) else str(e)
    if "error" in r:
        return None, r["error"]
    g = r.get("group")
    return (1, f"{g['name']} · {g['members']:,} members") if r["taken"] else (0, "No Roblox group uses this name")


def minecraft_valid(name):
    """Java Edition: 3-16 letters, digits, underscore."""
    return bool(re.fullmatch(r"[A-Za-z0-9_]{3,16}", name))


def check_minecraft(name):
    # Mojang's own profile lookup: 404 when no Java account has the name
    try:
        status, _ = _open("https://api.mojang.com/users/profiles/minecraft/" + urllib.parse.quote(name))
    except OSError as e:
        return None, str(e)
    if status == 200:
        return 1, "Username is already in use"
    if status in (204, 404):
        return 0, "No Minecraft Java account has this name"
    if status == 429:
        return None, "Mojang is rate limiting, slowing down"
    return None, f"Mojang answered HTTP {status}"


def check_snapchat(name):
    # shortcut: only public profiles have a page, so a private account's name looks free here;
    # Snapchat's real availability check needs its sign-up session
    try:
        status, _ = _open("https://www.snapchat.com/add/" + urllib.parse.quote(name.lower()))
    except OSError as e:
        return None, str(e)
    if status == 200:
        return 1, "Username is already in use"
    if status == 404:
        return 0, "No public Snapchat profile. Private accounts can still own it, so confirm in the Snapchat app"
    if status == 429:
        return None, "Snapchat is rate limiting, slowing down"
    return None, f"Snapchat answered HTTP {status}"


# ---------------------------------------------------------------- Roblox profile
def roblox_profile(name):
    """Everything public about a Roblox user, or {"error": ...}."""
    found = _json("https://users.roblox.com/v1/usernames/users",
                  {"usernames": [name], "excludeBannedUsers": False}).get("data", [])
    if not found:
        return {"error": "No Roblox player has that username"}
    uid = found[0]["id"]

    def safe(fn):
        try:
            return fn()
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            return None

    jobs = {
        "user": lambda: _json(f"https://users.roblox.com/v1/users/{uid}"),
        "avatar": lambda: _json(f"https://thumbnails.roblox.com/v1/users/avatar?userIds={uid}&size=420x420&format=Png")["data"][0]["imageUrl"],
        "headshot": lambda: _json(f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={uid}&size=150x150&format=Png")["data"][0]["imageUrl"],
        "friends": lambda: _json(f"https://friends.roblox.com/v1/users/{uid}/friends/count")["count"],
        "followers": lambda: _json(f"https://friends.roblox.com/v1/users/{uid}/followers/count")["count"],
        "following": lambda: _json(f"https://friends.roblox.com/v1/users/{uid}/followings/count")["count"],
        "groups": lambda: _json(f"https://groups.roblox.com/v2/users/{uid}/groups/roles")["data"],
        "badges": lambda: _json(f"https://badges.roblox.com/v1/users/{uid}/badges?limit=10&sortOrder=Desc")["data"],
        "presence": lambda: _json("https://presence.roblox.com/v1/presence/users", {"userIds": [uid]})["userPresences"][0],
        "history": lambda: [x["name"] for x in _json(
            f"https://users.roblox.com/v1/users/{uid}/username-history?limit=10&sortOrder=Desc")["data"]],
    }
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {k: pool.submit(safe, fn) for k, fn in jobs.items()}
        r = {k: f.result() for k, f in futures.items()}

    user = r["user"] or {}
    groups = sorted(r["groups"] or [], key=lambda g: g.get("group", {}).get("memberCount", 0), reverse=True)[:12]
    icons = {}
    if groups:
        ids = ",".join(str(g["group"]["id"]) for g in groups)
        icons = {d["targetId"]: d.get("imageUrl") for d in (safe(lambda: _json(
            f"https://thumbnails.roblox.com/v1/groups/icons?groupIds={ids}&size=150x150&format=Png")["data"]) or [])}
    badges = r["badges"] or []
    badge_icons = {}
    if badges:
        ids = ",".join(str(b["id"]) for b in badges)
        badge_icons = {d["targetId"]: d.get("imageUrl") for d in (safe(lambda: _json(
            f"https://thumbnails.roblox.com/v1/badges/icons?badgeIds={ids}&size=150x150&format=Png")["data"]) or [])}
    presence = r["presence"] or {}
    return {
        "id": uid,
        "name": user.get("name", found[0].get("name", name)),
        "displayName": user.get("displayName", found[0].get("displayName", name)),
        "description": user.get("description", ""),
        "created": user.get("created"),
        "banned": user.get("isBanned", False),
        "verified": user.get("hasVerifiedBadge", False),
        "avatar": r["avatar"], "headshot": r["headshot"],
        "friends": r["friends"], "followers": r["followers"], "following": r["following"],
        "presence": {0: "Offline", 1: "Online", 2: "In a game", 3: "In Studio"}.get(presence.get("userPresenceType"), "Unknown"),
        "lastLocation": presence.get("lastLocation") or "",
        "groups": [{"id": g["group"]["id"], "name": g["group"]["name"], "members": g["group"].get("memberCount", 0),
                    "role": g.get("role", {}).get("name", ""), "icon": icons.get(g["group"]["id"])} for g in groups],
        "badges": [{"name": b.get("name", ""), "icon": badge_icons.get(b["id"])} for b in badges],
        "history": r["history"],
    }


# ---------------------------------------------------------------- Roblox limited prices
def _asset_icons(ids):
    if not ids:
        return {}
    data = _json("https://thumbnails.roblox.com/v1/assets?" + urllib.parse.urlencode(
        {"assetIds": ",".join(map(str, ids)), "size": "150x150", "format": "Png"})).get("data", [])
    return {d["targetId"]: d.get("imageUrl") for d in data}


def search_limiteds(keyword):
    """Limited / collectible items matching a search, with their lowest resale price."""
    keyword = keyword.strip()[:50]
    if len(keyword) < 2:
        return {"error": "Type at least 2 letters"}
    found = _json("https://catalog.roblox.com/v2/search/items/details?" + urllib.parse.urlencode(
        {"keyword": keyword, "salesTypeFilter": 2, "limit": 30})).get("data", [])
    # Roblox's own limiteds first, then UGC limiteds
    items = sorted((i for i in found if i.get("itemType") == "Asset"), key=lambda i: i.get("creatorTargetId") != 1)
    try:
        icons = _asset_icons([i["id"] for i in items])
    except (OSError, ValueError):
        icons = {}
    out = [{"id": i["id"], "name": str(i.get("name", "")).strip(), "creator": i.get("creatorName", ""),
            "roblox": i.get("creatorTargetId") == 1, "lowest": i.get("lowestResalePrice") or i.get("lowestPrice"),
            "price": i.get("price"), "image": icons.get(i["id"]), "roli": roli_info(i["id"])} for i in items]
    # the catalog search hardly finds classic limiteds, so add Rolimons' matches first (price loads when tracked)
    try:
        classics = roli_search(keyword).get("items", [])[:6]
    except (OSError, ValueError):
        classics = []
    seen = {i["id"] for i in out}
    return {"items": [{"id": c["id"], "name": c["name"], "creator": "Roblox", "roblox": True, "lowest": None,
                       "price": None, "image": c["image"], "roli": c} for c in classics if c["id"] not in seen] + out}


def limited_price(asset_id):
    """Current lowest resale price and recent average price (RAP) of one limited."""
    asset_id = int(asset_id)
    d = _json(f"https://economy.roblox.com/v2/assets/{asset_id}/details")
    c = d.get("CollectiblesItemDetails") or {}
    try:
        rap = _json(f"https://economy.roblox.com/v1/assets/{asset_id}/resale-data").get("recentAveragePrice")
    except (OSError, ValueError):
        rap = None
    try:
        image = _asset_icons([asset_id]).get(asset_id)
    except (OSError, ValueError):
        image = None
    return {"id": asset_id, "name": d.get("Name", ""), "lowest": c.get("CollectibleLowestResalePrice"),
            "stock": c.get("TotalQuantity"), "rap": rap, "image": image, "roli": roli_info(asset_id)}


# ---------------------------------------------------------------- Rolimons values
ROLI_DEMAND = ("Terrible", "Low", "Normal", "High", "Amazing")
ROLI_TREND = ("Lowering", "Unstable", "Stable", "Raising", "Fluctuating")
_roli = {"t": 0, "items": {}}


def rolimons():
    """Rolimons' table of classic limiteds {asset id: row}, refreshed every 10 minutes."""
    if time.time() - _roli["t"] > 600:
        d = _json("https://api.rolimons.com/items/v2/itemdetails")
        _roli.update(t=time.time(), items={int(k): v for k, v in d.get("items", {}).items()})
    return _roli["items"]


def _roli_row(asset_id, v):
    # row: name, acronym, rap, value, default value, demand, trend, projected, hyped, rare (-1 = none)
    name, acronym, rap, value, worth, demand, trend, projected, hyped, rare = v[:10]
    return {"id": asset_id, "name": name, "acronym": acronym, "rap": rap if rap > 0 else None,
            "value": value if value > 0 else None, "worth": max(worth, 0),
            "demand": ROLI_DEMAND[demand] if 0 <= demand < 5 else None,
            "trend": ROLI_TREND[trend] if 0 <= trend < 5 else None,
            "projected": projected == 1, "hyped": hyped == 1, "rare": rare == 1}


def roli_info(asset_id):
    """Rolimons value/demand/trend for one item, or None when Rolimons doesn't list it (UGC)."""
    try:
        v = rolimons().get(int(asset_id))
    except (OSError, ValueError):
        return None
    return _roli_row(int(asset_id), v) if v else None


def roli_search(q):
    """Classic limiteds by acronym or name, for the trade calculator."""
    q = q.strip().lower()[:50]
    if len(q) < 2:
        return {"error": "Type at least 2 letters"}
    rows = [(k, v) for k, v in rolimons().items() if q == str(v[1]).lower() or q in str(v[0]).lower()]
    # exact acronym first, then the most valuable
    rows.sort(key=lambda r: (q != str(r[1][1]).lower(), -max(r[1][4], 0)))
    items = [_roli_row(k, v) for k, v in rows[:8]]
    try:
        icons = _asset_icons([i["id"] for i in items])
    except (OSError, ValueError):
        icons = {}
    return {"items": [{**i, "image": icons.get(i["id"])} for i in items]}


def inventory_value(user_id):
    """A player's limiteds valued with Rolimons (average sale price when Rolimons has no value)."""
    user_id = int(user_id)
    items, cursor = [], ""
    for _ in range(20):  # shortcut: stops at 2,000 limiteds, raise it for huge collectors
        status, body = _open(f"https://inventory.roblox.com/v1/users/{user_id}/assets/collectibles?"
                             + urllib.parse.urlencode({"limit": 100, "sortOrder": "Asc", "cursor": cursor}))
        if status == 403:
            return {"error": "This player's inventory is private"}
        if status != 200:
            raise OSError(f"HTTP {status}")
        d = json.loads(body)
        items += d.get("data", [])
        cursor = d.get("nextPageCursor")
        if not cursor:
            break
    try:
        table = rolimons()
    except (OSError, ValueError):
        table = {}
    rows = []
    for i in items:
        info = _roli_row(i["assetId"], table[i["assetId"]]) if i.get("assetId") in table else {}
        rap = i.get("recentAveragePrice") or 0
        rows.append({"id": i["assetId"], "name": i.get("name", ""), "serial": i.get("serialNumber"), "rap": rap,
                     "worth": info.get("value") or info.get("worth") or rap, "demand": info.get("demand"),
                     "projected": info.get("projected", False)})
    rows.sort(key=lambda r: -r["worth"])
    top = rows[:10]
    try:
        icons = _asset_icons(list({r["id"] for r in top}))
    except (OSError, ValueError):
        icons = {}
    return {"count": len(rows), "capped": bool(cursor), "value": sum(r["worth"] for r in rows), "rap": sum(r["rap"] for r in rows),
            "top": [{**r, "image": icons.get(r["id"])} for r in top]}


def avatar_items(user_id):
    """Everything a player is wearing, with price, sale and limited info for each item."""
    user_id = int(user_id)
    assets = _json(f"https://avatar.roblox.com/v1/users/{user_id}/avatar").get("assets", [])

    def details(a):
        try:
            d = _json(f"https://economy.roblox.com/v2/assets/{a['id']}/details")
        except (OSError, ValueError):
            d = {}
        c = d.get("CollectiblesItemDetails") or {}
        return {"id": a["id"], "name": a.get("name", ""), "type": (a.get("assetType") or {}).get("name", ""),
                "price": d.get("PriceInRobux"), "forSale": bool(d.get("IsForSale")),
                "limited": bool(d.get("IsLimited") or d.get("IsLimitedUnique") or c.get("IsLimited")),
                "lowest": c.get("CollectibleLowestResalePrice"), "creator": (d.get("Creator") or {}).get("Name", "")}

    with ThreadPoolExecutor(max_workers=8) as pool:
        items = list(pool.map(details, assets[:40]))
    try:
        icons = _asset_icons([i["id"] for i in items])
    except (OSError, ValueError):
        icons = {}
    for i in items:
        i["image"] = icons.get(i["id"])
    return {"items": items}


def new_limiteds():
    """Newest UGC limited (collectible) accessories in the catalog, newest first."""
    found = _json("https://catalog.roblox.com/v2/search/items/details?" + urllib.parse.urlencode(
        {"salesTypeFilter": 2, "SortType": 3, "Category": 1, "limit": 30})).get("data", [])
    items = sorted((i for i in found if i.get("itemType") == "Asset"),
                   key=lambda i: i.get("itemCreatedUtc") or "", reverse=True)
    try:
        icons = _asset_icons([i["id"] for i in items])
    except (OSError, ValueError):
        icons = {}
    return {"items": [{"id": i["id"], "name": str(i.get("name", "")).strip(), "creator": i.get("creatorName", ""),
                       "price": i.get("price"), "left": i.get("unitsAvailableForConsumption"),
                       "total": i.get("totalQuantity"), "created": i.get("itemCreatedUtc"),
                       "image": icons.get(i["id"])} for i in items]}


# ---------------------------------------------------------------- Roblox group names
def check_group(name):
    """Is a Roblox group (community) name taken? Exact match, ignoring case."""
    name = name.strip()
    if not 2 <= len(name) <= 50:
        return {"error": "Group names are 2 to 50 characters"}
    found = _json("https://groups.roblox.com/v1/groups/search/lookup?" + urllib.parse.urlencode({"groupName": name}))
    for g in found.get("data", []):
        if g.get("name", "").strip().lower() == name.lower():
            return {"taken": True, "group": {"id": g["id"], "name": g["name"], "members": g.get("memberCount", 0),
                                              "verified": g.get("hasVerifiedBadge", False)}}
    return {"taken": False}


# ---------------------------------------------------------------- Roblox group lookup
def group_info(q):
    """A Roblox group by name, ID or link: owner, members, created, shout, games."""
    q = q.strip()[:120]
    m = re.search(r"(?:groups|communities)/(\d+)", q)
    gid = m.group(1) if m else (q if q.isdigit() else None)
    if not gid:
        found = check_group(q)
        if "error" in found:
            return found
        if not found["taken"]:
            return {"error": "No Roblox group has that exact name"}
        gid = found["group"]["id"]
    gid = int(gid)
    status, body = _open(f"https://groups.roblox.com/v1/groups/{gid}")
    if status in (400, 404):
        return {"error": "No Roblox group has that ID"}
    if status != 200:
        raise OSError(f"HTTP {status}")
    g = json.loads(body)

    def safe(fn):
        try:
            return fn()
        except (OSError, ValueError, KeyError, IndexError):
            return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        created = pool.submit(safe, lambda: _json(f"https://groups.roblox.com/v2/groups?groupIds={gid}")["data"][0]["created"])
        icon = pool.submit(safe, lambda: _json(
            f"https://thumbnails.roblox.com/v1/groups/icons?groupIds={gid}&size=150x150&format=Png")["data"][0]["imageUrl"])
        games = pool.submit(safe, lambda: _json(
            f"https://games.roblox.com/v2/groups/{gid}/games?accessFilter=Public&limit=10&sortOrder=Desc")["data"])
    owner, shout = g.get("owner") or {}, g.get("shout") or {}
    return {"id": gid, "name": g.get("name", ""), "description": g.get("description", ""),
            "members": g.get("memberCount", 0), "verified": g.get("hasVerifiedBadge", False),
            "publicEntry": g.get("publicEntryAllowed", False), "created": created.result(), "icon": icon.result(),
            "owner": {"id": owner.get("userId"), "name": owner.get("username"), "displayName": owner.get("displayName")} if owner else None,
            "shout": {"body": shout.get("body", ""), "by": (shout.get("poster") or {}).get("username", ""),
                      "updated": shout.get("updated")} if shout.get("body") else None,
            "games": sorted(({"name": x.get("name", ""), "visits": x.get("placeVisits", 0),
                              "place": (x.get("rootPlace") or {}).get("id")} for x in games.result() or []),
                            key=lambda x: -x["visits"])}


# ---------------------------------------------------------------- Roblox badge check
def badge_check(user_id, q):
    """Which badges from a game (or one badge) a player owns. q: game link, badge link or ID."""
    user_id, q = int(user_id), q.strip()[:200]
    m_badge = re.search(r"badges/(\d+)", q)
    m_game = re.search(r"games/(\d+)", q)
    badge_ids, game = [], ""
    if m_badge or (q.isdigit() and not m_game):
        bid = int(m_badge.group(1) if m_badge else q)
        status, body = _open(f"https://badges.roblox.com/v1/badges/{bid}")
        if status == 200:
            b = json.loads(body)
            badge_ids, game = [(bid, b.get("displayName") or b.get("name", ""))], (b.get("awardingUniverse") or {}).get("name", "")
        elif m_badge:
            return {"error": "No badge has that ID"}
    if not badge_ids:  # a game: every badge it has
        place = m_game.group(1) if m_game else q
        if not place.isdigit():
            return {"error": "Paste a game or badge link, or an ID"}
        status, body = _open(f"https://apis.roblox.com/universes/v1/places/{place}/universe")
        uni = json.loads(body).get("universeId") if status == 200 else None
        if not uni:
            return {"error": "No game or badge has that ID"}
        try:
            game = _json(f"https://games.roblox.com/v1/games?universeIds={uni}")["data"][0]["name"]
        except (OSError, ValueError, KeyError, IndexError):
            game = ""
        cursor = ""
        for _ in range(3):  # shortcut: first 300 badges only, games rarely have more
            d = _json(f"https://badges.roblox.com/v1/universes/{uni}/badges?" + urllib.parse.urlencode(
                {"limit": 100, "sortOrder": "Asc", "cursor": cursor}))
            badge_ids += [(b["id"], b.get("displayName") or b.get("name", "")) for b in d.get("data", [])]
            cursor = d.get("nextPageCursor")
            if not cursor:
                break
        if not badge_ids:
            return {"error": f"{game or 'That game'} has no badges"}

    def owned(bid):
        status, body = _open(f"https://inventory.roblox.com/v1/users/{user_id}/items/2/{bid}/is-owned")
        if status == 403:
            raise PermissionError
        return body.strip() == b"true" if status == 200 else None
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            have = list(pool.map(owned, [b for b, _ in badge_ids]))
    except PermissionError:
        return {"error": "This player's inventory is private, so their badges can't be checked"}
    icons = {}
    for i in range(0, len(badge_ids), 100):
        try:
            icons.update({d["targetId"]: d.get("imageUrl") for d in _json(
                "https://thumbnails.roblox.com/v1/badges/icons?" + urllib.parse.urlencode(
                    {"badgeIds": ",".join(str(b) for b, _ in badge_ids[i:i + 100]), "size": "150x150", "format": "Png"}))["data"]})
        except (OSError, ValueError, KeyError):
            pass
    items = [{"id": b, "name": n, "owned": h, "icon": icons.get(b)} for (b, n), h in zip(badge_ids, have)]
    return {"game": game, "owned": sum(1 for i in items if i["owned"]), "total": len(items), "items": items}


# ---------------------------------------------------------------- Steam profile
def steam_profile(q):
    """Public Steam profile by custom URL name, SteamID64 or profile link."""
    q = q.strip()[:120]
    m = re.search(r"steamcommunity\.com/(id|profiles)/([^/?#]+)", q)
    kind, key = (m.group(1), m.group(2)) if m else (("profiles", q) if re.fullmatch(r"7656\d{13}", q) else ("id", q))
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", key):
        return {"error": "Steam names are letters, numbers, - and _"}
    base = f"https://steamcommunity.com/{kind}/{urllib.parse.quote(key)}/"
    status, body = _open(base + "?xml=1")
    if status == 429:
        return {"error": "Steam is rate limiting, try again in a minute"}
    if status != 200:
        raise OSError(f"HTTP {status}")
    x = body.decode("utf-8", "replace")
    if "<error>" in x:
        return {"error": "No Steam profile uses that name"}

    def tag(name):
        t = re.search(rf"<{name}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{name}>", x, re.S)
        return t.group(1).strip() if t else ""
    out = {"id": tag("steamID64"), "name": tag("steamID"), "realName": tag("realname"), "avatar": tag("avatarFull"),
           "online": tag("stateMessage") or tag("onlineState"), "privacy": tag("privacyState"),
           "memberSince": tag("memberSince"), "location": tag("location"), "vacBanned": tag("vacBanned") == "1",
           "tradeBan": tag("tradeBanState"), "limited": tag("isLimitedAccount") == "1", "url": base,
           "level": None, "games": None, "friends": None, "badges": None}
    if out["privacy"] == "public":  # level and counts are only on the profile page itself
        try:
            status, page = _open(base)
            h = page.decode("utf-8", "replace") if status == 200 else ""
            lvl = re.search(r'persona_level.*?friendPlayerLevelNum">(\d+)', h, re.S)
            out["level"] = int(lvl.group(1)) if lvl else None
            for k, label in (("games", "Games"), ("friends", "Friends"), ("badges", "Badges")):
                c = re.search(label + r'\s*</span>\s*&nbsp;\s*<span class="profile_count_link_total">\s*([\d,]+)', h)
                out[k] = int(c.group(1).replace(",", "")) if c else None
        except OSError:
            pass
    return out
