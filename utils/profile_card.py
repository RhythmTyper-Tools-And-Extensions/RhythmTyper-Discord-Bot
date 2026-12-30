"""The image /profile answers with"""
import asyncio

from PIL import ImageDraw

from utils import canvas as c, fmt, mods as modlib
from utils.flags import flag_url
from utils.graph import draw_rank_graph
from utils.views import Card

WIDTH, HEIGHT, MARGIN = 1200, 780, 40
AVATAR, PLAY = 176, (440, 104)
GRADES = ("SS", "S", "A", "B", "C", "D")


def _header(card, draw, profile, avatar, flag):
    c.avatar(card, draw, avatar, profile["username"], (MARGIN + 6, 40), AVATAR, c.PINK)
    x, right = MARGIN + AVATAR + 40, WIDTH - MARGIN
    rank = f"#{profile['globalRank']:,}" if profile["globalRank"] else "Unranked"
    rank_width = c.draw_text(draw, (right, 134), rank, 96 if len(rank) < 7 else 78, 900, align="right")
    c.draw_text(draw, (right, 190), f"{profile['totalPP']:,.0f}pp", 46, 900, c.PINK, "right")

    room = right - rank_width - 40 - x
    size = 60
    while size > 36 and c.text_width(profile["username"], size, 900) > room:
        size -= 2
    c.draw_text(draw, (x, 118), c.shorten(profile["username"], size, 900, room), size, 900)
    c.country_line(card, draw, profile, flag, x, 166)
    if profile["createdAt"]:
        joined = fmt.parse_time(profile["createdAt"]).strftime("%d %b %Y").lstrip("0")
        c.draw_text(draw, (x, 206), f"Joined {joined}", 25, 700, c.MUTED)


def _numbers(card, draw, profile, top):
    cells = (("Accuracy", f"{profile['accuracy']:.2f}%"), ("Ranked score", f"{profile['rankedScore']:,}"),
             ("Plays", f"{profile['playCount']:,}"), ("Hours played", f"{profile['playTime'] / 3600:,.0f}"),
             ("Followers", f"{profile['followerCount']:,}"))
    c.panel(card, (MARGIN, top, WIDTH - 2 * MARGIN, 98), 20, c.WHITE, 0.06)
    step = (WIDTH - 2 * MARGIN) / len(cells)
    for i, (label, value) in enumerate(cells):
        x = MARGIN + step * (i + 0.5)
        c.draw_text(draw, (x, top + 37), label, 24, 700, c.MUTED, "center")
        c.draw_text(draw, (x, top + 77), value, 34, 900, align="center")


def _history(card, draw, history, peak, week, box):
    x, y, width, height = box
    c.panel(card, box, 20, c.WHITE, 0.06)
    c.draw_text(draw, (x + 24, y + 42), "Global rank", 26, 800)
    if peak:
        c.draw_text(draw, (x + width - 24, y + 42), f"Peak {peak}", 24, 700, c.SOFT, "right")
    if week:
        c.draw_text(draw, (x + 24, y + 76), f"Last 7 days: {week}", 24, 700, c.SOFT)
    if not draw_rank_graph(card, draw, (x + 14, y + 100, width - 28, height - 116), history):
        c.draw_text(draw, (x + width / 2, y + height / 2 + 20), "No rank history yet", 26, 700, c.MUTED, "center")


def _grades(card, draw, grades, box):
    c.panel(card, box, 20, c.WHITE, 0.06)
    step = (box[2] - 20) / len(GRADES)
    for i, name in enumerate(GRADES):
        x = box[0] + 10 + step * (i + 0.5)
        c.draw_text(draw, (x, box[1] + 45), name, 38, 900, c.GRADES[name], "center")
        c.draw_text(draw, (x, box[1] + 77), f"{grades.get(name.lower()) or 0:,}", 25, 800, c.SOFT, "center")


def _play(card, draw, play, cover, x, y):
    width, height = PLAY
    c.cover_tile(card, cover, (x, y), PLAY)
    c.draw_text(draw, (x + 46, y + 66), play["gr"] or "?", 42 if len(play["gr"] or "") < 2 else 34, 900,
                c.GRADES.get(play["gr"], c.MUTED), "center")
    worth = f"{play['pp'] or 0:,.0f}pp"
    pill = c.pill(card, draw, (x + width - 18, y + 27), worth, c.PINK, align="right")
    room = width - pill - 118
    c.draw_text(draw, (x + 88, y + 46), c.shorten(play["bt"], 27, 800, room), 27, 800)
    c.draw_text(draw, (x + 88, y + 79), f"{modlib.label(play['mods'])}  {play['acc']:.2f}%", 23, 700, c.SOFT)


def draw_card(profile, history, peak, week, avatar, flag, covers):
    card = c.background((WIDTH, HEIGHT))
    draw = ImageDraw.Draw(card)
    _header(card, draw, profile, avatar, flag)
    _numbers(card, draw, profile, 248)
    top, bottom = 364, HEIGHT - 36
    plays = profile["topPlays"][:len(covers)]
    left = WIDTH - 2 * MARGIN - (PLAY[0] + 18 if plays else 0)
    _history(card, draw, history, peak, week, (MARGIN, top, left, bottom - top - 114))
    _grades(card, draw, profile["grades"], (MARGIN, bottom - 98, left, 98))
    if plays:
        x = WIDTH - MARGIN - PLAY[0]
        c.draw_text(draw, (x + 4, top + 32), "Best plays", 26, 800)
        gap = (bottom - top - 48 - 3 * PLAY[1]) / 2
        for i, play in enumerate(plays):
            _play(card, draw, play, covers[i], x, top + 48 + i * (PLAY[1] + gap))
    return card


async def profile_card(profile, history, peak, week):
    """peak is (rank, when) or None, week is text or None"""
    if peak:
        peak = f"#{peak[0]:,} on {fmt.day(peak[1])}"
    best = profile["topPlays"][:3]
    maps = await asyncio.gather(*(c.map_cover_url(p["bid"], p["diff"]) for p in best))
    avatar, flag, *covers = await c.load_images(
        [(profile["profilePictureUrl"], (AVATAR, AVATAR)), (flag_url(profile["country"]), c.FLAG)]
        + [(url, PLAY) for url in maps])
    image = await c.render(draw_card, profile, history, peak, week, avatar, flag, covers)
    text = (f"{profile['username']}: rank #{profile['globalRank'] or 0:,}, {fmt.pp(profile['totalPP'])}, "
            f"{profile['accuracy']:.2f}% accuracy, {profile['playCount']:,} plays. Peak {peak or 'unknown'}. "
            f"Last 7 days: {week or 'unknown'}. Best plays: "
            + "; ".join(f"{p['bt']} {modlib.label(p['mods'])} {fmt.pp(p['pp'])}" for p in best))
    return Card(image, "profile.png", text, [("Open profile", fmt.user_url(profile["userId"]))])
