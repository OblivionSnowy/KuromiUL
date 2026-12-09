"""Draws the Item Shop as grid pictures (icon, name, price per tile) and Fortnite stats cards for Discord posts.
Needs Pillow; vlk_app falls back to a text list when it isn't installed."""
import io
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageDraw, ImageFont

TILE, BAR, GAP, COLS, ROWS = 180, 46, 8, 6, 8          # 6x8 = 48 items per picture
RARITY = {"legendary": ((199, 107, 41), (90, 44, 16)), "epic": ((157, 59, 214), (62, 20, 88)),
          "rare": ((47, 134, 214), (18, 58, 99)), "uncommon": ((90, 166, 36), (35, 66, 16)),
          "common": ((111, 111, 111), (44, 44, 44))}
OTHER = ((138, 52, 86), (42, 16, 25))
ALLOWED_HOSTS = ("fortnite-api.com", "cdn.fortnite-api.com", "media.fortniteapi.io")


def _font(size, bold=False):
    for name in (("segoeuib.ttf", "arialbd.ttf") if bold else ("segoeui.ttf", "arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fetch(url, hosts=ALLOWED_HOSTS, size=TILE):
    # only known image hosts, so this can't be pointed at anything else
    host = urllib.parse.urlparse(url or "").hostname or ""
    if not any(host == h or host.endswith("." + h) for h in hosts):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "VLKUsernameLogger/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            img = Image.open(io.BytesIO(r.read())).convert("RGBA")
        img.thumbnail((size, size), Image.LANCZOS)
        return img
    except (OSError, ValueError):
        return None


def _gradient(top, bottom):
    g = Image.new("RGB", (TILE, TILE))
    d = ImageDraw.Draw(g)
    for y in range(TILE):
        t = y / (TILE - 1)
        d.line([(0, y), (TILE, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    return g


def _fit(draw, text, font, width):
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text + "…"


def render(items):
    """items: [{name, price, rarity, image}] -> list of PNG bytes (48 tiles each)."""
    with ThreadPoolExecutor(max_workers=12) as pool:
        icons = list(pool.map(lambda it: _fetch(it.get("image")), items))
    name_font, price_font = _font(15, True), _font(13)
    pages = []
    per = COLS * ROWS
    for start in range(0, len(items), per):
        chunk = list(zip(items[start:start + per], icons[start:start + per]))
        rows = (len(chunk) + COLS - 1) // COLS
        w = COLS * TILE + (COLS + 1) * GAP
        h = rows * (TILE + BAR) + (rows + 1) * GAP
        sheet = Image.new("RGB", (w, h), (13, 8, 9))
        draw = ImageDraw.Draw(sheet)
        for i, (it, icon) in enumerate(chunk):
            x = GAP + (i % COLS) * (TILE + GAP)
            y = GAP + (i // COLS) * (TILE + BAR + GAP)
            sheet.paste(_gradient(*RARITY.get(it.get("rarity"), OTHER)), (x, y))
            if icon:
                sheet.paste(icon, (x + (TILE - icon.width) // 2, y + (TILE - icon.height) // 2), icon)
            draw.rectangle([x, y + TILE, x + TILE - 1, y + TILE + BAR - 1], fill=(26, 18, 21))
            draw.text((x + 8, y + TILE + 4), _fit(draw, str(it.get("name", "")), name_font, TILE - 16), font=name_font, fill=(242, 233, 235))
            draw.text((x + 8, y + TILE + 24), f"{int(it.get('price') or 0):,} V-Bucks", font=price_font, fill=(200, 180, 186))
        buf = io.BytesIO()
        sheet.save(buf, "JPEG", quality=86, optimize=True, progressive=True)
        pages.append(buf.getvalue())
    return pages


def render_stats(s):
    """s: fortnite.player_stats() result -> JPEG bytes of a stats card."""
    w, pad = 1000, 32
    modes = list(s.get("modes", {}).items())
    h = 300 + 52 + len(modes) * 46 + 56
    card = Image.new("RGB", (w, h), (13, 8, 9))
    d = ImageDraw.Draw(card)
    pink, text, muted, tile = (224, 48, 79), (242, 233, 235), (170, 150, 158), (26, 18, 21)
    d.rectangle([0, 0, w, 6], fill=pink)
    d.text((pad, 28), _fit(d, str(s.get("name", "")), _font(44, True), w - 2 * pad), font=_font(44, True), fill=text)
    sub = "Fortnite Battle Royale stats" + (f"  ·  Level {s['level']}" if s.get("level") else "")
    d.text((pad, 86), sub, font=_font(18), fill=muted)
    o = s.get("overall", {})
    big = [("Wins", f"{o.get('wins', 0):,}"), ("Win rate", f"{o.get('winRate', 0)}%"),
           ("K/D", f"{o.get('kd', 0)}"), ("Kills", f"{o.get('kills', 0):,}"), ("Matches", f"{o.get('matches', 0):,}")]
    tw = (w - 2 * pad - 4 * 16) // 5
    for i, (label, value) in enumerate(big):
        x = pad + i * (tw + 16)
        d.rectangle([x, 136, x + tw, 266], fill=tile)
        d.rectangle([x, 136, x + tw, 140], fill=pink)
        d.text((x + 16, 160), _fit(d, value, _font(38, True), tw - 32), font=_font(38, True), fill=text)
        d.text((x + 16, 222), label, font=_font(17), fill=muted)
    cols = [("Mode", pad), ("Wins", 260), ("Win rate", 400), ("K/D", 560), ("Kills", 690), ("Matches", 840)]
    y = 300
    for label, x in cols:
        d.text((x, y), label, font=_font(16, True), fill=muted)
    y += 34
    for name, m in modes:
        d.rectangle([pad - 8, y - 6, w - pad + 8, y + 36], fill=tile)
        row = [name, f"{m['wins']:,}", f"{m['winRate']}%", f"{m['kd']}", f"{m['kills']:,}", f"{m['matches']:,}"]
        for (_, x), value in zip(cols, row):
            d.text((x, y), value, font=_font(20, True), fill=text)
        y += 46
    d.text((pad, h - 40), "Kuromi's UL", font=_font(15, True), fill=pink)
    buf = io.BytesIO()
    card.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def render_profile(p, inv):
    """p: lookups.roblox_profile(), inv: lookups.inventory_value() or None -> JPEG bytes of a profile card."""
    w, h, pad = 1000, 420, 32
    card = Image.new("RGB", (w, h), (13, 8, 9))
    d = ImageDraw.Draw(card)
    pink, text, muted, tile = (224, 48, 79), (242, 233, 235), (170, 150, 158), (26, 18, 21)
    d.rectangle([0, 0, w, 6], fill=pink)
    d.rectangle([pad, 36, pad + 340, 36 + 340], fill=tile)
    av = _fetch(p.get("avatar"), ("rbxcdn.com",), 340)
    if av:
        card.paste(av, (pad + (340 - av.width) // 2, 36 + (340 - av.height) // 2), av)
    x = pad + 340 + 32
    d.text((x, 36), _fit(d, p.get("displayName", ""), _font(40, True), w - x - pad), font=_font(40, True), fill=text)
    d.text((x, 88), _fit(d, "@" + p.get("name", ""), _font(20), w - x - pad), font=_font(20), fill=muted)
    joined = str(p.get("created") or "")[:10]
    stats = [("Joined", joined or "—"), ("Friends", f"{p.get('friends') or 0:,}"), ("Followers", f"{p.get('followers') or 0:,}"),
             ("Following", f"{p.get('following') or 0:,}")]
    if inv and "error" not in inv:
        stats += [("Inventory value", f"R$ {inv['value']:,}{'+' if inv.get('capped') else ''}"),
                  ("Limiteds", f"{inv['count']:,}{'+' if inv.get('capped') else ''}")]
    else:
        stats += [("Inventory", "private"), ("Status", p.get("presence", ""))]
    tw, th = (w - x - pad - 16) // 2, 76
    for i, (label, value) in enumerate(stats):
        tx, ty = x + (i % 2) * (tw + 16), 136 + (i // 2) * (th + 12)
        d.rectangle([tx, ty, tx + tw, ty + th], fill=tile)
        d.rectangle([tx, ty, tx + 4, ty + th], fill=pink)
        d.text((tx + 18, ty + 10), _fit(d, value, _font(26, True), tw - 30), font=_font(26, True), fill=text)
        d.text((tx + 18, ty + 46), label, font=_font(15), fill=muted)
    d.text((pad, h - 34), "Kuromi's UL", font=_font(15, True), fill=pink)
    buf = io.BytesIO()
    card.save(buf, "JPEG", quality=90)
    return buf.getvalue()
