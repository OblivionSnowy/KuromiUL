"""Kuromi's UL (VLK Username Logger): opens ui.html in a crisp app window; roblox_names.py and fortnite.py do the lookups.

Run: python vlk_app.py   (or double-click "KuromiUL.bat")
The browser can't call Roblox or Fortnite sites directly (CORS), so this small local server does it.
It only listens on 127.0.0.1 and shuts itself down when the window is closed.
Saved names live in saved_names.json and the sniper list in watchlist.json, next to this file.
"""
import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import fortnite
import lookups
import updater
from roblox_names import CHARSETS, WORDS, check, from_pattern, locally_valid, random_name

HERE = os.path.dirname(os.path.abspath(__file__))
STORES = {"saved": os.path.join(HERE, "saved_names.json"), "watch": os.path.join(HERE, "watchlist.json")}
RUNNING = os.path.join(HERE, "running.json")  # address of the open app, for a second launch
LOCK_PORT = 47812  # held while the app runs, so only one copy can
BG_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif",
            "mp4": "video/mp4", "webm": "video/webm"}
BG_MAX_SECONDS = 15.5


def bg_kind(data):
    """File type from its first bytes (never trust the name), or None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG"):
        return "png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data[4:8] == b"ftyp":
        return "mp4"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "webm"
    return None


def gif_seconds(data):
    # shortcut: adds up every frame delay block it finds; a real parser would walk the blocks
    total, i = 0, data.find(b"\x21\xf9\x04")
    while i != -1:
        total += int.from_bytes(data[i + 4:i + 6], "little") or 10  # browsers play 0 as ~0.1 s
        i = data.find(b"\x21\xf9\x04", i + 6)
    return total / 100
SETTINGS = os.path.join(HERE, "settings.json")  # key + webhook live here so they survive restarts
SECRETS = ("fnKey", "webhook", "repo", "webhookNames", "webhookShop", "webhookNew")
WEBHOOK_PREFIXES = tuple(f"https://{host}/api/webhooks/" for host in
                         ("discord.com", "discordapp.com", "canary.discord.com", "ptb.discord.com"))
TIER_COLORS = {"OG": 0xFFB02E, "EPIC": 0xA970FF, "RARE": 0xFF6FB5, "COMMON": 0x8F829E}
save_lock = threading.Lock()
last_ping = time.time()
bye_at = 0.0  # when the window said it was closing


def roblox_json(url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json",
                                                          "User-Agent": "VLKUsernameLogger/1.0"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def owner_of(name):
    """Who holds a taken name: id, display name and headshot. None for banned/deleted holders."""
    users = roblox_json("https://users.roblox.com/v1/usernames/users",
                        {"usernames": [name], "excludeBannedUsers": True}).get("data", [])
    if not users:
        return None
    u = users[0]
    avatar = ""
    try:
        thumbs = roblox_json("https://thumbnails.roblox.com/v1/users/avatar-headshot"
                             f"?userIds={u['id']}&size=150x150&format=Png").get("data", [])
        avatar = thumbs[0].get("imageUrl") or "" if thumbs else ""
    except OSError:
        pass
    history = None  # None = Roblox wouldn't say (it rate-limits this endpoint hard)
    try:
        h = roblox_json(f"https://users.roblox.com/v1/users/{u['id']}/username-history?limit=25&sortOrder=Desc")
        history = [x["name"] for x in h.get("data", [])]
    except (OSError, ValueError, KeyError):
        pass
    return {"id": u["id"], "name": u["name"], "displayName": u.get("displayName", u["name"]),
            "avatar": avatar, "history": history}


VALIDATORS = {"fortnite": fortnite.valid, "github": lookups.github_valid, "steam": lookups.steam_valid,
              "discord": lookups.discord_valid, "snapchat": lookups.snapchat_valid, "invite": lookups.invite_valid, "minecraft": lookups.minecraft_valid,
              "rgroup": lookups.rgroup_valid}
GAMES = {"fortnite": "Fortnite", "github": "GitHub", "steam": "Steam", "discord": "Discord", "snapchat": "Snapchat",
         "invite": "Discord invite", "minecraft": "Minecraft", "rgroup": "Roblox group"}
LOWERCASE = ("discord", "snapchat")  # these store usernames in lowercase only


def name_valid(name, platform):
    return VALIDATORS.get(platform, locally_valid)(name)


def check_name(name, platform, fn_key):
    if platform == "fortnite":
        return fortnite.check(name, fn_key)
    if platform == "github":
        return lookups.check_github(name)
    if platform == "steam":
        return lookups.check_steam(name)
    if platform == "discord":
        return lookups.check_discord(name)
    if platform == "snapchat":
        return lookups.check_snapchat(name)
    if platform == "invite":
        return lookups.check_invite(name)
    if platform == "minecraft":
        return lookups.check_minecraft(name)
    if platform == "rgroup":
        return lookups.check_rgroup(name)
    return check(name, 0.6)


def send_discord(url, name, tier, kind="found", platform="roblox", detail=""):
    # only real Discord webhooks, so the app can't be used to post anywhere else
    if not isinstance(url, str) or not url.startswith(WEBHOOK_PREFIXES):
        raise ValueError("That isn't a Discord webhook URL")
    tier = tier if tier in TIER_COLORS else "COMMON"
    game = GAMES.get(platform, "Roblox")
    if kind == "test":
        embed = {"title": "Kuromi's UL is connected", "description": "Free names will show up here.",
                 "color": 0x00B06F}
    elif kind == "wish":
        embed = {"title": "Wishlist item is in the Fortnite Item Shop!", "description": f"**{name}** is in today's shop.",
                 "color": 0xFFB02E}
    elif kind == "price":
        embed = {"title": "Roblox limited price drop", "description": f"**{name}**\n{detail}", "color": 0x00B06F}
    elif kind == "sniped":
        embed = {"title": f"Sniper: a {game} name just became free!",
                 "description": f"`{name}`\nRarity: **{tier}**\nGrab it before someone else does.", "color": 0xFF4D58}
    else:
        embed = {"title": f"Free {game} username found", "description": f"`{name}`\nRarity: **{tier}**",
                 "color": TIER_COLORS[tier]}
    embed["timestamp"] = datetime.now(timezone.utc).isoformat()
    req = urllib.request.Request(url, data=json.dumps({"username": "Kuromi's UL", "embeds": [embed]}).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "VLKUsernameLogger/1.0"})
    urllib.request.urlopen(req, timeout=10).close()


def _post_files(url, content, files):
    """Webhook post with JPEG attachments (multipart/form-data). Retries when Discord rate-limits."""
    boundary = "----vlk" + os.urandom(8).hex()
    crlf = b"\r\n"
    payload = json.dumps({"username": "Kuromi's UL", "content": content}).encode()
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
             f'Content-Type: application/json\r\n\r\n'.encode() + payload + crlf]
    for i, (name, data) in enumerate(files):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="files[{i}]"; filename="{name}"\r\n'
                     f'Content-Type: image/jpeg\r\n\r\n'.encode() + data + crlf)
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    for attempt in range(4):
        req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                                                              "User-Agent": "VLKUsernameLogger/1.0"})
        try:
            urllib.request.urlopen(req, timeout=120).close()
            return
        except HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            try:
                info = json.loads(detail)
            except ValueError:
                info = {}
            if e.code == 429 and attempt < 3:  # Discord says slow down: wait as long as it asks
                time.sleep(min(30, float(info.get("retry_after", 2)) + .5))
                continue
            raise OSError(f"Discord answered {e.code}: {str(info.get('message', detail))[:200]}") from None


RARITY_COLORS = {"legendary": 0xC76B29, "epic": 0x9D3BD6, "rare": 0x2F86D6, "uncommon": 0x5AA624, "common": 0x6F6F6F}
THUMB_HOSTS = ("fortnite-api.com", "cdn.fortnite-api.com")


def _post_json(url, body):
    """Webhook post with JSON. Retries when Discord rate-limits, shows Discord's reason otherwise."""
    data = json.dumps(body).encode()
    for attempt in range(5):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "VLKUsernameLogger/1.0"})
        try:
            urllib.request.urlopen(req, timeout=30).close()
            return
        except HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            try:
                info = json.loads(detail)
            except ValueError:
                info = {}
            if e.code == 429 and attempt < 4:
                time.sleep(min(30, float(info.get("retry_after", 2)) + .3))
                continue
            raise OSError(f"Discord answered {e.code}: {str(info.get('message', detail))[:200]}") from None


def send_shop_list(url, date, items, new_only):
    """Post the shop as a written list in shop order: one row per item with its name,
    type, price and a small icon (Discord loads the icons itself, so this is quick)."""
    embeds = []
    for it in items:
        name = str(it.get("name", ""))[:100]
        price, regular = int(it.get("price") or 0), int(it.get("regular") or 0)
        line = f"{str(it.get('type') or 'Item')[:40]} · **{price:,} V-Bucks**"
        if regular > price:
            line += f" ~~{regular:,}~~"
        if it.get("isNew"):
            line += " · New today"
        e = {"title": name, "description": line, "color": RARITY_COLORS.get(it.get("rarity"), 0x8A3456),
             "author": {"name": str(it.get("section") or "Item Shop")[:100]}}
        thumb = str(it.get("thumb") or "")
        host = urlparse(thumb).hostname or ""
        if thumb.startswith("https://") and any(host == h or host.endswith("." + h) for h in THUMB_HOSTS):
            e["thumbnail"] = {"url": thumb}
        embeds.append(e)
    head = f"**{'New in the' if new_only else 'Today’s'} Fortnite Item Shop** · {str(date)[:10]} · {len(items)} items"
    for n in range(0, len(embeds), 10):  # Discord: 10 embeds per message
        body = {"username": "Kuromi's UL", "embeds": embeds[n:n + 10]}
        if n == 0:
            body["content"] = head
        _post_json(url, body)
        time.sleep(0.45)  # stay under the webhook's ~5 posts / 2 seconds
    return len(items)


def send_drops(url, items):
    """Post new Roblox UGC limited drops: one embed per item with its picture and catalog link."""
    embeds = []
    for it in items:
        try:
            item_id = int(it.get("id"))
        except (TypeError, ValueError):
            continue
        price, left, total = it.get("price"), it.get("left"), it.get("total")
        line = f"**{int(price):,} Robux**" if isinstance(price, (int, float)) and price else "**Free**"
        if isinstance(total, int) and total:
            line += f" · {left if isinstance(left, int) else '?'} of {total:,} left"
        if it.get("creator"):
            line += f"\nby {str(it['creator'])[:60]}"
        e = {"title": str(it.get("name", ""))[:100], "url": f"https://www.roblox.com/catalog/{item_id}",
             "description": line, "color": 0x00B06F}
        img = str(it.get("image") or "")
        host = urlparse(img).hostname or ""
        if img.startswith("https://") and (host == "rbxcdn.com" or host.endswith(".rbxcdn.com")):
            e["thumbnail"] = {"url": img}
        embeds.append(e)
    if not embeds:
        raise ValueError("No new limiteds to post")
    for n in range(0, len(embeds), 10):  # Discord: 10 embeds per message
        body = {"username": "Kuromi's UL", "embeds": embeds[n:n + 10]}
        if n == 0:
            body["content"] = f"**New Roblox UGC limited{'s' if len(embeds) > 1 else ''}** · {len(embeds)} just dropped"
        _post_json(url, body)
        time.sleep(0.45)
    return len(embeds)


def send_new_cosmetics(url, version, items):
    """Post the cosmetics added in a game update: one embed per item with its icon."""
    embeds = []
    for it in items:
        e = {"title": str(it.get("name", ""))[:100], "color": RARITY_COLORS.get(it.get("rarity"), 0x8A3456),
             "description": str(it.get("type") or "Item")[:40] + (f" · {str(it['set'])[:60]}" if it.get("set") else "")}
        thumb = str(it.get("thumb") or "")
        host = urlparse(thumb).hostname or ""
        if thumb.startswith("https://") and any(host == h or host.endswith("." + h) for h in THUMB_HOSTS):
            e["thumbnail"] = {"url": thumb}
        embeds.append(e)
    head = f"**New Fortnite cosmetics{f' in v{version}' if version else ''}** · {len(items)} items"
    for n in range(0, len(embeds), 10):  # Discord: 10 embeds per message
        body = {"username": "Kuromi's UL", "embeds": embeds[n:n + 10]}
        if n == 0:
            body["content"] = head
        _post_json(url, body)
        time.sleep(0.45)
    return len(items)


def send_stats(url, s):
    """Post a Fortnite stats card: a picture with Pillow, an embed without it."""
    try:
        import shop_image
        slug = re.sub(r"[^A-Za-z0-9_-]", "", s["name"]) or "player"
        _post_files(url, "", [(f"stats-{slug}.jpg", shop_image.render_stats(s))])
    except ImportError:
        lines = [f"**{label}** · {m['wins']:,} wins · {m['winRate']}% · {m['kd']} K/D · {m['matches']:,} matches"
                 for label, m in [("Overall", s["overall"]), *s["modes"].items()]]
        _post_json(url, {"username": "Kuromi's UL", "embeds": [
            {"title": f"{s['name']} · Fortnite stats", "description": "\n".join(lines), "color": 0xE0304F}]})


def send_rbx_card(url, p):
    """Post a Roblox profile card: a picture with Pillow, an embed without it."""
    try:
        inv = lookups.inventory_value(p["id"])
    except (OSError, ValueError, KeyError):
        inv = None
    try:
        import shop_image
        _post_files(url, f"https://www.roblox.com/users/{p['id']}/profile", [(f"roblox-{p['id']}.jpg", shop_image.render_profile(p, inv))])
    except ImportError:
        value = f"R$ {inv['value']:,}" if inv and "error" not in inv else "private"
        _post_json(url, {"username": "Kuromi's UL", "embeds": [{
            "title": f"{p['displayName']} (@{p['name']})", "url": f"https://www.roblox.com/users/{p['id']}/profile",
            "description": f"Joined {str(p.get('created') or '')[:10]} · {p.get('friends') or 0:,} friends · "
                           f"{p.get('followers') or 0:,} followers · inventory {value}", "color": 0xE0304F}]})


def send_shop_pictures(url, date, items, new_only):
    """Post the shop as grid pictures with each item's icon, name and price."""
    import shop_image  # needs Pillow; ImportError makes the caller fall back to text
    pages = shop_image.render(items)
    head = f"**{'New in the' if new_only else 'Today’s'} Fortnite Item Shop** · {str(date)[:10]} · {len(items)} items"
    for n in range(0, len(pages), 2):  # 2 pictures per message keeps each post small
        files = [(f"shop-{str(date)[:10]}-{k + 1}.jpg", data) for k, data in enumerate(pages[n:n + 2], start=n)]
        _post_files(url, head if n == 0 else "", files)
        time.sleep(1.2)
    return len(items)


def send_shop(url, date, items, new_only):
    """Post today's Item Shop to a Discord webhook: one embed per shop section,
    split over several messages to stay inside Discord's size limits."""
    if not isinstance(url, str) or not url.startswith(WEBHOOK_PREFIXES):
        raise ValueError("That isn't a Discord webhook URL")
    sections = {}
    for it in items[:600]:
        if not isinstance(it, dict):
            continue
        name = str(it.get("name", ""))[:60]
        price = int(it.get("price") or 0)
        sections.setdefault(str(it.get("section") or "Other")[:80], []).append(f"• **{name}** · {price:,} V-Bucks")
    if not sections:
        raise ValueError("No new items in today's shop" if new_only else "The shop is empty")
    embeds = []
    for title, lines in sections.items():
        chunk = []
        for line in lines:
            if sum(len(x) + 1 for x in chunk) + len(line) > 3900:  # Discord: 4096 chars per embed description
                embeds.append({"title": title, "description": "\n".join(chunk), "color": 0xE0304F})
                chunk = []
            chunk.append(line)
        embeds.append({"title": title, "description": "\n".join(chunk), "color": 0xE0304F})
    head = f"**{'New in the' if new_only else 'Today’s'} Fortnite Item Shop** · {str(date)[:10]} · {sum(len(v) for v in sections.values())} items"
    # Discord: max 10 embeds and ~6000 characters per message
    batch, size, first = [], 0, True
    def flush():
        nonlocal batch, size, first
        body = {"username": "Kuromi's UL", "embeds": batch}
        if first:
            body["content"] = head
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "VLKUsernameLogger/1.0"})
        urllib.request.urlopen(req, timeout=15).close()
        batch, size, first = [], 0, False
        time.sleep(0.6)
    for e in embeds:
        n = len(e["title"]) + len(e["description"])
        if batch and (len(batch) == 10 or size + n > 5500):
            flush()
        batch.append(e)
        size += n
    if batch:
        flush()
    return sum(len(v) for v in sections.values())


def gen_name(q):
    mode = q.get("mode")
    try:
        maxlen = min(20, max(3, int(q.get("maxlen", 20))))
    except ValueError:
        maxlen = 20
    for _ in range(50):  # words can overshoot maxlen; retry a few times
        if mode in ("pattern", "words"):
            core = from_pattern(q.get("pattern", "CVCV")[:20], q.get("caps") == "1")
        else:
            try:
                length = min(20, max(3, int(q.get("length", 4))))
            except ValueError:
                length = 4
            core = random_name(length, CHARSETS.get(q.get("chars"), CHARSETS["alnum"]), q.get("underscore") == "1")
        name = q.get("prefix", "") + core + q.get("suffix", "")
        if len(name) <= maxlen:
            break
    return name


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, ctype="application/json", status=200):
        data = (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def trusted(self):
        # blocks other websites (and DNS rebinding) from using this local server
        return self.headers.get("Host", "").startswith("127.0.0.1:")

    def fn_key(self):
        return self.headers.get("X-FN-Key", "").strip()

    def do_GET(self):
        global last_ping
        if not self.trusted():
            return self.reply({"error": "forbidden"}, status=403)
        last_ping = time.time()
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        path = url.path
        try:
            if path == "/":
                with open(os.path.join(HERE, "ui.html"), encoding="utf-8") as f:
                    self.reply(f.read(), "text/html")
            elif path == "/bg":
                # your own background picture (kept out of git), or nothing
                for ext, ctype in BG_TYPES.items():
                    p = os.path.join(HERE, "background." + ext)
                    if os.path.exists(p):
                        with open(p, "rb") as f:
                            data = f.read()
                        self.send_response(200)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        self.wfile.write(data)
                        return
                self.reply({"error": "no background"}, status=404)
            elif path == "/icon":
                # your own icon.png wins (kept out of git); otherwise the built-in mascot
                size = q.get("s", "")
                sized = os.path.join(HERE, f"icon-{size}.png") if size.isdigit() else ""
                custom = sized if sized and os.path.exists(sized) else os.path.join(HERE, "icon.png")
                src, ctype = (custom, "image/png") if os.path.exists(custom) else (os.path.join(HERE, "icon.svg"), "image/svg+xml")
                with open(src, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif path == "/api/gen":
                name = gen_name(q)
                if q.get("platform") in LOWERCASE:
                    name = name.lower()
                self.reply({"name": name, "valid": name_valid(name, q.get("platform"))})
            elif path == "/api/check":
                name, platform = q.get("name", ""), q.get("platform", "roblox")
                if not name_valid(name, platform):
                    return self.reply({"code": -1, "message": f"Breaks {GAMES.get(platform, 'Roblox')} name rules"})
                start = time.time()
                code, msg = check_name(name, platform, self.fn_key())
                # check() waits and retries when rate-limited, so a slow answer means "back off"
                slow = time.time() - start > 2.5 or "rate limiting" in msg
                self.reply({"code": code, "message": msg, "slow": slow})
            elif path == "/api/owner":
                try:
                    self.reply(owner_of(q.get("name", "")))
                except (OSError, ValueError, KeyError):
                    self.reply("null")
            elif path == "/api/rbx/profile":
                try:
                    self.reply(lookups.roblox_profile(q.get("name", "").strip()))
                except (OSError, ValueError, KeyError) as e:
                    self.reply({"error": f"Roblox didn't answer ({e})"})
            elif path == "/api/rbx/group":
                try:
                    self.reply(lookups.check_group(q.get("name", "")))
                except (OSError, ValueError, KeyError) as e:
                    self.reply({"error": f"Roblox didn't answer ({e})"})
            elif path == "/api/rbx/limiteds":
                try:
                    self.reply(lookups.search_limiteds(q.get("q", "")))
                except (OSError, ValueError, KeyError) as e:
                    self.reply({"error": f"Roblox didn't answer ({e})"})
            elif path == "/api/rbx/price":
                try:
                    self.reply(lookups.limited_price(q.get("id", "")))
                except (OSError, ValueError, KeyError) as e:
                    self.reply({"error": f"Roblox didn't answer ({e})"})
            elif path in ("/api/rbx/groupinfo", "/api/rbx/badges", "/api/steam/profile"):
                try:
                    if path == "/api/rbx/groupinfo":
                        self.reply(lookups.group_info(q.get("q", "")))
                    elif path == "/api/rbx/badges":
                        self.reply(lookups.badge_check(q.get("id", ""), q.get("q", "")))
                    else:
                        self.reply(lookups.steam_profile(q.get("q", "")))
                except (OSError, ValueError, KeyError) as e:
                    self.reply({"error": f"Couldn't load that ({e})"})
            elif path == "/api/rbx/invvalue":
                try:
                    self.reply(lookups.inventory_value(q.get("id", "")))
                except (OSError, ValueError, KeyError) as e:
                    self.reply({"error": f"Roblox didn't answer ({e})"})
            elif path in ("/api/rbx/wearing", "/api/rbx/newlimiteds"):
                try:
                    self.reply(lookups.avatar_items(q.get("id", "")) if path.endswith("wearing") else lookups.new_limiteds())
                except (OSError, ValueError, KeyError) as e:
                    self.reply({"error": f"Roblox didn't answer ({e})"})
            elif path == "/api/fn/cosmetics":
                self.reply(fortnite.cosmetics(q.get("q", "")))
            elif path == "/api/version":
                self.reply({"version": updater.current_version()})
            elif path == "/api/update/check":
                self.reply(updater.check(q.get("repo", "")))
            elif path == "/api/fn/console":
                self.reply(fortnite.console_names(q.get("name", ""), self.fn_key()))
            elif path == "/api/fn/shop":
                if q.get("fresh") == "1":  # right after the daily reset: skip the 10-minute cache
                    with fortnite._cache_lock:
                        fortnite._cache.pop("shop", None)
                self.reply(fortnite.shop())
            elif path == "/api/fn/news":
                self.reply(fortnite.news(self.fn_key()))
            elif path == "/api/fn/provider":
                self.reply({"provider": fortnite.provider(self.fn_key())})
            elif path == "/api/fn/loadout":
                slots = [x for x in q.get("slots", "").split(",") if x] or None
                self.reply(fortnite.random_loadout(slots))
            elif path == "/api/fn/status":
                self.reply(fortnite.server_status())
            elif path == "/api/fn/version":
                self.reply(fortnite.game_version())
            elif path == "/api/fn/new":
                self.reply(fortnite.new_cosmetics())
            elif path == "/api/fn/stats":
                self.reply(fortnite.player_stats(q.get("name", ""), self.fn_key()))
            elif path == "/api/rbx/roli":
                try:
                    self.reply(lookups.roli_search(q.get("q", "")))
                except (OSError, ValueError) as e:
                    self.reply({"error": f"Rolimons didn't answer ({e})"})
            elif path == "/api/fn/map":
                self.reply(fortnite.island_map())
            elif path == "/api/dc/invite":
                self.reply(lookups.invite_info(q.get("code", "").strip()))
            elif path in ("/api/saved", "/api/watch"):
                try:
                    with open(STORES[path[5:]], encoding="utf-8") as f:
                        self.reply(f.read())
                except FileNotFoundError:
                    self.reply("[]")
            elif path == "/api/settings":
                try:
                    with open(SETTINGS, encoding="utf-8") as f:
                        self.reply(f.read())
                except FileNotFoundError:
                    self.reply("{}")
            elif path == "/api/words":
                self.reply(WORDS)
            elif path == "/api/ping":
                self.reply("{}")
            else:
                self.reply({"error": "not found"}, status=404)
        except (OSError, ValueError) as e:  # ValueError: a site sent back something that isn't JSON
            self.reply({"error": f"Couldn't reach the server ({e})"})

    def do_POST(self):
        global bye_at
        path = urlparse(self.path).path
        # sendBeacon can't add headers, so "bye" only needs the host check; worst case it closes the app
        if self.trusted() and path == "/api/bye":
            bye_at = time.time()
            return self.reply("{}")
        # custom header forces a CORS preflight, which this server never approves for other sites
        if not self.trusted() or self.headers.get("X-VLK") != "1":
            return self.reply({"error": "forbidden"}, status=403)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        except ValueError:
            return self.reply({"error": "bad json"}, status=400)
        if path == "/api/discord/shop":
            try:
                body = body if isinstance(body, dict) else {}
                url, date, items, new_only = body.get("url"), body.get("date", ""), body.get("items") or [], body.get("newOnly") is True
                if not isinstance(url, str) or not url.startswith(WEBHOOK_PREFIXES):
                    raise ValueError("That isn't a Discord webhook URL")
                if not items:
                    raise ValueError("No new items in today's shop" if new_only else "The shop is empty")
                items = [i for i in items[:600] if isinstance(i, dict)]
                if body.get("style") == "grid":
                    try:
                        n = send_shop_pictures(url, date, items, new_only)
                    except ImportError:  # no Pillow: post the list instead
                        n = send_shop_list(url, date, items, new_only)
                else:
                    n = send_shop_list(url, date, items, new_only)
                return self.reply({"ok": True, "count": n})
            except ValueError as e:
                return self.reply({"ok": False, "error": str(e)})
            except OSError as e:
                return self.reply({"ok": False, "error": f"Discord didn't accept it ({e})"})
        if path == "/api/bg":
            # body: {"data": "data:image/...;base64,..."} to set, or {} to remove
            body = body if isinstance(body, dict) else {}
            data, kind = b"", None
            if body.get("data"):
                try:
                    data = base64.b64decode(str(body["data"]).split(",", 1)[-1], validate=True)
                except ValueError:
                    return self.reply({"error": "That picture couldn't be read"})
                kind = bg_kind(data)
                if not kind:
                    return self.reply({"error": "Use a JPG, PNG, GIF, WEBP, MP4 or WEBM file"})
                if len(data) > (8 if kind in ("jpg", "png") else 40) * 1024 * 1024:
                    return self.reply({"error": "Pictures can be up to 8 MB, animations and videos up to 40 MB"})
                if kind == "gif" and gif_seconds(data) > BG_MAX_SECONDS:
                    return self.reply({"error": "Animations can be up to 15 seconds long"})
            for ext in BG_TYPES:
                p = os.path.join(HERE, "background." + ext)
                if os.path.exists(p):
                    os.remove(p)
            if data:
                with open(os.path.join(HERE, "background." + kind), "wb") as f:
                    f.write(data)
            return self.reply({"ok": True, "video": kind in ("mp4", "webm")})
        if path == "/api/discord/rbxcard":
            try:
                body = body if isinstance(body, dict) else {}
                url = body.get("url")
                if not isinstance(url, str) or not url.startswith(WEBHOOK_PREFIXES):
                    raise ValueError("That isn't a Discord webhook URL")
                p = lookups.roblox_profile(str(body.get("name", ""))[:20])  # looked up again: never trust numbers from the page
                if "error" in p:
                    raise ValueError(p["error"])
                send_rbx_card(url, p)
                return self.reply({"ok": True})
            except ValueError as e:
                return self.reply({"ok": False, "error": str(e)})
            except OSError as e:
                return self.reply({"ok": False, "error": f"Discord didn't accept it ({e})"})
        if path == "/api/discord/stats":
            try:
                body = body if isinstance(body, dict) else {}
                url = body.get("url")
                if not isinstance(url, str) or not url.startswith(WEBHOOK_PREFIXES):
                    raise ValueError("That isn't a Discord webhook URL")
                s = fortnite.player_stats(str(body.get("name", "")), self.fn_key())  # cached, so no extra API call
                if "error" in s:
                    raise ValueError(s["error"])
                send_stats(url, s)
                return self.reply({"ok": True})
            except ValueError as e:
                return self.reply({"ok": False, "error": str(e)})
            except OSError as e:
                return self.reply({"ok": False, "error": f"Discord didn't accept it ({e})"})
        if path == "/api/discord/drops":
            try:
                body = body if isinstance(body, dict) else {}
                url = body.get("url")
                if not isinstance(url, str) or not url.startswith(WEBHOOK_PREFIXES):
                    raise ValueError("That isn't a Discord webhook URL")
                items = [i for i in (body.get("items") or [])[:30] if isinstance(i, dict)]
                return self.reply({"ok": True, "count": send_drops(url, items)})
            except ValueError as e:
                return self.reply({"ok": False, "error": str(e)})
            except OSError as e:
                return self.reply({"ok": False, "error": f"Discord didn't accept it ({e})"})
        if path == "/api/discord/new":
            try:
                body = body if isinstance(body, dict) else {}
                url, items = body.get("url"), [i for i in (body.get("items") or [])[:300] if isinstance(i, dict)]
                if not isinstance(url, str) or not url.startswith(WEBHOOK_PREFIXES):
                    raise ValueError("That isn't a Discord webhook URL")
                if not items:
                    raise ValueError("No new cosmetics in this update")
                return self.reply({"ok": True, "count": send_new_cosmetics(url, str(body.get("version") or "")[:10], items)})
            except ValueError as e:
                return self.reply({"ok": False, "error": str(e)})
            except OSError as e:
                return self.reply({"ok": False, "error": f"Discord didn't accept it ({e})"})
        if path == "/api/discord":
            try:
                body = body if isinstance(body, dict) else {}
                send_discord(body.get("url"), str(body.get("name", ""))[:60], body.get("tier"),
                             body.get("kind", "found"), body.get("platform", "roblox"), str(body.get("detail", ""))[:300])
                return self.reply({"ok": True})
            except ValueError as e:
                return self.reply({"ok": False, "error": str(e)})
            except OSError as e:
                return self.reply({"ok": False, "error": f"Discord didn't accept it ({e})"})
        if path == "/api/update/install":
            return self.reply(updater.install(str((body or {}).get("repo", ""))))
        if path == "/api/update/restart":
            # start the new version, then let this one exit; the new one opens its own window
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen([sys.executable, os.path.join(HERE, "vlk_app.py")], cwd=HERE, creationflags=flags)
            self.reply({"ok": True})
            threading.Timer(1.5, lambda: os._exit(0)).start()
            return
        if path == "/api/settings":
            if not isinstance(body, dict) or len(json.dumps(body)) > 50000:
                return self.reply({"error": "bad settings"}, status=400)
            with save_lock:
                # merge, and never let a blank key/webhook overwrite a saved one unless the user cleared it
                try:
                    with open(SETTINGS, encoding="utf-8") as f:
                        merged = json.load(f)
                except (OSError, ValueError):
                    merged = {}
                cleared = body.pop("_clear", [])
                for k, val in body.items():
                    if k in SECRETS and val in ("", None) and k not in cleared:
                        continue
                    merged[k] = val
                tmp = SETTINGS + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(merged, f, indent=1)
                os.replace(tmp, SETTINGS)
            return self.reply("{}")
        if path not in ("/api/saved", "/api/watch"):
            return self.reply({"error": "not found"}, status=404)
        if not (isinstance(body, list) and len(body) <= 10000
                and all(isinstance(i, dict) and isinstance(i.get("name"), str) for i in body)):
            return self.reply({"error": "bad list"}, status=400)
        target = STORES[path[5:]]
        with save_lock:  # write to a temp file first so a crash can't wipe the list
            tmp = target + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(body, f, indent=1)
            os.replace(tmp, target)
        self.reply("{}")


def find_edge():
    for path in (shutil.which("msedge"),
                 r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if path and os.path.exists(path):
            return path


def watchdog():
    # The window says "bye" when it closes; a reload pings again within a few seconds and cancels it.
    # Edge slows timers in minimised windows to about once a minute, so silence alone only counts
    # after 10 minutes (covers a crashed window that never said bye).
    while True:
        time.sleep(2)
        now = time.time()
        if (bye_at > last_ping and now - bye_at > 5) or now - last_ping > 600:
            os._exit(0)


def open_window(url):
    edge = find_edge()
    if edge and "--browser" not in sys.argv:
        # --app gives a plain window with no tabs or address bar
        subprocess.Popen([edge, f"--app={url}", "--window-size=1120,780"])
    else:
        webbrowser.open(url)


def running_url():
    """Address of the copy that's already open, if it still answers."""
    try:
        with open(RUNNING, encoding="utf-8") as f:
            url = json.load(f)["url"]
        if not url.startswith("http://127.0.0.1:"):
            return None
        with urllib.request.urlopen(url + "api/version", timeout=3) as r:
            return url if "version" in json.load(r) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def main():
    # holding this port is the "already running" flag: a second bind on Windows fails
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
    except OSError:
        url = running_url()
        if url:
            open_window(url)  # just show the copy that's already running
            return
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{server.server_port}/"
    with open(RUNNING, "w", encoding="utf-8") as f:
        json.dump({"url": url}, f)
    open_window(url)
    print(f"Kuromi's UL running at {url}")
    threading.Thread(target=watchdog, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
