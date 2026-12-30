"""Which ranked maps would raise a player's pp the most, and which of them are farm maps.

pp only depends on a difficulty's stars with the mod and on how well it's played, so every map can
be judged, played before or not. How well this player does comes from their top plays near those stars.

A farm map is one that far more players have in their top plays than other maps with those stars, or
that people do better on than its stars suggest. Study works that out from a few hundred players.

Players with similar top plays, like osu's Tillerino uses them, decide what /recommend shows and which
farm maps may be a bit above someone's level. /farm itself goes by how much the total would go up.
"""
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from statistics import median

from utils import fmt, mods as modlib, pp as ppmath

SPEEDS = {"NM": [], "NC": ["NC"], "HT": ["HT"]}
_NEIGHBOURS = 9  # plays that decide how well someone does at a star level
_ENOUGH = 10  # top plays with a speed mod before it's judged on its own
_ALIKE = 30  # most similar players whose top plays count
_FADE = 0.97  # how much each next top play says about someone
_STRETCH = 1.1  # how far past their reach a map may be when similar players have it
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
    liked: float = 0  # how much similar players have it in their top plays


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

    def share(self, stars, speed, ease=1):
        """ease is how much more a map gives than its stars suggest, which counts up to what their good plays reach"""
        same = [p for p in self.plays if p[2] == speed]
        near = sorted(same if len(same) >= _ENOUGH else self.plays, key=lambda p: abs(p[0] - stars))[:_NEIGHBOURS]
        shares = sorted(share for _, share, _ in near)
        usual = median(shares)
        return min(usual * ease, max(shares[-2:][0], usual))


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


def chart_order(top_plays):
    """[(map id, difficulty, speed)], best play first"""
    return [(p["bid"], p["diff"], speed_of(p["mods"])) for p in sorted(top_plays, key=lambda p: -(p["pp"] or 0))]


def liked_by_similar(user_id, top_plays, players):
    """{chart: how much the players with the most similar top plays have it in theirs}. players come from a Study."""
    players = [charts for other, charts in players if other != user_id]
    owners = Counter(chart for charts in players for chart in charts)
    # Sharing a map that few others have says more than sharing one that everybody has
    rare = {chart: math.log(1 + len(players) / count) ** 2 for chart, count in owners.items()}
    mine = {chart: _FADE ** i for i, chart in enumerate(chart_order(top_plays)) if chart in rare}

    alike = []
    for charts in players:
        theirs = {chart: _FADE ** i for i, chart in enumerate(charts)}
        shared = sum(weight * theirs[chart] * rare[chart] for chart, weight in mine.items() if chart in theirs)
        if shared:
            alike.append((shared / math.sqrt(sum(w * w * rare[chart] for chart, w in theirs.items())), theirs))
    alike.sort(key=lambda a: -a[0])
    liked = defaultdict(float)
    for likeness, theirs in alike[:_ALIKE]:
        for chart, weight in theirs.items():
            liked[chart] += likeness * weight
    return liked


class Study:
    """Finds the farm maps in many players' top plays"""

    def __init__(self, maps):
        self.maps = {m["mapsetId"]: m for m in maps}
        self.players = []  # (user id, their top plays' charts, best first)
        self._ease = defaultdict(list)  # (map id, difficulty, speed) -> how much better than usual each player did, as logs

    def add(self, profile):
        skill = read_skill(profile["topPlays"], self.maps)
        if len(skill.plays) < 20:
            return
        self.players.append((profile["userId"], chart_order(profile["topPlays"])))
        for play in profile["topPlays"]:
            difficulty = fmt.find_difficulty((self.maps.get(play["bid"]) or {}).get("difficulties"), play["diff"])
            speed = speed_of(play["mods"])
            stars = difficulty and difficulty_stars(difficulty, speed)
            if stars and play["pp"]:
                share = min(play["pp"] / ppmath.strain_from_stars(stars), 1)
                self._ease[play["bid"], play["diff"], speed].append(math.log(share / skill.share(stars, speed)))

    def result(self):
        """{(map id, difficulty, speed): (players who have it in their top plays, how much more pp it gives than usual)}"""
        charts = sorted((difficulty_stars(d, speed), m["mapsetId"], d["name"], speed)
                        for m in self.maps.values() for d in m["difficulties"] for speed in SPEEDS if difficulty_stars(d, speed))
        found = {}
        for i, (stars, *key) in enumerate(charts):
            logs = sorted(self._ease.get(tuple(key), ()))
            if len(logs) < max(4, len(self.players) * 0.03):
                continue
            near = sorted(charts[max(0, i - 60):i + 61], key=lambda c: abs(c[0] - stars))[:60]
            usual = sum(len(self._ease.get(tuple(c[1:]), ())) for c in near) / len(near)
            cut = len(logs) // 10  # the best and worst few would pull the average around
            ease = math.exp(sum(logs[cut:len(logs) - cut]) / (len(logs) + 3))
            popular = len(logs) / max(usual, 0.5)
            if (popular >= 1.8 and ease >= 0.97) or (popular >= 1 and ease >= 1.08):
                found[tuple(key)] = len(logs), ease
        return found


def only(maps, wanted):
    """The maps with just the difficulties that wanted(map, difficulty) accepts, without the empty ones"""
    kept = [{**m, "difficulties": [d for d in m["difficulties"] if wanted(m, d)]} for m in maps]
    return [m for m in kept if m["difficulties"]]


@dataclass
class Suggestion:
    map: dict
    difficulty: dict
    speed: str  # how similar players mostly have it
    liked: float


def suggest(maps, unplayed, span, liked, search, speed=None):
    """One unplayed difficulty per map: what similar players have first, then the most played ones within span's stars.

    Similar players show what level fits, so theirs can have any stars. On the newest top plays of 213
    players, this got about twice as many right as the most played maps did.
    `search` holds filters, as in find. speed limits it to one, otherwise it's the one similar players use most.
    """
    best = {}
    for m in maps:
        for d in m["difficulties"]:
            if (m["mapsetId"], d["name"]) not in unplayed or not d["starRating"]:
                continue
            by_speed = {s: liked.get((m["mapsetId"], d["name"], s), 0) for s in ([speed] if speed else SPEEDS)
                        if difficulty_stars(d, s) and search.fits(m, d, SPEEDS[s])}
            total = sum(by_speed.values())
            if not total and ((speed or "NM") not in by_speed or not span["min"] <= difficulty_stars(d, speed or "NM") <= span["max"]):
                continue
            found = Suggestion(m, d, max(by_speed, key=by_speed.get), total)
            now = best.get(m["mapsetId"])
            if not now or (total, d["starRating"]) > (now.liked, now.difficulty["starRating"]):
                best[m["mapsetId"]] = found
    return sorted(best.values(), key=lambda s: (-s.liked, -s.map["playCount"]))


def find(maps, top_plays, skill, speeds, search, target=None, known=None, liked=None):
    """Picks, the ones that raise the total the most first. `search` holds filters, and they go by the map as it plays with the mod.

    known is what Study.result gave, to look at farm maps only. With what liked_by_similar gave, maps that
    similar players have may be a bit past what this player usually does.
    """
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
                like = (liked or {}).get((m["mapsetId"], d["name"], speed), 0)
                if not stars or (not target and stars > skill.reach * (_STRETCH if like else 1)):
                    continue
                if not search.fits(m, d, SPEEDS[speed]):
                    continue
                ease = 1
                if known is not None:
                    if (m["mapsetId"], d["name"], speed) not in known:
                        continue
                    ease = known[m["mapsetId"], d["name"], speed][1]
                worth = ppmath.strain_from_stars(stars) * skill.share(stars, speed, ease)
                if worth <= now or (target and abs(worth - target) > max(target * 0.08, 3)):
                    continue
                rest = list(values)
                if now:
                    rest.remove(now)
                gain = ppmath.weighted_total([*rest, worth]) - before
                if gain < 0.01:
                    continue
                pick = Pick(m, d, speed, stars, worth, gain, now, like)
                if m["mapsetId"] not in picks or gain > picks[m["mapsetId"]].gain:
                    picks[m["mapsetId"]] = pick
    return sorted(picks.values(), key=lambda p: -p.gain)
