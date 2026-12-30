"""Finding maps: 'stars>6 bpm>180 length<1:30 freedom dive', and guessing at typos"""
import asyncio, re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from utils import api, fmt, mods as modlib
from utils.errors import UserError

STATUSES = ["all", "ranked", "qualified", "loved", "unranked", "custom", "nominated"]
SORTS = {"plays": "playCount", "new": "uploaded", "favorites": "favoriteCount", "stars": "playCount"}
KEYS = ("30", "31", "40", "41")
ON_BOARDS = ("ranked", "qualified", "loved")

_NAMES = {"star": "stars", "sr": "stars", "len": "length", "key": "keys"}
_FILTER = re.compile(r"(?<!\S)(stars?|sr|bpm|length|len|od|keys?|status|sort)(>=|<=|>|<|=|:)(\S+)", re.I)
_SORT_FLAG = re.compile(r"(?<!\S)-s(?:ort)?\s+(\S+)", re.I)
_PAGE, _MOST_PAGES = 50, 6
_TAGS_ONLY = 6


@dataclass
class Search:
    text: str = ""
    status: str | None = None
    sort: str | None = None
    keys: str | None = None
    ranges: dict = field(default_factory=dict)  # stars, bpm, length or od -> [lowest, highest]

    @property
    def filtered(self):
        return bool(self.status or self.sort or self.keys or self.ranges)

    def limit(self, name, sign, value):
        low, high = self.ranges.setdefault(name, [0, float("inf")])
        if sign in ("=", ":"):
            # stars=6 means the sixes, like the game groups them
            low, high = value, value + (0.99 if name == "stars" and value == int(value) else 0)
        elif sign[0] == ">":
            low = max(low, value)
        else:
            high = min(high, value)
        if low > high:
            raise UserError(f"No map can fit that `{name}` range.")
        self.ranges[name] = [low, high]

    def fits(self, map_data, difficulty, mods=()):
        rate = modlib.rate(mods)
        values = {"stars": modlib.stars(difficulty, mods), "od": modlib.od(difficulty, mods) or 0,
                  "bpm": (map_data["bpm"] or 0) * rate, "length": (difficulty["length"] or fmt.map_length(map_data)) / rate}
        return (all(low <= values[name] <= high for name, (low, high) in self.ranges.items())
                and (not self.keys or str(difficulty["keyCount"]) == self.keys))

    def pick(self, map_data):
        """The hardest difficulty that fits the filters"""
        fitting = [d for d in map_data["difficulties"] if self.fits(map_data, d)]
        return max(fitting or map_data["difficulties"], key=lambda d: d["starRating"] or 0, default=None)


def _value(name, text):
    minutes = re.fullmatch(r"(\d{1,2}):(\d\d)", text) if name == "length" else None
    if minutes:
        return int(minutes[1]) * 60 + int(minutes[2])
    if not re.fullmatch(r"\d{1,5}(\.\d+)?", text):
        example = "length<1:30" if name == "length" else f"{name}>6"
        raise UserError(f"`{name}` needs a number, like `{example}`.")
    return float(text)


def read(text, plays=False):
    """Takes the filters out of what someone typed. Returns (Search, what's left)

    plays is for filtering somebody's plays, where -s sorts those and is left alone.
    """
    search = Search()
    for name, sign, value in _FILTER.findall(text):
        name, value = name.lower(), value.rstrip("*★").lower()
        name = _NAMES.get(name, name)
        if plays and name in ("status", "sort"):
            raise UserError(f"`{name}` doesn't work on plays. You can sort them with `-s acc`, for example.")
        if name in ("status", "sort", "keys"):
            setattr(search, name, value)
        else:
            search.limit(name, sign, _value(name, value))
    rest = _FILTER.sub(" ", text)
    flag = None if plays else _SORT_FLAG.search(rest)
    if flag:
        search.sort, rest = flag[1].lower(), _SORT_FLAG.sub(" ", rest)
    for value, options, what in ((search.status, STATUSES, "status"), (search.sort, SORTS, "sort"), (search.keys, KEYS, "keys")):
        if value and value not in options:
            raise UserError(f"`{what}` can be {', '.join(f'`{o}`' for o in options)}.")
    return search, " ".join(rest.split())


def read_filters(text, plays=False):
    """For slash command options that take filters and nothing else"""
    search, rest = read(text or "", plays)
    if rest:
        raise UserError(f"I don't know the filter `{rest[:60].replace('`', '')}`. Try `length<1:30 bpm>180`.")
    return search


def _plain(text):
    return " ".join(re.sub(r"[^\w\s]|_", " ", str(text or "").casefold()).split())


def _distance(map_data, text):
    """How far a result is from what was typed: 0 is the exact title, _TAGS_ONLY matches nothing you can see"""
    title, artist, mapper = (_plain(map_data[k]) for k in ("songName", "artistName", "mapper"))
    wanted, words = _plain(text), _plain(text).split()
    names = _plain(" ".join(d["name"] or "" for d in map_data["difficulties"]))
    tests = (title == wanted, mapper == wanted or artist == wanted, title.startswith(wanted),
             all(w in title for w in words), all(w in f"{title} {artist} {mapper}" for w in words),
             all(w in f"{title} {artist} {mapper} {names}" for w in words))
    return next((i for i, passed in enumerate(tests) if passed), _TAGS_ONLY)


def _likeness(map_data, text):
    title, artist, wanted = _plain(map_data["songName"]), _plain(map_data["artistName"]), _plain(text)
    return max(SequenceMatcher(None, wanted, name).ratio() for name in (title, f"{artist} {title}", f"{title} {artist}"))


async def _guess(text, filters):
    """Maps with a name close to a misspelled one. Looks for the words that may be right, and their first letters."""
    pieces = []
    for word in sorted(_plain(text).split(), key=len, reverse=True)[:4]:
        pieces += [word] if len(word) >= 3 else []
        pieces += [word[:4], word[-4:]] if len(word) >= 6 else []
    pages = await asyncio.gather(*(api.search_maps(**{**filters, "search": p}) for p in dict.fromkeys(pieces[:8])))
    found = {m["mapsetId"]: m for page in pages for m in page["maps"]}
    close = [(m, _likeness(m, text)) for m in found.values()]
    close = sorted((c for c in close if c[1] >= 0.7), key=lambda c: (-c[1], -c[0]["playCount"]))
    return [m for m, _ in close]


async def find(search):
    """(maps, best first, and a note when they're not quite what was asked for)"""
    text, shown = search.text, fmt.escape(search.text, 80)
    filters = {"status": search.status or ("all" if text else "leaderboard"), "limit": _PAGE,
               "sortBy": SORTS[search.sort or "plays"], "keys": search.keys}
    if "stars" in search.ranges:
        low, high = search.ranges["stars"]
        # The API's only star filter. It looks nobody up when the range is given.
        filters |= {"recommendedFor": "guest", "recommendedMin": low, "recommendedMax": min(high, 1000)}

    # The API can't filter by these, so more maps are read and filtered here
    deep = search.sort == "stars" or bool(set(search.ranges) - {"stars"}) or bool(search.keys and search.ranges)

    async def load():
        maps, cursor = [], None
        for _ in range(_MOST_PAGES if deep else 1):
            page = await api.search_maps(**filters, search=text or None, cursor=cursor)
            maps += page["maps"]
            cursor = page.get("nextCursor")
            if not page["hasMore"] or not cursor:
                break
        return fitting(maps)

    def fitting(found):
        return [m for m in found if any(search.fits(m, d) for d in m["difficulties"])] if search.ranges or search.keys else found
    maps, note = await load(), None
    if not maps and filters["status"] == "leaderboard":
        filters["status"] = "all"
        maps, note = await load(), "No ranked map fits that, so here are unranked ones."
    if text:
        distances = {m["mapsetId"]: _distance(m, text) for m in maps}
        if all(d == _TAGS_ONLY for d in distances.values()):
            guesses = fitting(await _guess(text, filters))
            if guesses:
                known = {m["mapsetId"] for m in guesses}
                return guesses + [m for m in maps if m["mapsetId"] not in known], f"Nothing is called **{shown}**, so here's the closest name."
            if maps:
                note = f"Nothing is called **{shown}**, so this goes by tags."
        if not search.sort:
            maps.sort(key=lambda m: (distances[m["mapsetId"]], m["status"] not in ON_BOARDS, -m["playCount"]))
    if search.sort == "stars":
        maps.sort(key=lambda m: -(search.pick(m)["starRating"] or 0) if m["difficulties"] else 0)
    return maps, note
