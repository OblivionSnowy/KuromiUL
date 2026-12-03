"""Draws the Item Shop as grid pictures (icon, name, price per tile) for Discord posts.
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


def _fetch(url):
    # only the shop's own image hosts, so this can't be pointed at anything else
    host = urllib.parse.urlparse(url or "").hostname or ""
    if not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "VLKUsernameLogger/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            img = Image.open(io.BytesIO(r.read())).convert("RGBA")
        img.thumbnail((TILE, TILE), Image.LANCZOS)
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
