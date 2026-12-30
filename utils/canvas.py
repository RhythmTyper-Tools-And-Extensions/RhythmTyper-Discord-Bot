"""Drawing tools for the bot's image cards.

Cards are drawn on a worker thread, one at a time, so a slow machine keeps answering
commands meanwhile and never holds two big images in memory.
"""
import asyncio, re
from collections import OrderedDict
from functools import lru_cache
from io import BytesIO
from urllib.parse import urlsplit

import aiohttp
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

import config
from utils import api, fmt
from utils.errors import ApiError
from utils.logger import warn

FONTS = config.ROOT / "assets" / "fonts"

# The logo's two ends, and the game's dark theme
PINK, BLUE = (255, 61, 171), (77, 141, 255)
TOP, BOTTOM = (26, 26, 46), (10, 10, 21)
WHITE, SOFT, MUTED = (255, 255, 255), (209, 213, 219), (142, 146, 166)
# The game's grade colours
GRADES = {"SS": (255, 215, 0), "S": (192, 192, 192), "A": (74, 222, 128), "B": (96, 165, 250),
          "C": (167, 139, 250), "D": (251, 146, 60), "F": (239, 68, 68)}
FLAG = (42, 28)

_MAX_BYTES, _MAX_PIXELS = 10_000_000, 40_000_000
_KEPT_PIXELS = 6_000_000  # about 18 MB of finished pictures
_images: OrderedDict = OrderedDict()  # (url, size) -> the picture, already cut to size
_drawing = asyncio.Lock()


# --- Pictures from the web -------------------------------------------------

def _allowed(url):
    parts = urlsplit(url or "")
    host = parts.hostname or ""
    return parts.scheme == "https" and (
        host in ("cdn.rhythmtyper.net", "flagcdn.com", "cdn.discordapp.com") or host.endswith(".googleusercontent.com"))


def _cut(data, size):
    image = Image.open(BytesIO(data))
    if image.width * image.height > _MAX_PIXELS:
        raise ValueError("picture is too big")
    image.draft("RGB", size)  # lets a JPEG load at a smaller size, which saves a lot of memory
    return ImageOps.fit(image.convert("RGB"), size, Image.LANCZOS)


async def _download(session, url, size):
    if not _allowed(url):
        return None
    key = (url, size)
    if key in _images:
        _images.move_to_end(key)
        return _images[key]
    try:
        async with session.get(url) as resp:
            if resp.status != 200:
                return None
            data = await resp.content.read(_MAX_BYTES + 1)
            while len(data) <= _MAX_BYTES and (more := await resp.content.read(_MAX_BYTES + 1 - len(data))):
                data += more
        if len(data) > _MAX_BYTES:
            return None
        async with _drawing:
            image = await asyncio.to_thread(_cut, data, size)
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, Image.DecompressionBombError) as e:
        warn(f"[Canvas] Couldn't load {url}: {type(e).__name__}")
        return None
    _images[key] = image
    while sum(i.width * i.height for i in _images.values()) > _KEPT_PIXELS:
        _images.popitem(last=False)
    return image


async def load_images(wanted):
    """[(url, (width, height))] -> pictures in the same order, None for any that didn't load"""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as session:
        return await asyncio.gather(*(_download(session, url, size) for url, size in wanted))


async def map_cover_url(map_id, difficulty_name):
    try:
        map_data = await api.get_map(map_id)
    except ApiError:
        return None
    difficulty = fmt.find_difficulty(map_data["difficulties"], difficulty_name)
    return (difficulty and difficulty["backgroundUrl"]) or map_data["backgroundImageUrl"]


async def render(draw_card, *args):
    """Runs draw_card(*args) -> Image on the worker thread and returns it as a PNG file"""
    def work():
        buffer = BytesIO()
        draw_card(*args).save(buffer, "PNG", compress_level=4)
        buffer.seek(0)
        return buffer
    async with _drawing:
        return await asyncio.to_thread(work)


# --- Text ------------------------------------------------------------------

@lru_cache(maxsize=64)
def _font(size, weight):
    font = ImageFont.truetype(FONTS / "Nunito.ttf", size)
    font.set_variation_by_axes([weight])
    return font


@lru_cache(maxsize=16)
def _japanese(size):
    return ImageFont.truetype(FONTS / "NotoSansJP-Bold.ttf", round(size * 0.92))


@lru_cache(maxsize=4096)
def _has(name, char):
    font = _font(20, 700) if name == "main" else _japanese(20)
    return char.isspace() or bytes(font.getmask(char)) != bytes(font.getmask("\U0010ffff"))


def _runs(text, size, weight):
    """[(piece, font)], switching font for characters Nunito doesn't have"""
    runs = []
    for char in text:
        if _has("main", char):
            font = _font(size, weight)
        elif _has("japanese", char):
            font = _japanese(size)
        else:
            continue  # emoji and such, which would only show as boxes
        if runs and runs[-1][1] is font:
            runs[-1][0] += char
        else:
            runs.append([char, font])
    return runs


def text_width(text, size, weight=700):
    return sum(font.getlength(piece) for piece, font in _runs(text, size, weight))


def shorten(text, size, weight, width):
    """The text, cut with … if it's wider than width"""
    text = re.sub(r"[\r\n\t\v\f]+", " ", str(text or "Unknown")).strip()
    if text_width(text, size, weight) <= width:
        return text
    while text and text_width(text + "…", size, weight) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def fit(text, size, smallest, width):
    """The biggest text size, down to smallest, that fits the width"""
    while size > smallest and text_width(str(text), size, 900) > width:
        size -= 2
    return size


def draw_text(draw, xy, text, size, weight=700, fill=WHITE, align="left"):
    """xy is on the text's baseline. Returns the width."""
    x, y = xy
    width = text_width(text, size, weight)
    x -= {"left": 0, "center": width / 2, "right": width}[align]
    for piece, font in _runs(text, size, weight):
        draw.text((x, y), piece, fill=fill, font=font, anchor="ls")
        x += font.getlength(piece)
    return width


# --- Shapes ----------------------------------------------------------------

@lru_cache(maxsize=64)
def rounded_mask(size, radius):
    """Smooth corners: Pillow draws hard edges, so it's drawn bigger and shrunk"""
    big = Image.new("L", (size[0] * 4, size[1] * 4))
    ImageDraw.Draw(big).rounded_rectangle([0, 0, big.width - 1, big.height - 1], radius * 4, fill=255)
    return big.resize(size, Image.LANCZOS)


def panel(card, box, radius, color, opacity=1.0):
    x, y, width, height = (round(v) for v in box)
    if width < 1 or height < 1:
        return
    mask = rounded_mask((width, height), min(radius, width // 2, height // 2))
    if opacity < 1:
        mask = mask.point(lambda v: round(v * opacity))
    card.paste(color, (x, y, x + width, y + height), mask)


def picture(card, image, xy, radius):
    card.paste(image, (round(xy[0]), round(xy[1])), rounded_mask(image.size, radius))


def avatar(card, draw, image, name, xy, size, color, ring=6):
    """A round picture with a coloured ring, or the name's first letter when there's no picture"""
    x, y = xy
    panel(card, (x - ring, y - ring, size + 2 * ring, size + 2 * ring), 200, color)
    if image:
        picture(card, image, xy, 200)
    else:
        panel(card, (x, y, size, size), 200, TOP)
        draw_text(draw, (x + size / 2, y + size * 0.67), name[:1].upper(), round(size * 0.48), 900, color, "center")


def country_line(card, draw, profile, flag, x, y, align="left"):
    """The flag, then the rank in that country"""
    place = profile["country"] if profile["country"] != "XX" else "Unknown country"
    if profile.get("countryRank"):
        place = f"#{profile['countryRank']:,} in {place}"
    if align == "center":
        x -= (text_width(place, 27) + (FLAG[0] + 12 if flag else 0)) / 2
    if flag:
        picture(card, flag, (x, y - 23), 6)
        x += FLAG[0] + 12
    draw_text(draw, (x, y), place, 27, 700, SOFT)


def pill(card, draw, xy, label, color, align="left", text=WHITE):
    """A rounded label, 50 high. Returns its width."""
    width = text_width(label, 27, 900) + 36
    x = xy[0] - width if align == "right" else xy[0]
    panel(card, (x, xy[1], width, 50), 25, color, 0.9)
    draw_text(draw, (x + 18, xy[1] + 34), label, 27, 900, text)
    return width


def cover_tile(card, image, xy, size):
    if image:
        # Faded towards the theme, so text stays readable on bright covers
        picture(card, Image.blend(image, Image.new("RGB", size, (16, 16, 32)), 0.7), xy, 18)
    else:
        panel(card, (*xy, *size), 18, (42, 42, 62))


def cover_header(card, image, size):
    """A map's cover along the top, dark enough for text and fading into the background"""
    if image:
        fade = Image.linear_gradient("L").resize(size).point(lambda v: round(255 * (1 - (v / 255) ** 3)))
        card.paste(Image.blend(image, Image.new("RGB", size, (16, 16, 32)), 0.62), (0, 0), fade)


def rgb(value):
    return value >> 16, value >> 8 & 255, value & 255


def background(size):
    """The dark theme with a pink glow on the left and a blue one on the right"""
    small = (size[0] // 8, size[1] // 8)  # blurry anyway, so it's made small
    card = Image.composite(Image.new("RGB", small, BOTTOM), Image.new("RGB", small, TOP),
                           Image.linear_gradient("L").resize(small))
    for color, x in ((PINK, 0.1), (BLUE, 0.9)):
        glow = Image.new("L", small)
        cx, cy, r = small[0] * x, small[1] * 0.12, small[0] * 0.24
        ImageDraw.Draw(glow).ellipse([cx - r, cy - r, cx + r, cy + r], fill=95)
        card.paste(color, (0, 0, *small), glow.filter(ImageFilter.GaussianBlur(small[0] / 9)))
    return card.resize(size, Image.BICUBIC)
