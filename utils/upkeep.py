"""Keeps the bot in step with the game: its pp and star formulas, and the API answers we rely on.

The game publishes the code of both formulas. That code is never run here. The numbers are read out
of it, only if the rest still looks the way we know, and only used once they reproduce real scores.
"""
import re, time
from collections import defaultdict
from statistics import median

from utils import api, farm, fmt, pp
from utils.errors import ApiError
from utils.logger import info, warn

checked_at = None  # when the formulas last passed, for >uptime
_proven = True  # False while our numbers don't give the pp of real scores

# How both formulas end. @names@ are the numbers we read, everything else has to stay the same.
_SPLIT = "let difficultyDensity = objectDifficultySum / drainTime"
_PP_END = """
const acc = scoreData.accuracy / 100
difficultyDensity = Math.pow(difficultyDensity * @scale@, @power@)
const judgmentSum = scoreData.judgmentCounts.perfect + scoreData.judgmentCounts.good + scoreData.judgmentCounts.ok + scoreData.judgmentCounts.miss
let misspenalty = 0
if (judgmentSum > 0) {
    for (let i = 0; i < scoreData.judgmentCounts.miss; ++i) { misspenalty += 1 / (@miss_scale@ * (i + @miss_shift@)) + @miss_flat@ }
    let maxmisspenalty = 0
    for (let i = 0; i < judgmentSum; ++i) { maxmisspenalty += 1 / (@miss_scale@ * (i + @miss_shift@)) + @miss_flat@ }
    misspenalty = 1 - misspenalty / maxmisspenalty
    let objectCountMissNerf = @nerf@ / (judgmentSum + 1 / @nerf_notes@) + @nerf_base@
    return difficultyDensity * Math.pow(acc, @acc_power@) * Math.pow(misspenalty, objectCountMissNerf)
}
return difficultyDensity * Math.pow(acc, @acc_power@) }
"""
_STAR_END = """
if (difficultyDensity > @bend@) { difficultyDensity = @bend@ * Math.pow(difficultyDensity / @bend@, @curve@) }
return difficultyDensity }
"""


async def pp_ok(fresh=False):
    """Whether our pp maths is the game's right now"""
    try:
        return _proven and await api.pp_version(fresh) == pp.formula().pp_version
    except ApiError:
        return False


async def stars_ok(fresh=False):
    """The same for turning stars into pp"""
    try:
        return await pp_ok(fresh) and await api.star_version() == pp.formula().star_version
    except ApiError:
        return False


# --- Reading the formulas --------------------------------------------------

def _plain(code):
    """The code without comments, spaces and semicolons"""
    return re.sub(r"[\s;]+", "", re.sub(r"/\*.*?\*/|//[^\n]*", "", code, flags=re.S))


def _shape(text):
    seen, pattern = set(), ""
    for i, part in enumerate(re.split(r"@(\w+)@", _plain(text))):
        if i % 2 == 0:
            pattern += re.escape(part)
        elif part in seen:
            pattern += f"(?P={part})"
        else:
            seen.add(part)
            pattern += rf"(?P<{part}>\d+(?:\.\d+)?|\.\d+)"
    return re.compile(pattern)


_PP_SHAPE, _STAR_SHAPE = _shape(_PP_END), _shape(_STAR_END)


def read_formula(pp_code, star_code, pp_version, star_version):
    """The game's numbers, or None when the pp formula works in a new way.

    star_version is None in the result when only the step from stars to pp can't be read.
    """
    pp_start, _, pp_end = _plain(pp_code).partition(_plain(_SPLIT))
    star_start, _, star_end = _plain(star_code).partition(_plain(_SPLIT))
    found, stars = _PP_SHAPE.fullmatch(pp_end), _STAR_SHAPE.fullmatch(star_end)
    if not found:
        return None
    numbers = {k: float(v) for k, v in found.groupdict().items()}
    if stars and pp_start == star_start:
        numbers.update({k: float(v) for k, v in stars.groupdict().items()})
    else:
        star_version = None
    if not all(numbers.values()):
        return None  # a zero would only divide by zero later
    return pp.Formula(pp_version, star_version, **numbers, top_weight=pp.formula().top_weight)


# --- Proving them on real scores -------------------------------------------

def _agree(pairs, least):
    """Whether at least 9 in 10 of (ours, theirs) are within 1%"""
    pairs = [(ours, theirs) for ours, theirs in pairs if theirs]
    return len(pairs) >= least and sum(abs(a / b - 1) <= 0.01 for a, b in pairs) >= 0.9 * len(pairs)


def read_weight(profiles):
    """How much each next top play counts, worked out from players' totals. None if they disagree."""
    found = []
    for profile in profiles:
        values = [p["pp"] or 0 for p in profile["topPlays"]]
        low, high = 0.5, 1.0
        for _ in range(40):
            middle = (low + high) / 2
            low, high = (middle, high) if pp.weighted_total(values, middle) < profile["totalPP"] else (low, middle)
        found.append(high)
    middle = median(found)
    return round(middle, 4) if all(abs(w - middle) < 0.0005 for w in found) else None


async def _sample():
    """Players from the top to the middle, who between them cover every kind of play"""
    players = [p for p in await api.players() if p["totalPP"] > 0]
    spots = sorted({min(int(len(players) * share), len(players) - 1) for share in (0.001, 0.005, 0.02, 0.1)})
    return [await api.profile(players[i]["userId"], fresh=True) for i in spots]


async def _pp_proof():
    """Scores on one difficulty must all lead back to the same strain"""
    map_data = (await api.search_maps(status="ranked", sortBy="playCount", limit=1))["maps"][0]
    hardest = max(map_data["difficulties"], key=lambda d: d["starRating"] or 0)
    groups = defaultdict(list)
    for row in await api.map_board(map_data["mapsetId"], hardest["name"]):
        strain = pp.strain_of(row.get("pp"), row["acc"], row["judgments"])
        if strain:
            groups[farm.speed_of(row["mods"])].append(strain)
    return [(strain, median(group)) for group in groups.values() if len(group) > 2 for strain in group]


async def _star_proof(profiles):
    pairs = []
    for profile in profiles:
        details = await api.map_details(p["bid"] for p in profile["topPlays"])
        for play in profile["topPlays"]:
            difficulty = fmt.find_difficulty((details.get(play["bid"]) or {}).get("difficulties"), play["diff"])
            stars = difficulty and farm.difficulty_stars(difficulty, farm.speed_of(play["mods"]))
            if stars and play["pp"]:
                judged = play["judgments"]
                pairs.append((pp.pp_for(pp.strain_from_stars(stars), play["acc"], judged.get("miss") or 0, pp.note_total(judged)), play["pp"]))
    return pairs


async def check_formulas():
    """Follows the game's formulas. Returns [(key, message)] worth telling the owner."""
    global _proven, checked_at
    versions = await api.pp_version(fresh=True), await api.star_version()
    if not all(versions):
        return [("formula missing", "The game's API doesn't say which pp formula it uses anymore, so pp estimates are hidden.")]
    name, news = " / ".join(versions), []
    ours = pp.formula()
    if (ours.pp_version, ours.star_version) != versions:
        api.forget()  # stars from before the change are no use now
        read = read_formula(*await api.formula_code(), *versions)
        if not read:
            return [(f"formula {name}", f"The game's pp formula changed to {name} and works in a new way, so I can't follow it by myself. "
                                        "pp estimates and `farm` are hidden until `_PP_END` in utils/upkeep.py is updated.")]
        pp.use(read)
        _proven = False  # hidden until the check below passes
        if read.star_version is None:
            news.append((f"stars {name}", f"The game's star formula changed ({name}) in a way I can't follow. `farm` and the pp table on maps are "
                                          "hidden until utils/upkeep.py is updated. The rest still works."))
        elif versions != (pp.BUILT_IN.pp_version, pp.BUILT_IN.star_version):
            news.append((f"followed {name}", f"The game's formulas changed to {name}. I updated myself and my numbers match real scores."))

    profiles = await _sample()
    weight = read_weight(profiles)
    if weight and weight != pp.formula().top_weight:
        pp.use(pp.formula(), top_weight=weight)
        news.append((f"weight {weight}", f"Each next top play now counts {weight:g} times the one before it, so I'm using that for pp totals."))

    fits = _agree(await _pp_proof(), 10)
    if fits and pp.formula().star_version:
        fits = _agree(await _star_proof(profiles), 50)
    _proven = fits
    if not fits:
        warn(f"[Upkeep] Formula {name} doesn't match real scores yet")
        # Right after a change the game may still be working out old scores again
        return [(f"proof {name}", f"My pp numbers for formula {name} don't match real scores, so pp estimates and `farm` are hidden. "
                                  "I keep checking, and they come back by themselves if it was only the game updating old scores.")]
    checked_at = int(time.time())
    info(f"[Upkeep] pp formula {name} matches real scores")
    return news


# --- The API's answers -----------------------------------------------------

_PLAY = ("bid", "bt", "diff", "pp", "acc", "mods", "at", "judgments", "gr", "cb", "sid")
_DIFFICULTY = ("name", "starRating", "starRatingNC", "starRatingHT", "overallDifficulty", "length", "backgroundUrl")


def _need(rows, fields, what):
    if not rows:
        raise LookupError(f"{what} came back empty")
    missing = [f for f in fields if f not in rows[0]]
    if missing:
        raise LookupError(f"{what} lost {', '.join(missing)}")


async def check_api():
    """{part of the API: what's wrong} for everything the commands read"""
    async def players():
        _need(await api.players(), ("userId", "username", "totalPP"), "the player list")

    async def profile():
        found = await api.profile((await api.players())[0]["userId"])
        _need([found], ("userId", "username", "globalRank", "totalPP", "topPlays", "profilePictureUrl"), "a profile")
        _need(found["topPlays"], _PLAY, "a top play")

    async def maps():
        found = (await api.search_maps(status="ranked", sortBy="playCount", limit=1))["maps"]
        _need(found, ("mapsetId", "songName", "mapper", "bpm", "status", "playCount", "difficulties", "backgroundImageUrl"), "a map")
        _need(found[0]["difficulties"], _DIFFICULTY, "a difficulty")
        details = await api.map_details([found[0]["mapsetId"]])
        _need(details[found[0]["mapsetId"]]["difficulties"], ("name", "starRating", "starRatingNC", "backgroundUrl"), "a map's details")
        board = await api.map_board(found[0]["mapsetId"], found[0]["difficulties"][0]["name"])
        _need(board, ("rank", "sid", "uid", "username", "pp", "acc", "sc", "cb", "gr", "mods", "at", "judgments"), "a map's leaderboard")

    async def leaderboards():
        _need(await api.leaderboard(), ("userId", "username", "totalPP", "accuracy", "rankedScore", "country", "profilePictureUrl"), "the leaderboard")
        _need((await api.top_plays_board())[0], ("rank", "mapId", "username", "mapTitle", "difficultyName", "pp", "accuracy", "mods", "playedAt"),
              "the records")

    broken = {}
    for check in (players, profile, maps, leaderboards):
        try:
            await check()
        except ApiError as e:
            broken[check.__name__] = str(e)
        except (LookupError, TypeError, AttributeError) as e:
            broken[check.__name__] = f"{e} is missing" if isinstance(e, KeyError) else str(e)
    return broken
