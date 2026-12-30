"""The image /comparestats answers with"""
import asyncio

from PIL import ImageDraw

from utils import canvas as c, fmt
from utils.flags import flag_url
from utils.views import Card

WIDTH, MARGIN = 1200, 50
AVATAR, TILE = 190, (535, 104)
ROW, STATS_HEIGHT, LEADS = 62, 62 * 5 + 16, 2


def _stats(p1, p2):
    """[(label, text 1, text 2, winner)], where the winner is 0, 1 or None"""
    rows = (
        ("Global rank", "globalRank", lambda v: f"#{v:,}", False),
        ("Performance", "totalPP", lambda v: f"{v:,.0f}pp", True),
        ("Accuracy", "accuracy", lambda v: f"{v:.2f}%", True),
        ("Ranked score", "rankedScore", lambda v: f"{v:,}", True),
        ("Play count", "playCount", lambda v: f"{v:,}", True),
    )
    out = []
    for label, key, show, high_wins in rows:
        a, b = p1[key], p2[key]
        winner = None if show(a) == show(b) else int((b > a) == high_wins)
        out.append((label, show(a), show(b), winner))
    return out


def _leads(comparisons):
    """Each player's biggest pp leads on maps both played"""
    shared = [m for m in comparisons if m["player1"] and m["player2"]]
    shared.sort(key=lambda m: m["difference"]["pp"], reverse=True)
    return ([m for m in shared if m["difference"]["pp"] > 0][:LEADS],
            [m for m in reversed(shared) if m["difference"]["pp"] < 0][:LEADS])


def _player(card, draw, profile, avatar, flag, x, color):
    top = 48
    c.avatar(card, draw, avatar, profile["username"], (x - AVATAR / 2, top), AVATAR, color)

    size = 46
    while size > 28 and c.text_width(profile["username"], size, 900) > 330:
        size -= 2
    c.draw_text(draw, (x, 300), c.shorten(profile["username"], size, 900, 330), size, 900, align="center")

    c.country_line(card, draw, profile, flag, x, 342, "center")


def _score(card, draw, result):
    wins = result["player1Wins"], result["player2Wins"]
    ties = result["ties"]
    total = sum(wins) + ties
    middle = WIDTH / 2
    c.draw_text(draw, (middle, 96), "MAPS WON BY PP", 25, 800, c.MUTED, "center")
    size = 124 if max(wins) < 100 else 96
    c.draw_text(draw, (middle - 34, 212), str(wins[0]), size, 900, c.PINK, "right")
    c.draw_text(draw, (middle + 34, 212), str(wins[1]), size, 900, c.BLUE)
    c.panel(card, (middle - 15, 212 - size * 0.38, 30, 9), 4, c.MUTED)
    note = f"{total:,} map{'s' if total != 1 else ''} in common"
    if ties:
        note += f", {ties} tied"
    c.draw_text(draw, (middle, 268), note, 27, 700, c.SOFT, "center")

    # The same result as one bar, split by share
    y, height, full = 374, 20, WIDTH - 2 * MARGIN
    c.panel(card, (MARGIN, y, full, height), 10, (58, 58, 82))
    if total:
        gap = 6
        left, right = full * wins[0] / total, full * wins[1] / total
        c.panel(card, (MARGIN, y, left - (gap if wins[1] or ties else 0) / 2, height), 10, c.PINK)
        right -= (gap if wins[0] or ties else 0) / 2
        c.panel(card, (MARGIN + full - right, y, right, height), 10, c.BLUE)


def _tile(card, draw, lead, image, x, y, color):
    c.cover_tile(card, image, (x, y), TILE)
    c.panel(card, (x, y + 22, 7, TILE[1] - 44), 3, color)
    gain = f"+{abs(lead['difference']['pp']):.0f}pp"
    gain_width = c.text_width(gain, 31, 900) + 36
    c.panel(card, (x + TILE[0] - gain_width - 22, y + 27, gain_width, 50), 25, color, 0.85)
    c.draw_text(draw, (x + TILE[0] - 40, y + 63), gain, 31, 900, align="right")
    room = TILE[0] - gain_width - 72
    c.draw_text(draw, (x + 28, y + 47), c.shorten(lead["mapTitle"], 29, 800, room), 29, 800)
    c.draw_text(draw, (x + 28, y + 81), c.shorten(lead["difficultyName"], 24, 700, room), 24, 700, c.SOFT)


def draw_card(p1, p2, result, leads, avatars, flags, covers):
    stats_top = 424
    leads_top = stats_top + STATS_HEIGHT + 32
    tiles = max(len(side) for side in leads)
    height = leads_top + (52 + tiles * (TILE[1] + 14) + 26 if tiles else 6)
    card = c.background((WIDTH, height))
    draw = ImageDraw.Draw(card)

    _player(card, draw, p1, avatars[0], flags[0], 220, c.PINK)
    _player(card, draw, p2, avatars[1], flags[1], WIDTH - 220, c.BLUE)
    _score(card, draw, result)

    middle = WIDTH / 2
    c.panel(card, (MARGIN, stats_top, WIDTH - 2 * MARGIN, STATS_HEIGHT), 22, c.WHITE, 0.06)
    for i, (label, left, right, winner) in enumerate(_stats(p1, p2)):
        base = stats_top + ROW * i + 50
        c.draw_text(draw, (middle, base), label, 27, 700, c.MUTED, "center")
        for side, (value, x, align) in enumerate(((left, middle - 170, "right"), (right, middle + 170, "left"))):
            won = winner == side
            if won:
                width = c.text_width(value, 33, 900) + 40
                box_x = x - width + 20 if align == "right" else x - 20
                c.panel(card, (box_x, base - 36, width, 50), 25, (c.PINK, c.BLUE)[side], 0.32)
            c.draw_text(draw, (x, base), value, 33, 900 if won else 700, c.WHITE if won else c.SOFT, align)

    if tiles:
        for side, x, color in ((0, MARGIN, c.PINK), (1, WIDTH - MARGIN - TILE[0], c.BLUE)):
            if leads[side]:
                c.draw_text(draw, (x + 4, leads_top + 32), "BIGGEST LEADS", 25, 800, color)
            for i, lead in enumerate(leads[side]):
                _tile(card, draw, lead, covers[side][i], x, leads_top + 52 + i * (TILE[1] + 14), color)
    return card


async def compare_card(p1, p2, data):
    leads = _leads(data["comparisons"])
    flat = [*leads[0], *leads[1]]
    urls = await asyncio.gather(*(c.map_cover_url(m["mapId"], m["difficultyName"]) for m in flat))
    images = await c.load_images(
        [(p["profilePictureUrl"], (AVATAR, AVATAR)) for p in (p1, p2)]
        + [(flag_url(p["country"]), c.FLAG) for p in (p1, p2)]
        + [(url, TILE) for url in urls])
    covers = images[4:4 + len(leads[0])], images[4 + len(leads[0]):]
    result = data["summary"]
    file = await c.render(draw_card, p1, p2, result, leads, images[:2], images[2:4], covers)

    text = f"{p1['username']} {result['player1Wins']} - {result['player2Wins']} {p2['username']} in maps won by pp. "
    text += ". ".join(f"{label}: {left} and {right}" for label, left, right, _ in _stats(p1, p2))
    return Card(file, "comparestats.png", text, [(p["username"], fmt.user_url(p["userId"])) for p in (p1, p2)])
