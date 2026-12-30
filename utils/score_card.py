"""The image /recent answers with"""
from PIL import Image, ImageDraw

import config
from utils import canvas as c, fmt, mods as modlib, pp as ppmath
from utils.views import Card

WIDTH, HEIGHT, MARGIN = 1200, 640, 44
COVER = (WIDTH, 372)
# The game's own result screen colours
HITS = (("Perfect", "perfect", (74, 222, 128)), ("Good", "good", (250, 204, 21)),
        ("Ok", "ok", (251, 146, 60)), ("Miss", "miss", (239, 68, 68)))


def _rgb(value):
    return value >> 16, value >> 8 & 255, value & 255


def _header(card, draw, profile, avatar, play, map_data, difficulty, notes):
    c.avatar(card, draw, avatar, profile["username"], (MARGIN + 4, 32), 68, c.PINK, ring=4)
    x = MARGIN + 92
    name = c.draw_text(draw, (x, 78), c.shorten(profile["username"], 34, 900, 380), 34, 900)
    c.draw_text(draw, (x + name + 18, 77), f"#{profile['globalRank'] or 0:,}  {profile['totalPP']:,.0f}pp", 26, 700, c.SOFT)
    right = WIDTH - MARGIN
    if map_data:
        color = _rgb(config.status_colors.get(map_data["status"], config.ACCENT))
        right -= c.pill(card, draw, (right, 42), map_data["status"].title(), color, align="right", text=c.BOTTOM) + 12
    for note in notes:
        right -= c.pill(card, draw, (right, 42), note, (70, 70, 100), align="right") + 12

    room = WIDTH - 2 * MARGIN - 270
    size = 56
    while size > 40 and c.text_width(play["bt"], size, 900) > room:
        size -= 2
    c.draw_text(draw, (MARGIN, 190), c.shorten(play["bt"], size, 900, room), size, 900)
    credit = play["ba"] + (f", mapped by {map_data['mapper']}" if map_data else "")
    c.draw_text(draw, (MARGIN, 234), c.shorten(credit, 28, 700, room), 28, 700, c.SOFT)

    x = MARGIN
    if difficulty:
        x += c.pill(card, draw, (x, 258), f"★ {modlib.stars(difficulty, play['mods']):.2f}", (250, 204, 21), text=c.BOTTOM) + 12
    x += c.pill(card, draw, (x, 258), c.shorten(play["diff"], 27, 900, 420), (70, 70, 100)) + 12
    c.pill(card, draw, (x, 258), modlib.label(play["mods"]), c.BLUE)

    if map_data and difficulty:
        rate = modlib.rate(play["mods"], play.get("modSettings"))
        facts = (f"{fmt.length((difficulty['length'] or fmt.map_length(map_data)) / rate)} long",
                 f"{fmt.number((map_data['bpm'] or 0) * rate)} BPM",
                 f"OD {fmt.number(modlib.od(difficulty, play['mods']))}",
                 f"{ppmath.note_total(play['judgments']):,} notes")
        c.draw_text(draw, (MARGIN, 344), "   ".join(facts), 26, 700, c.SOFT)
    grade = play["gr"] or "?"
    c.draw_text(draw, (WIDTH - MARGIN - 118, 312), grade, 236 if len(grade) < 2 else 176, 900,
                c.GRADES.get(grade, c.MUTED), "center")


def _numbers(card, draw, play, fc, top):
    total = ppmath.note_total(play["judgments"])
    missed = play["judgments"].get("miss")
    cells = (("Performance", fmt.pp(play["pp"]) if play.get("pp") else "No pp", fc and f"{fmt.pp(fc[0])} if FC"),
             ("Accuracy", f"{play['acc']:.2f}%", fc and f"{fc[1]:.2f}% if FC"),
             ("Max combo", f"{play['cb']:,}x", f"of {total:,}" if missed else "Full combo"),
             ("Score", f"{play['sc']:,}", None))
    c.panel(card, (MARGIN, top, WIDTH - 2 * MARGIN, 126), 20, c.WHITE, 0.07)
    step = (WIDTH - 2 * MARGIN) / len(cells)
    for i, (label, value, under) in enumerate(cells):
        x = MARGIN + step * (i + 0.5)
        c.draw_text(draw, (x, top + 35), label, 24, 700, c.MUTED, "center")
        c.draw_text(draw, (x, top + 78), value, 40, 900, align="center")
        if under:
            c.draw_text(draw, (x, top + 109), under, 23, 700, c.SOFT, "center")


def _hits(card, draw, judgments, top):
    counts = [judgments.get(key) or 0 for _, key, _ in HITS]
    shown = [(n, color) for n, (_, _, color) in zip(counts, HITS) if n]
    gap, smallest = 3, 8
    room = WIDTH - 2 * MARGIN - gap * (len(shown) - 1)
    # A single miss still has to be visible, so tiny parts get a minimum width
    widths = [max(smallest, room * n / sum(counts)) for n, _ in shown]
    if widths:
        widths[widths.index(max(widths))] -= sum(widths) - room
    x = MARGIN
    for width, (_, color) in zip(widths, shown):
        c.panel(card, (x, top, width, 16), 4, color)
        x += width + gap
    step = (WIDTH - 2 * MARGIN) / len(HITS)
    for i, (n, (label, _, color)) in enumerate(zip(counts, HITS)):
        text = f"{label}  {n:,}"
        x = MARGIN + step * (i + 0.5) - (c.text_width(text, 28, 800) + 30) / 2
        c.panel(card, (x, top + 40, 18, 18), 9, color)
        c.draw_text(draw, (x + 30, top + 59), text, 28, 800)


def draw_card(profile, play, map_data, difficulty, fc, notes, avatar, cover):
    card = c.background((WIDTH, HEIGHT))
    if cover:
        # Dark enough for the text, fading out into the background
        fade = Image.linear_gradient("L").resize(COVER).point(lambda v: round(255 * (1 - (v / 255) ** 3)))
        card.paste(Image.blend(cover, Image.new("RGB", COVER, (16, 16, 32)), 0.62), (0, 0), fade)
    draw = ImageDraw.Draw(card)
    _header(card, draw, profile, avatar, play, map_data, difficulty, notes)
    _numbers(card, draw, play, fc, 392)
    _hits(card, draw, play["judgments"], 546)
    return card


async def score_card(profile, play, map_data, difficulty, fc, notes=()):
    cover_url = map_data and ((difficulty and difficulty["backgroundUrl"]) or map_data["backgroundImageUrl"])
    avatar, cover = await c.load_images([(profile["profilePictureUrl"], (68, 68)), (cover_url, COVER)])
    image = await c.render(draw_card, profile, play, map_data, difficulty, fc, notes, avatar, cover)
    text = (f"{profile['username']} on {play['ba']} - {play['bt']} [{play['diff']}] {modlib.label(play['mods'])}: "
            f"grade {play['gr']}, {fmt.pp(play['pp']) if play.get('pp') else 'no pp'}, {play['acc']:.2f}%, "
            f"{play['cb']:,}x combo, score {play['sc']:,}, hits {fmt.hits(play['judgments'])}. {', '.join(notes)}")
    return Card(image, "score.png", text, [("Open map", fmt.map_url(play["bid"])), ("Open score", fmt.score_url(play["sid"]))],
                f"Played {fmt.ago(play['at'])}")
