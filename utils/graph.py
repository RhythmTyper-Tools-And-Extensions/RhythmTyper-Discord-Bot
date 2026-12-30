import math
from datetime import date

from PIL import Image, ImageDraw

from utils import canvas as c

_SCALE = 3  # drawn bigger and shrunk, for smooth lines
_LEFT, _RIGHT, _TOP, _BOTTOM = 92, 14, 12, 40


def draw_rank_graph(card, draw, box, history):
    """A player's rank over time. history is [{date, rank}], oldest first. False if there's too little of it"""
    points = [(date.fromisoformat(h["date"]).toordinal(), h["rank"]) for h in history if h.get("rank")]
    if len(points) < 2:
        return False
    left, top = box[0] + _LEFT, box[1] + _TOP
    width, height = box[2] - _LEFT - _RIGHT, box[3] - _TOP - _BOTTOM
    first, last = points[0][0], points[-1][0]
    best, worst = min(r for _, r in points), max(r for _, r in points)
    # Going from #20 to #10 is as big a deal as from #2,000 to #1,000, so the scale is logarithmic
    span = math.log(worst / best) or 1

    def x(day):
        return (day - first) / max(last - first, 1) * width

    def y(rank):
        return math.log(rank / best) / span * height

    marks = []
    for rank in (best, worst, round(math.sqrt(best * worst))):
        if all(abs(y(rank) - y(other)) >= 30 for other in marks):
            marks.append(rank)
            c.panel(card, (left, top + y(rank), width, 1), 0, c.WHITE, 0.14)
            c.draw_text(draw, (left - 14, top + y(rank) + 8), f"#{rank:,}", 23, 700, c.MUTED, "right")
    for day, align in ((first, "left"), (last, "right")):
        c.draw_text(draw, (left + x(day), box[1] + box[3] - 4), date.fromordinal(day).strftime("%d %b %Y").lstrip("0"),
                    23, 700, c.MUTED, align)

    pad, s = 10, _SCALE  # room for the line's thickness and the end dot
    size = (round(width) + 2 * pad, round(height) + 2 * pad)
    line = [((x(day) + pad) * s, (y(rank) + pad) * s) for day, rank in points]
    end_x, end_y = line[-1]

    def layer(paint, color):
        mask = Image.new("L", (size[0] * s, size[1] * s))
        paint(ImageDraw.Draw(mask))
        card.paste(color, (round(left) - pad, round(top) - pad), mask.resize(size, Image.LANCZOS))

    floor = (height + pad) * s
    layer(lambda d: d.polygon([(line[0][0], floor), *line, (end_x, floor)], fill=30), c.BLUE)
    layer(lambda d: d.line(line, fill=255, width=3 * s, joint="curve"), c.BLUE)
    layer(lambda d: d.ellipse([end_x - 7 * s, end_y - 7 * s, end_x + 7 * s, end_y + 7 * s], fill=255), c.WHITE)
    return True
