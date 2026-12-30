"""The image /pp and /whatif answer with: a question about a player and up to three numbers"""
from PIL import ImageDraw

from utils import canvas as c, fmt
from utils.views import Card

WIDTH, MARGIN = 1200, 44


def draw_card(profile, title, cells, note, avatar):
    card = c.background((WIDTH, 416 if note else 372))
    draw = ImageDraw.Draw(card)
    c.avatar(card, draw, avatar, profile["username"], (MARGIN + 4, 38), 92, c.PINK, ring=4)
    x, room = MARGIN + 124, WIDTH - 2 * MARGIN - 124
    size = c.fit(title, 46, 32, room)
    c.draw_text(draw, (x, 84), c.shorten(title, size, 900, room), size, 900)
    now = f"Now #{profile['globalRank'] or 0:,} with {fmt.pp(profile['totalPP'])}"
    c.draw_text(draw, (x, 125), now, 27, 700, c.SOFT)
    top, gap = 172, 18
    width = (WIDTH - 2 * MARGIN - gap * (len(cells) - 1)) / len(cells)
    for i, (label, value, under) in enumerate(cells):
        left = MARGIN + i * (width + gap)
        c.panel(card, (left, top, width, 162), 20, c.WHITE, 0.08)
        middle = left + width / 2
        c.draw_text(draw, (middle, top + 42), label, 26, 700, c.MUTED, "center")
        c.draw_text(draw, (middle, top + 97), value, c.fit(value, 50, 30, width - 40), 900, align="center")
        c.draw_text(draw, (middle, top + 137), under, c.fit(under, 26, 18, width - 30), 700, c.SOFT, "center")
    c.draw_text(draw, (WIDTH / 2, 382), note, 25, 700, c.MUTED, "center")
    return card


async def result_card(profile, title, cells, note=""):
    avatar, = await c.load_images([(profile["profilePictureUrl"], (92, 92))])
    image = await c.render(draw_card, profile, title, cells, note, avatar)
    text = f"{title} " + " ".join(f"{label}: {value} ({under})." for label, value, under in cells) + f" {note}"
    return Card(image, "result.png", text, [("Open profile", fmt.user_url(profile["userId"]))])
