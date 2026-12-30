"""Client for the public RhythmTyper API.

The server gives each IP two budgets: "read" (200 a minute) and "board" (1000 an HOUR,
which also covers user search). Everything is cached, and identical requests that
overlap share one call, so a busy server can't use the budget up.
"""
import asyncio, time
from collections import OrderedDict

import aiohttp

import config
from utils.errors import ApiError, BadRequest, NotFound
from utils.logger import warn

_TIMEOUT = aiohttp.ClientTimeout(total=10)
_RETRIES = 3
_MAX_CACHED = 200
_STALE_FOR = 3600  # how old an answer may be when the API is down

_session: aiohttp.ClientSession | None = None
_cache: OrderedDict = OrderedDict()  # key -> (stored_at, value)
_in_flight: dict = {}
_blocked_until = {"read": 0.0, "board": 0.0}


_ranked = (0.0, [])  # when it was loaded, and the maps


def _get_session():
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(
            timeout=_TIMEOUT, headers={"User-Agent": "RhythmTyper-Discord-Bot"}
        )
    return _session


async def close_api():
    global _session
    if _session and not _session.closed:
        await _session.close()
    _session = None


def _store(key, value):
    _cache[key] = (time.monotonic(), value)
    _cache.move_to_end(key)
    while len(_cache) > _MAX_CACHED:
        _cache.popitem(last=False)


def _seconds(value, fallback=60.0):
    try:
        return max(1.0, float(value))
    except (TypeError, ValueError):
        return fallback


async def _request(method, path, params, body, bucket):
    wait = _blocked_until[bucket] - time.monotonic()
    if wait > 0:
        raise ApiError(f"RhythmTyper is rate limiting the bot, try again in {int(wait) + 1}s.")

    for attempt in range(1, _RETRIES + 1):
        try:
            async with _get_session().request(
                method, config.API_URL + path, params=params, json=body
            ) as resp:
                if resp.status == 200:
                    return await resp.json()
                if resp.status == 404:
                    raise NotFound("RhythmTyper couldn't find that.")
                if resp.status == 429:
                    wait = _seconds(resp.headers.get("Retry-After") or resp.headers.get("RateLimit-Reset"))
                    _blocked_until[bucket] = time.monotonic() + wait
                    warn(f"[API] Rate limited on {path} for {wait:.0f}s")
                    raise ApiError(f"RhythmTyper is rate limiting the bot, try again in {int(wait) + 1}s.")
                warn(f"[API] {resp.status} for {path} (attempt {attempt})")
                if resp.status < 500:
                    raise BadRequest("RhythmTyper refused that request.")
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            warn(f"[API] {type(e).__name__} for {path} (attempt {attempt}): {e}")
        if attempt < _RETRIES:
            await asyncio.sleep(0.5 * 3 ** (attempt - 1))
    raise ApiError("RhythmTyper isn't responding right now, try again in a bit.")


async def _call(path, params=None, *, ttl, bucket="read", fresh=False, method="GET", body=None):
    params = {k: str(v) for k, v in (params or {}).items() if v is not None}
    key = (path, tuple(sorted(params.items())), repr(body))
    cached = _cache.get(key)
    if cached and not fresh and time.monotonic() - cached[0] < ttl:
        _cache.move_to_end(key)
        return cached[1]

    task = _in_flight.get(key)
    if task is None:
        task = asyncio.ensure_future(_request(method, path, params, body, bucket))
        _in_flight[key] = task
        task.add_done_callback(lambda _: _in_flight.pop(key, None))
    try:
        # Shielded, so one cancelled command doesn't cancel it for the others waiting
        value = await asyncio.shield(task)
    except (NotFound, BadRequest):
        raise
    except ApiError:
        if cached and not fresh and time.monotonic() - cached[0] < _STALE_FOR:
            return cached[1]
        raise
    _store(key, value)
    return value


_MOST = 500  # scores or difficulties the game gives in one answer


# --- Players ---------------------------------------------------------------

async def profile(user_id, fresh=False):
    try:
        return await _call(f"/v2/profile/{user_id}", ttl=20, fresh=fresh)
    except NotFound:
        raise NotFound("That RhythmTyper player doesn't exist anymore.") from None


async def profile_once(user_id):
    """A profile that isn't kept, for going through many players"""
    return await _request("GET", f"/v2/profile/{user_id}", None, None, "read")


async def players():
    """The top 10,000 players by pp, best first: [{userId, username, totalPP}]"""
    return (await _call("/v2/players", {"limit": 10000}, ttl=1800, bucket="board"))["players"]


async def search_users(query, limit=10):
    return await _call("/v2/users/search", {"query": query, "limit": limit}, ttl=300, bucket="board")


async def first_places(user_id):
    return (await _call(f"/v2/user/{user_id}/firstPlaceScores", ttl=120))["scores"]


async def played(user_id, ranked):
    """(best pp by (map id, difficulty name), the ones never played) over the `ranked` maps' difficulties"""
    scores = (await _call(f"/v2/user/{user_id}/bestScores", {"limit": _MOST}, ttl=120, bucket="board"))["scores"]
    best = {(s["mapId"], s["difficultyName"]): s["pp"] or 0 for s in scores}
    if len(scores) < _MOST:
        return best, {(m["mapsetId"], d["name"]) for m in ranked for d in m["difficulties"]} - set(best)
    # They've played more than one answer holds, so the few they haven't are asked for instead
    rest = (await _call(f"/v2/user/{user_id}/unplayedDifficulties", {"limit": _MOST}, ttl=120, bucket="board"))["unplayed"]
    return best, {(d["mapId"], d["difficultyName"]) for d in rest}


async def compare(user1, user2):
    return await _call(f"/v2/compare/{user1}/{user2}", {"limit": 1000}, ttl=120, bucket="board")


# --- Leaderboards ----------------------------------------------------------

# These two boards refuse or clamp offsets over 450, so they're read in whole blocks of
# 50, which also makes most page turns free. A page must not cross two blocks.
_BLOCK = 50


async def leaderboard(offset=0, limit=10, sort="totalPP", country=None):
    start = offset % _BLOCK
    rows = await _call(
        "/v2/leaderboard",
        {"limit": _BLOCK, "offset": offset - start, "sortBy": sort, "country": country},
        ttl=300, bucket="board",
    )
    return rows[start:start + limit]


async def top_plays_board(offset=0, limit=5):
    """(plays, how many the board has)"""
    start = offset % _BLOCK
    data = await _call("/v2/leaderboard/plays", {"limit": _BLOCK, "offset": offset - start}, ttl=300, bucket="board")
    return data["plays"][start:start + limit], data["total"]


async def countries(offset=0, limit=10):
    return await _call("/v2/leaderboard/countries", {"limit": limit, "offset": offset}, ttl=600, bucket="board")


# --- Maps ------------------------------------------------------------------

async def get_map(map_id):
    maps = (await _call("/getMaps", {"mapsetId": map_id}, ttl=300))["maps"]
    if not maps:
        raise NotFound("That map doesn't exist anymore.")
    return maps[0]


async def search_maps(**filters):
    """One page of maps, as {maps, hasMore, nextCursor}. Filters are /getMaps' own names."""
    return await _call("/getMaps", filters, ttl=60)


async def map_details(map_ids):
    """{map_id: {status, difficulties, ...}} for up to 100 maps in one request"""
    ids = sorted(set(map_ids))[:100]
    if not ids:
        return {}
    return await _call("/v2/maps/check-statuses", ttl=600, method="POST", body={"mapsetIds": ids})


async def map_board(map_id, difficulty, mods=None, sort="score", limit=50):
    """mods: None for every mod, "" for no mods, or e.g. "DT,SD" """
    return await _call(
        f"/v2/map/{map_id}/leaderboard",
        {"difficulty": difficulty, "mods": mods, "sort": sort, "limit": limit}, ttl=60,
    )


async def user_scores_on(difficulty_id, user_id):
    try:
        data = await _call(f"/v2/maps/{difficulty_id}/scores/users/{user_id}/all", ttl=20, bucket="board")
    except NotFound:
        return []
    return data["scores"]


async def _formula_version(kind, fresh):
    return ((await _call("/v2/formulas/current", ttl=3600, fresh=fresh)).get(kind) or {}).get("version")


async def pp_version(fresh=False):
    return await _formula_version("pp", fresh)


async def star_version(fresh=False):
    return await _formula_version("starRating", fresh)


async def formula_code():
    """The code of the game's (pp, star) formulas"""
    return [(await _call(f"/v2/formulas/{kind}/current", ttl=0))["code"] for kind in ("pp", "starRating")]


def forget():
    """Drops every kept answer"""
    global _ranked
    _cache.clear()
    _ranked = (0.0, [])


async def ranked_maps():
    """Every ranked map, newest first, kept for half an hour"""
    global _ranked
    if time.monotonic() - _ranked[0] > 1800 or not _ranked[1]:
        maps, cursor = [], None
        while True:
            page = await search_maps(status="ranked", sortBy="rankedDate", limit=50, cursor=cursor)
            maps += page["maps"]
            cursor = page.get("nextCursor")
            if not page["hasMore"] or not cursor:
                break
        _ranked = time.monotonic(), maps
    return _ranked[1]
