"""The image /map and the daily map answer with"""
from PIL import ImageDraw

import config
from utils import canvas as c, fmt, mods as modlib
from utils.views import Card

WIDTH, HEIGHT, MARGIN = 1200, 690, 44
COVER = (WIDTH, 310)
LIST = 430
ROW, MOST_ROWS = 46, 7
ACCURACIES = (95, 97, 98, 99, 100)


def _header(card, draw, map_data):
    right, plays = WIDTH - MARGIN, f"{map_data['playCount']:,} plays   {map_data['favoriteCount']:,} favorites"
    c.draw_text(draw, (MARGIN, 72), plays, 27, 700, c.SOFT)
    color = c.rgb(config.status_colors.get(map_data["status"], config.ACCENT))
    right -= c.pill(card, draw, (right, 38), map_data["status"].title(), color, align="right", text=c.BOTTOM) + 12
    if map_data.get("explicit"):
        c.pill(card, draw, (right, 38), "Explicit", (70, 70, 100), align="right")
    room = WIDTH - 2 * MARGIN
    size = c.fit(map_data["songName"], 60, 40, room)
    c.draw_text(draw, (MARGIN, 172), c.shorten(map_data["songName"], size, 900, room), size, 900)
    credit = f"{map_data['artistName']}, mapped by {map_data['mapper']}"
    c.draw_text(draw, (MARGIN, 216), c.shorten(credit, 29, 700, room), 29, 700, c.SOFT)
    facts = f"{fmt.length(fmt.map_length(map_data))} long   {fmt.number(map_data['bpm'])} BPM"
    c.draw_text(draw, (MARGIN, 260), facts, 27, 700, c.SOFT)


def _difficulties(card, draw, difficulties, chosen, box):
    x, y, width, height = box
    c.panel(card, box, 20, c.WHITE, 0.07)
    total = len(difficulties)
    if total > MOST_ROWS:  # one row says how many are left out, and the chosen one is always shown
        at = difficulties.index(chosen)
        start = min(max(at - 2, 0), total - MOST_ROWS + 1)
        difficulties = difficulties[start:start + MOST_ROWS - 1]
    for i, d in enumerate(difficulties):
        top = y + 9 + i * ROW
        if d is chosen:
            c.panel(card, (x + 9, top, width - 18, ROW - 2), 14, c.PINK, 0.85)
        stars = c.draw_text(draw, (x + width - 24, top + 31), f"{modlib.stars(d):.2f}★", 25, 800,
                            c.WHITE if d is chosen else c.SOFT, "right")
        c.draw_text(draw, (x + 24, top + 31), c.shorten(d["name"], 25, 800, width - stars - 64), 25, 800)
    if total > len(difficulties):
        c.draw_text(draw, (x + 24, y + 9 + len(difficulties) * ROW + 31), f"and {total - len(difficulties)} more", 25, 700, c.MUTED)


def _chosen(card, draw, map_data, d, tables, box):
    x, y, width, height = box
    c.panel(card, box, 20, c.WHITE, 0.07)
    x, room = x + 26, width - 52
    c.draw_text(draw, (x, y + 48), c.shorten(d["name"], 34, 900, room), 34, 900)
    at = x
    for label, mods, color, text in (("★", (), (250, 204, 21), c.BOTTOM), ("NC", ("NC",), c.BLUE, c.WHITE), ("HT", ("HT",), (70, 70, 100), c.WHITE)):
        at += c.pill(card, draw, (at, y + 68), f"{label} {modlib.stars(d, mods):.2f}", color, text=text) + 10
    kinds = [f"{d.get(key):,} {name}" for key, name in (
        ("tapCount", "taps"), ("holdCount", "holds"), ("typingCount", "typing"), ("catchCount", "catches")) if d.get(key)]
    facts = "   ".join([f"OD {fmt.number(d['overallDifficulty'])}", f"{d['keyCount']} keys", *kinds])
    c.draw_text(draw, (x, y + 154), facts, c.fit(facts, 25, 17, room), 700, c.SOFT)

    rows = [(name, values) for name, values in tables if values]
    if not rows:
        why = "No scores to work pp out from yet" if map_data["status"] == "ranked" else "Only ranked maps give pp"
        c.draw_text(draw, (x + room / 2, y + 250), why, 27, 700, c.MUTED, "center")
        return
    step = (room - 70) / len(ACCURACIES)
    for i, accuracy in enumerate(ACCURACIES):
        c.draw_text(draw, (x + 70 + step * (i + 1) - 8, y + 210), f"{accuracy}%", 24, 700, c.MUTED, "right")
    c.draw_text(draw, (x, y + 210), "pp", 24, 700, c.MUTED)
    for r, (name, values) in enumerate(rows):
        base = y + 258 + r * 48
        c.draw_text(draw, (x, base), name, 28, 900, c.SOFT)
        for i, value in enumerate(values):
            c.draw_text(draw, (x + 70 + step * (i + 1) - 8, base), f"{value:,.0f}", 32, 900, align="right")


def draw_card(map_data, chosen, tables, cover):
    card = c.background((WIDTH, HEIGHT))
    c.cover_header(card, cover, COVER)
    draw = ImageDraw.Draw(card)
    _header(card, draw, map_data)
    top, height = 318, MOST_ROWS * ROW + 16
    if chosen:
        difficulties = sorted(map_data["difficulties"], key=lambda d: -(d["starRating"] or 0))
        _difficulties(card, draw, difficulties, chosen, (MARGIN, top, LIST, height))
        left = MARGIN + LIST + 18
        _chosen(card, draw, map_data, chosen, tables, (left, top, WIDTH - MARGIN - left, height))
    return card


async def map_card(map_data, chosen, tables):
    """tables is [(mod name, the pp at each of ACCURACIES or None)]"""
    url = (chosen and chosen["backgroundUrl"]) or map_data["backgroundImageUrl"]
    cover, = await c.load_images([(url, COVER)])
    image = await c.render(draw_card, map_data, chosen, tables, cover)
    text = (f"{map_data['artistName']} - {map_data['songName']}, {map_data['status']}, mapped by {map_data['mapper']}, "
            f"{fmt.length(fmt.map_length(map_data))}, {fmt.number(map_data['bpm'])} BPM.")
    if chosen:
        text += f" {chosen['name']}: {modlib.stars(chosen):.2f} stars, OD {fmt.number(chosen['overallDifficulty'])}."
    for name, values in tables:
        if values:
            text += f" {name} pp: " + ", ".join(f"{a}% {v:,.0f}" for a, v in zip(ACCURACIES, values)) + "."
    return Card(image, "map.png", text)
