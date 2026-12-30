"""The images every list answers with: tall rows with covers for plays and maps, slim ones for rankings"""
from dataclasses import dataclass, field

from PIL import ImageDraw

from utils import canvas as c
from utils.views import Card

WIDTH, MARGIN = 1200, 40
INNER = WIDTH - 2 * MARGIN
HEAD, COVER_HEAD = 146, 176
TALL, TALL_GAP, SLIM = 100, 12, 60
PICTURE, SMALL_PICTURE = 88, 42
MEDALS = {"#1": (255, 215, 0), "#2": (200, 205, 215), "#3": (222, 145, 84)}


@dataclass
class Row:
    title: str
    under: str = ""  # cut short when there's no room
    facts: str = ""  # after `under`, never cut
    place: str = ""
    value: str = ""
    under_value: str = ""
    grade: str | None = None
    cover: str | None = None  # picture addresses
    avatar: str | None = None
    flag: str | None = None
    color: tuple | None = None  # a bar along the left edge
    mine: bool = False
    link: str | None = None


@dataclass
class Head:
    title: str
    under: str = ""
    note: str = ""  # on the right
    avatar: str | None = None
    letter: bool = False  # shows the title's first letter when there's no avatar
    flag: str | None = None
    cover: str | None = None
    links: list = field(default_factory=list)


def _head(card, draw, head, avatar, flag, cover):
    c.cover_header(card, cover, (WIDTH, COVER_HEAD + 40))
    x = MARGIN + 4
    if avatar or head.letter:
        c.avatar(card, draw, avatar, head.title, (x, 30), PICTURE, c.PINK, ring=4)
        x += PICTURE + 26
    elif flag:
        c.picture(card, flag, (x, 48), 8)
        x += 78 + 24
    top = 96 if head.cover else 76
    note = c.draw_text(draw, (WIDTH - MARGIN - 4, top), head.note, 26, 700, c.SOFT, "right") if head.note else 0
    room = WIDTH - MARGIN - x - note - 40
    size = c.fit(head.title, 48, 32, room)
    c.draw_text(draw, (x, top), c.shorten(head.title, size, 900, room), size, 900)
    c.draw_text(draw, (x, top + 41), c.shorten(head.under, 27, 700, WIDTH - MARGIN - x), 27, 700, c.SOFT)


def _place(draw, row, x, y, size):
    c.draw_text(draw, (x, y), row.place, size, 900, MEDALS.get(row.place, c.SOFT))


def _tall(card, draw, row, cover, y, places, grades):
    if cover:
        c.cover_tile(card, cover, (MARGIN, y), (INNER, TALL))
    else:
        c.panel(card, (MARGIN, y, INNER, TALL), 18, c.WHITE, 0.07)
    if row.color or row.mine:
        c.panel(card, (MARGIN, y + 20, 7, TALL - 40), 3, row.color or c.PINK)
    x, right = MARGIN + 28, WIDTH - MARGIN - 26
    if places:
        _place(draw, row, x, y + 61, 32)
        x += places + 24
    if grades:
        grade = row.grade or "?"
        c.draw_text(draw, (x + 28, y + 65), grade, 44 if len(grade) < 2 else 36, 900, c.GRADES.get(grade, c.MUTED), "center")
        x += 80
    value = c.draw_text(draw, (right, y + 48), row.value, 35, 900, align="right")
    under = c.draw_text(draw, (right, y + 80), row.under_value, 24, 700, c.SOFT, "right")
    c.draw_text(draw, (x, y + 46), c.shorten(row.title, 30, 800, right - x - value - 30), 30, 800)
    facts = c.text_width(row.facts, 24)
    if row.under:
        x += c.draw_text(draw, (x, y + 80), c.shorten(row.under, 24, 700, right - x - under - facts - 48), 24, 700, c.SOFT) + 18
    c.draw_text(draw, (x, y + 80), row.facts, 24, 700, c.SOFT)


def _slim(card, draw, row, avatar, flag, y, places, columns):
    if row.mine:
        c.panel(card, (MARGIN + 8, y + 4, INNER - 16, SLIM - 8), 14, c.PINK, 0.4)
    x, right, base = MARGIN + 28, WIDTH - MARGIN - 28, y + 40
    _place(draw, row, x, base, 29)
    x += places + 24
    if row.flag:
        if flag:
            c.picture(card, flag, (x, y + 16), 6)
        x += c.FLAG[0] + 18
    if row.avatar is not None:
        c.avatar(card, draw, avatar, row.title, (x, y + 9), SMALL_PICTURE, c.BLUE, ring=0 if avatar else 2)
        x += SMALL_PICTURE + 18
    c.draw_text(draw, (right, base), row.value, 30, 900, align="right")
    c.draw_text(draw, (right - columns[0] - 36, base), row.under_value, 25, 700, c.SOFT, "right")
    room = right - columns[0] - columns[1] - 72 - x
    c.draw_text(draw, (x, base), c.shorten(row.title, 29, 800, room), 29, 800)


def draw_card(head, rows, slim, pictures):
    avatar, flag, cover, *rest = pictures
    top = COVER_HEAD if head.cover else HEAD
    body = SLIM * len(rows) + 16 if slim else (TALL + TALL_GAP) * len(rows) - TALL_GAP
    card = c.background((WIDTH, top + body + 36))
    draw = ImageDraw.Draw(card)
    _head(card, draw, head, avatar, flag, cover)
    places = max((c.text_width(r.place, 29 if slim else 32, 900) for r in rows), default=0)
    if slim:
        c.panel(card, (MARGIN, top, INNER, body), 20, c.WHITE, 0.07)
        columns = (max(c.text_width(r.value, 30, 900) for r in rows), max(c.text_width(r.under_value, 25) for r in rows))
        for i, row in enumerate(rows):
            _slim(card, draw, row, rest[2 * i], rest[2 * i + 1], top + 8 + i * SLIM, places, columns)
    else:
        for i, row in enumerate(rows):
            _tall(card, draw, row, rest[i], top + i * (TALL + TALL_GAP), places, any(r.grade for r in rows))
    return card


async def list_card(head, rows, slim=False):
    wanted = [(head.avatar, (PICTURE, PICTURE)), (head.flag, (78, 52)), (head.cover, (WIDTH, COVER_HEAD + 40))]
    for row in rows:
        wanted += [(row.avatar, (SMALL_PICTURE, SMALL_PICTURE)), (row.flag, c.FLAG)] if slim else [(row.cover, (INNER, TALL))]
    image = await c.render(draw_card, head, rows, slim, await c.load_images(wanted))
    lines = [" ".join(filter(None, (r.place, r.grade, r.title, r.under, r.facts, r.value, r.under_value))) for r in rows]
    links = [(r.place or str(i), r.link) for i, r in enumerate(rows, 1) if r.link]
    return Card(image, "list.png", f"{head.title}. {head.under}. " + "; ".join(lines), links + head.links)
