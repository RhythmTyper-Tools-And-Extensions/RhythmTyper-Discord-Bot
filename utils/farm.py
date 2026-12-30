"""Which ranked maps would raise a player's pp the most.

pp only depends on a difficulty's stars with the mod and on how well it's played, so every map can
be judged, played before or not. How well this player does comes from their top plays near those stars.
"""
from dataclasses import dataclass
from statistics import median

from utils import fmt, mods as modlib, pp as ppmath

SPEEDS = {"NM": [], "NC": ["NC"], "HT": ["HT"]}
_NEIGHBOURS = 9  # plays that decide how well someone does at a star level
_ENOUGH = 10  # top plays with a speed mod before it's judged on its own
_REACH = 10  # the hardest few top plays are luck, so this many are left out of what's in reach


@dataclass
class Pick:
    map: dict
    difficulty: dict
    speed: str
    stars: float
    pp: float
    gain: float  # on their total
    now: float  # the pp they already have there


def speed_of(mods):
    return {1.5: "NC", 0.75: "HT"}.get(modlib.rate(mods), "NM")


def difficulty_stars(difficulty, speed):
    """None when the API doesn't know them, which modlib.stars would hide"""
    return difficulty.get("starRating" + ("" if speed == "NM" else speed))


class Skill:
    """What someone gets out of a star level, going by [(stars, share of the full pp, speed)]"""

    def __init__(self, plays):
        self.plays = plays
        hardest = sorted((stars for stars, _, _ in plays), reverse=True)
        self.reach = hardest[min(_REACH, len(hardest) // 4)] if hardest else 0
        self.speeds = [s for s in SPEEDS if s == "NM" or sum(speed == s for _, _, speed in plays) >= _ENOUGH]

    def share(self, stars, speed):
        same = [p for p in self.plays if p[2] == speed]
        near = sorted(same if len(same) >= _ENOUGH else self.plays, key=lambda p: abs(p[0] - stars))[:_NEIGHBOURS]
        return median(share for _, share, _ in near)


def read_skill(top_plays, details):
    """details is what api.map_details gave for the top plays"""
    plays = []
    for play in top_plays:
        difficulty = fmt.find_difficulty((details.get(play["bid"]) or {}).get("difficulties"), play["diff"])
        speed = speed_of(play["mods"])
        stars = difficulty and difficulty_stars(difficulty, speed)
        if stars and play["pp"]:
            plays.append((stars, min(play["pp"] / ppmath.strain_from_stars(stars), 1), speed))
    return Skill(plays)


def find(maps, top_plays, skill, speeds, search, target=None):
    """Picks, best first. `search` holds filters, and they go by the map as it plays with the mod."""
    values = [p["pp"] or 0 for p in top_plays]
    before = ppmath.weighted_total(values)
    owned = {}
    for play in top_plays:
        key = play["bid"], play["diff"]
        owned[key] = max(owned.get(key, 0), play["pp"] or 0)

    picks = {}
    for m in maps:
        for d in m["difficulties"]:
            now = owned.get((m["mapsetId"], d["name"]), 0)
            for speed in speeds:
                stars = difficulty_stars(d, speed)
                if not stars or (not target and stars > skill.reach):
                    continue
                if not search.fits(m, d, SPEEDS[speed]):
                    continue
                worth = ppmath.strain_from_stars(stars) * skill.share(stars, speed)
                if worth <= now or (target and abs(worth - target) > max(target * 0.08, 3)):
                    continue
                rest = list(values)
                if now:
                    rest.remove(now)
                gain = ppmath.weighted_total([*rest, worth]) - before
                best = picks.get(m["mapsetId"])
                if gain >= 0.01 and (not best or gain > best.gain):
                    picks[m["mapsetId"]] = Pick(m, d, speed, stars, worth, gain, now)
    return sorted(picks.values(), key=lambda p: -p.gain)
