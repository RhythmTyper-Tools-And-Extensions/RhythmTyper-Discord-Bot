import asyncio
from collections import Counter

import discord
from discord.ext import commands

from utils import api, canvas as c, db, fmt, mapsearch, mods as modlib, pp as ppmath, upkeep
from utils.args import Args, parse
from utils.checks import begin
from utils.compare_card import compare_card
from utils.errors import NotFound, UserError
from utils.list_card import Head, Row, list_card
from utils.resolve import player_autocomplete, resolve_player
from utils.score_card import score_card
from utils.views import send_card, send_list, send_pages

SORTS = {
    "pp": lambda p: p["pp"] or 0,
    "acc": lambda p: p["acc"],
    "date": lambda p: p["at"],
    "score": lambda p: p["sc"],
    "combo": lambda p: p["cb"],
    "misses": lambda p: p["judgments"].get("miss") or 0,
}
_SORT_NAMES = {"accuracy": "acc", "recent": "date", "new": "date", "miss": "misses"}


def user_option(name="user", description="Username or @mention", required=False):
    return discord.option(name, str, description=description, required=required, autocomplete=player_autocomplete)


def pick_sort(name, default="pp"):
    name = (name or default).lower()
    name = _SORT_NAMES.get(name, name)
    if name not in SORTS:
        raise UserError(f"I can sort by {', '.join(f'`{s}`' for s in SORTS)}.")
    return name


async def score_details(play):
    """(map, difficulty, (pp, accuracy) for an FC), each None when unknown"""
    map_data, difficulty = None, None
    try:
        map_data = await api.get_map(play["bid"])
        difficulty = fmt.find_difficulty(map_data["difficulties"], play["diff"])
    except NotFound:
        pass  # the map was deleted, but the score is still worth showing
    fc = ppmath.if_fc(play["pp"], play["acc"], play["judgments"]) if play.get("pp") and await upkeep.pp_ok() else None
    return map_data, difficulty, fc


async def play_card(profile, play, notes=()):
    """One play in full. `play` uses the profile's short keys (bt, bid, gr, cb...)"""
    return await score_card(profile, play, *await score_details(play), notes)


def play_notes(profile, plays, index):
    """Footer facts about a play in the recent list: which try it was and its place in the top 100"""
    play, notes = plays[index], []
    tries = 0
    for other in plays[index:]:
        if (other["bid"], other["diff"]) != (play["bid"], play["diff"]):
            break
        tries += 1
    if tries > 1:
        notes.append(f"Try #{tries}")
    place = next((i for i, p in enumerate(profile["topPlays"], 1) if p["sid"] == play["sid"]), None)
    if place:
        notes.append(f"Personal best #{place}")
    return notes


def player_head(profile, title, note=""):
    under = f"{title}  #{profile['globalRank'] or 0:,}  {fmt.pp(profile['totalPP'])}"
    return Head(profile["username"], under, note, avatar=profile["profilePictureUrl"], letter=True)


def misses(judgments):
    count = judgments.get("miss") or 0
    return f"{count:,} miss{'es' if count != 1 else ''}" if count else "FC"


def play_row(place, play, details):
    """One play in a list. `details` is what api.map_details gave for all of them"""
    difficulty = fmt.find_difficulty((details.get(play["bid"]) or {}).get("difficulties"), play["diff"])
    star = f"{modlib.stars(difficulty, play['mods']):.2f}★  " if difficulty else ""
    return Row(play["bt"], play["diff"], f"{modlib.label(play['mods'])}  {star}{fmt.day(play['at'])}", f"#{place}",
               fmt.pp(play["pp"]) if play.get("pp") else "No pp", f"{play['acc']:.2f}%  {play['cb']:,}x  {misses(play['judgments'])}",
               play["gr"] or "?", difficulty and difficulty["backgroundUrl"], link=fmt.score_url(play["sid"]))


class Scores(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # --- recent ------------------------------------------------------------

    @commands.slash_command(name="recent", description="A player's latest play")
    @user_option()
    @discord.option("index", int, description="1 is the latest, 2 the one before...", min_value=1, max_value=100, default=1)
    @discord.option("mods", str, description="Only plays with these mods, like NC or NM", required=False)
    async def recent_slash(self, ctx, user=None, index=1, mods=None):
        await self._recent(ctx, Args([user] if user else [], mods=modlib.parse(mods) if mods else None, index=index))

    @commands.command(name="recent", aliases=["rs", "r"])
    async def recent_prefix(self, ctx, *, text=""):
        await self._recent(ctx, parse(text))

    async def _recent(self, ctx, args):
        await begin(ctx)
        profile = await api.profile(await resolve_player(ctx, args.user))
        plays = [p for p in profile["recentPlays"] if args.mods is None or modlib.same(args.mods, p["mods"])]
        if not plays:
            raise UserError(f"{fmt.escape(profile['username'])} has no recent plays like that.")

        async def page(i):
            db.set_channel_map(ctx.channel.id, plays[i]["bid"], plays[i]["diff"])
            notes = play_notes(profile, plays, i) if args.mods is None else ()
            return await play_card(profile, plays[i], notes)
        await send_pages(ctx, page, len(plays), (args.index or 1) - 1)

    # --- top ---------------------------------------------------------------

    @commands.slash_command(name="top", description="A player's best plays")
    @user_option()
    @discord.option("sort", str, description="How to order them", choices=list(SORTS), default="pp")
    @discord.option("mods", str, description="Only plays with these mods, like NC or NM", required=False)
    @discord.option("filters", str, description="Like stars=9 length<1:30 bpm>180", required=False)
    @discord.option("index", int, description="Show just this one", min_value=1, max_value=100, required=False)
    async def top_slash(self, ctx, user=None, sort="pp", mods=None, filters=None, index=None):
        await self._top(ctx, Args([user] if user else [], modlib.parse(mods) if mods else None, index, sort),
                        mapsearch.read_filters(filters, plays=True))

    @commands.command(name="top", aliases=["t", "best"])
    async def top_prefix(self, ctx, *, text=""):
        search, rest = mapsearch.read(text, plays=True)
        await self._top(ctx, parse(rest), search)

    @commands.command(name="recentbest", aliases=["rb"])
    async def recentbest_prefix(self, ctx, *, text=""):
        search, rest = mapsearch.read(text, plays=True)
        args = parse(rest)
        args.sort = "date"
        await self._top(ctx, args, search)

    async def _top(self, ctx, args, search):
        sort = pick_sort(args.sort)
        await begin(ctx)
        profile = await api.profile(await resolve_player(ctx, args.user))
        ranked = [(place, p) for place, p in enumerate(profile["topPlays"], 1)
                  if args.mods is None or modlib.same(args.mods, p["mods"])]
        if search.filtered:
            maps = {m["mapsetId"]: m for m in await api.ranked_maps()}

            def fits(play):
                map_data = maps.get(play["bid"])
                difficulty = map_data and fmt.find_difficulty(map_data["difficulties"], play["diff"])
                return bool(difficulty) and search.fits(map_data, difficulty, play["mods"])
            ranked = [(place, p) for place, p in ranked if fits(p)]
        if not ranked:
            raise UserError(f"{fmt.escape(profile['username'])} has no top plays like that.")
        ranked.sort(key=lambda item: SORTS[sort](item[1]), reverse=sort != "misses")

        if args.index:
            async def one(i):
                place, play = ranked[i]
                db.set_channel_map(ctx.channel.id, play["bid"], play["diff"])
                return await play_card(profile, play, [f"Personal best #{place}"])
            return await send_pages(ctx, one, len(ranked), args.index - 1)

        title = "Best plays" + (f" {modlib.label(args.mods)}" if args.mods is not None else "")
        if sort != "pp":
            title += f", by {sort}"

        async def page(items, start):
            details = await api.map_details(p["bid"] for _, p in items)
            total = len(profile["topPlays"])
            note = f"{len(ranked)} of {total} plays" if len(ranked) < total else f"{total} play{'s' if total != 1 else ''}"
            return await list_card(player_head(profile, title, note), [play_row(place, p, details) for place, p in items])
        await send_list(ctx, ranked, page)

    # --- scores -----------------------------------------------------------

    @commands.slash_command(name="scores", description="A player's scores on the last map in this channel")
    @user_option()
    @discord.option("difficulty", str, description="Difficulty name", required=False)
    @discord.option("map", str, description="A map link, if not the last map", required=False)
    async def scores_slash(self, ctx, user=None, difficulty=None, map=None):
        args = parse(map or "")
        if map and not args.map_id:
            raise UserError("That doesn't look like a RhythmTyper map link.")
        args.words, args.difficulty = [user] if user else [], difficulty
        await self._scores(ctx, args)

    @commands.command(name="scores", aliases=["c", "score"])
    async def scores_prefix(self, ctx, *, text=""):
        await self._scores(ctx, parse(text))

    async def _scores(self, ctx, args):
        await begin(ctx)
        last = db.get_channel_map(ctx.channel.id)
        if not args.map_id and not last:
            raise UserError("No map has come up in this channel yet. Add a map link, or use `/map` first.")
        map_id = args.map_id or last["map_id"]
        wanted = args.difficulty or (None if args.map_id else last["difficulty"])

        user_id = await resolve_player(ctx, args.user)
        profile, map_data = await asyncio.gather(api.profile(user_id), api.get_map(map_id))
        if map_data["status"] not in ("ranked", "qualified", "loved"):
            raise UserError(f"**{fmt.escape(map_data['songName'])}** isn't ranked, so it keeps no scores.")

        if wanted:
            difficulty = fmt.find_difficulty(map_data["difficulties"], wanted)
            if not difficulty:
                names = ", ".join(f"`{d['name']}`" for d in map_data["difficulties"])
                raise UserError(f"That map has no difficulty like that. It has {names}."[:1000])
            choices = [difficulty]
        else:
            choices = sorted(map_data["difficulties"], key=lambda d: -(d["starRating"] or 0))[:5]

        found = await asyncio.gather(*(api.user_scores_on(d["id"], user_id) for d in choices))
        difficulty, scores = next(((d, s) for d, s in zip(choices, found) if s), (choices[0], []))
        db.set_channel_map(ctx.channel.id, map_id, difficulty["name"])
        if not scores:
            raise UserError(f"{fmt.escape(profile['username'])} has no scores on "
                            f"**{fmt.escape(map_data['songName'])}** ［{fmt.escape(difficulty['name'])}］.")
        scores.sort(key=lambda s: (s["pp"] or 0, s["sc"]), reverse=True)

        head = Head(f"{map_data['songName']}", f"{difficulty['name']}, played by {profile['username']}",
                    f"{len(scores)} score{'s' if len(scores) != 1 else ''}",
                    cover=difficulty["backgroundUrl"] or map_data["backgroundImageUrl"], links=[("Open map", fmt.map_url(map_id))])

        async def page(items, start):
            return await list_card(head, [
                Row(f"{modlib.label(s['mods'])}  {modlib.stars(difficulty, s['mods']):.2f}★", "", f"{fmt.hits(s['judgments'])}  {fmt.day(s['at'])}",
                    f"#{start + i}", fmt.pp(s["pp"]) if s.get("pp") else "No pp", f"{s['sc']:,}  {s['acc']:.2f}%  {s['cb']:,}x",
                    s["gr"] or "?", link=fmt.score_url(s["sid"])) for i, s in enumerate(items, 1)])
        await send_list(ctx, scores, page)

    # --- first places ------------------------------------------------------

    @commands.slash_command(name="firsts", description="The maps a player is #1 on")
    @user_option()
    async def firsts_slash(self, ctx, user=None):
        await self._firsts(ctx, Args([user] if user else []))

    @commands.command(name="firsts", aliases=["first", "ones"])
    async def firsts_prefix(self, ctx, *, text=""):
        await self._firsts(ctx, parse(text))

    async def _firsts(self, ctx, args):
        await begin(ctx)
        user_id = await resolve_player(ctx, args.user)
        profile, scores = await asyncio.gather(api.profile(user_id), api.first_places(user_id))
        if not scores:
            raise UserError(f"{fmt.escape(profile['username'])} has no first places yet.")
        scores = sorted(scores, key=lambda s: s["pp"] or 0, reverse=True)

        async def page(items, start):
            details = await api.map_details(s["bid"] for s in items)
            return await list_card(player_head(profile, "First places", f"{len(scores)} in total"),
                                   [play_row(start + i, s, details) for i, s in enumerate(items, 1)])
        await send_list(ctx, scores, page)

    @commands.slash_command(name="snipes", description="First places a player took and lost lately")
    @user_option()
    async def snipes_slash(self, ctx, user=None):
        await self._snipes(ctx, Args([user] if user else []))

    @commands.command(name="snipes", aliases=["snipe", "sniped"])
    async def snipes_prefix(self, ctx, *, text=""):
        await self._snipes(ctx, parse(text))

    async def _snipes(self, ctx, args):
        await begin(ctx)
        profile = await api.profile(await resolve_player(ctx, args.user))
        events = [e for e in profile["recentActivity"] if e.get("type") in ("achieved_first_place", "lost_first_place")]
        if not events:
            raise UserError(f"Nothing has happened to {fmt.escape(profile['username'])}'s first places lately.")
        counts = Counter(e["type"] for e in events)

        def row(e, details):
            took = e["type"] == "achieved_first_place"
            difficulty = fmt.find_difficulty((details.get(e.get("mapId")) or {}).get("difficulties"), e.get("difficultyName"))
            return Row(e.get("mapTitle") or "Unknown", e.get("difficultyName") or "", "", "", "Took #1" if took else "Lost #1",
                       fmt.day(e["timestamp"]) if took else f"to {e.get('takenByUsername') or 'someone'}, {fmt.day(e['timestamp'])}",
                       cover=difficulty and difficulty["backgroundUrl"], color=c.GRADES["A" if took else "F"],
                       link=e.get("mapId") and fmt.map_url(e["mapId"]))

        async def page(items, start):
            details = await api.map_details(e["mapId"] for e in items if e.get("mapId"))
            note = f"{counts['achieved_first_place']} taken, {counts['lost_first_place']} lost"
            return await list_card(player_head(profile, "First place history", note), [row(e, details) for e in items])
        await send_list(ctx, events, page)

    # --- compare ------------------------------------------------------

    @commands.slash_command(name="compare", description="Compare two players' stats and scores")
    @user_option("player", "Who to compare", required=True)
    @user_option("other", "Compare them to this player, instead of to you")
    async def compare_slash(self, ctx, player, other=None):
        await self._compare(ctx, player if other else None, other or player)

    @commands.command(name="compare", aliases=["pc", "cs", "comparestats"])
    async def compare_prefix(self, ctx, first=None, second=None):
        # ">compare a" is me against a, ">compare a b" is a against b
        await self._compare(ctx, first if second else None, second or first)

    async def _compare(self, ctx, first, second):
        if not second:
            raise UserError("Say who to compare with, like `>compare NuzzyBat`, or name two players: `>compare relikOS NuzzyBat`.")
        await begin(ctx)
        id1, id2 = await resolve_player(ctx, first), await resolve_player(ctx, second)
        if id1 == id2:
            raise UserError("Those are the same player.")
        p1, p2, data = await asyncio.gather(api.profile(id1), api.profile(id2), api.compare(id1, id2))
        await send_card(ctx, await compare_card(p1, p2, data))


def setup(bot):
    bot.add_cog(Scores(bot))
