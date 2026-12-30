import asyncio
from collections import Counter

import discord
from discord.ext import commands

import config
from utils import api, db, fmt, mods as modlib, pp as ppmath
from utils.args import Args, parse
from utils.checks import begin
from utils.compare_card import compare_card
from utils.errors import ApiError, NotFound, UserError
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


async def estimates_ok():
    try:
        return await api.pp_version() == ppmath.FORMULA_VERSION
    except ApiError:
        return False


async def score_details(play):
    """(map, difficulty, (pp, accuracy) for an FC), each None when unknown"""
    map_data, difficulty = None, None
    try:
        map_data = await api.get_map(play["bid"])
        difficulty = fmt.find_difficulty(map_data["difficulties"], play["diff"])
    except NotFound:
        pass  # the map was deleted, but the score is still worth showing
    fc = ppmath.if_fc(play["pp"], play["acc"], play["judgments"]) if play.get("pp") and await estimates_ok() else None
    return map_data, difficulty, fc


async def score_embed(profile, play, notes=()):
    """One play in full. `play` uses the profile's short keys (bt, bid, gr, cb...)"""
    map_data, difficulty, fc = await score_details(play)

    judgments, mods = play["judgments"], play["mods"]
    settings = play.get("modSettings")
    total = ppmath.note_total(judgments)

    star = f" [{modlib.stars(difficulty, mods):.2f}★]" if difficulty else ""
    embed = discord.Embed(
        title=f"{fmt.escape(play['ba'], 40)} - {fmt.escape(play['bt'], 80)} ［{fmt.escape(play['diff'], 40)}］{star}",
        url=fmt.map_url(play["bid"]),
        colour=config.status_colors.get(map_data and map_data["status"], config.ACCENT),
    )
    fmt.player_author(embed, profile)

    worth = f"**{fmt.pp(play['pp'])}**" if play.get("pp") else "**No pp**"
    if fc:
        worth += f" ({fmt.pp(fc[0])} for {fc[1]:.2f}% FC)"
    lines = [
        f"{fmt.grade(play['gr'])} **{modlib.label(mods)}** • {play['sc']:,} • **{play['acc']:.2f}%** • {fmt.ago(play['at'])}",
        f"{worth} • **x{play['cb']:,}**/{total:,} • ［{fmt.hits(judgments)}］",
    ]
    if map_data and difficulty:
        rate = modlib.rate(mods, settings)
        lines.append(
            f"`{fmt.length((difficulty['length'] or fmt.map_length(map_data)) / rate)}` • "
            f"`{fmt.number((map_data['bpm'] or 0) * rate)} BPM` • `OD {fmt.number(modlib.od(difficulty, mods))}` • "
            f"`{total:,} notes`"
        )
    embed.description = "\n".join(lines)
    if map_data:
        if map_data["backgroundImageUrl"]:
            embed.set_thumbnail(url=map_data["backgroundImageUrl"])
        embed.set_footer(text=" • ".join([*notes, f"{map_data['status'].title()} map by {map_data['mapper']}"]))
    elif notes:
        embed.set_footer(text=" • ".join(notes))
    return embed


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
            return await score_card(profile, plays[i], *await score_details(plays[i]), notes)
        await send_pages(ctx, page, len(plays), (args.index or 1) - 1)

    # --- top ---------------------------------------------------------------

    @commands.slash_command(name="top", description="A player's best plays")
    @user_option()
    @discord.option("sort", str, description="How to order them", choices=list(SORTS), default="pp")
    @discord.option("mods", str, description="Only plays with these mods, like NC or NM", required=False)
    @discord.option("index", int, description="Show just this one", min_value=1, max_value=100, required=False)
    async def top_slash(self, ctx, user=None, sort="pp", mods=None, index=None):
        await self._top(ctx, Args([user] if user else [], modlib.parse(mods) if mods else None, index, sort))

    @commands.command(name="top", aliases=["t", "best"])
    async def top_prefix(self, ctx, *, text=""):
        await self._top(ctx, parse(text))

    @commands.command(name="recentbest", aliases=["rb"])
    async def recentbest_prefix(self, ctx, *, text=""):
        args = parse(text)
        args.sort = "date"
        await self._top(ctx, args)

    async def _top(self, ctx, args):
        sort = pick_sort(args.sort)
        await begin(ctx)
        profile = await api.profile(await resolve_player(ctx, args.user))
        ranked = [(place, p) for place, p in enumerate(profile["topPlays"], 1)
                  if args.mods is None or modlib.same(args.mods, p["mods"])]
        if not ranked:
            raise UserError(f"{fmt.escape(profile['username'])} has no top plays like that.")
        ranked.sort(key=lambda item: SORTS[sort](item[1]), reverse=sort != "misses")

        if args.index:
            async def one(i):
                place, play = ranked[i]
                db.set_channel_map(ctx.channel.id, play["bid"], play["diff"])
                return await score_embed(profile, play, [f"Personal best #{place}"])
            return await send_pages(ctx, one, len(ranked), args.index - 1)

        title = "Best plays" + (f" {modlib.label(args.mods)}" if args.mods is not None else "")
        if sort != "pp":
            title += f", by {sort}"

        async def page(items, start):
            details = await api.map_details(p["bid"] for _, p in items)
            embed = discord.Embed(title=title, colour=config.ACCENT, description="\n".join(
                f"**#{place}** {fmt.play_line(p, details.get(p['bid']))}" for place, p in items))
            fmt.player_author(embed, profile)
            if profile["profilePictureUrl"]:
                embed.set_thumbnail(url=profile["profilePictureUrl"])
            return embed
        await send_list(ctx, ranked, page)

    # --- compare -----------------------------------------------------------

    @commands.slash_command(name="compare", description="A player's scores on the last map in this channel")
    @user_option()
    @discord.option("difficulty", str, description="Difficulty name", required=False)
    @discord.option("map", str, description="A map link, if not the last map", required=False)
    async def compare_slash(self, ctx, user=None, difficulty=None, map=None):
        args = parse(map or "")
        if map and not args.map_id:
            raise UserError("That doesn't look like a RhythmTyper map link.")
        args.words, args.difficulty = [user] if user else [], difficulty
        await self._compare(ctx, args)

    @commands.command(name="compare", aliases=["c", "scores"])
    async def compare_prefix(self, ctx, *, text=""):
        await self._compare(ctx, parse(text))

    async def _compare(self, ctx, args):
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

        def line(place, s):
            worth = fmt.pp(s["pp"]) if s.get("pp") else "No pp"
            return (
                f"**#{place}** {fmt.grade(s['gr'])} **{modlib.label(s['mods'])}** "
                f"[{modlib.stars(difficulty, s['mods']):.2f}★] • {s['sc']:,} • **{s['acc']:.2f}%**\n"
                f"**{worth}** • x{s['cb']:,} • ［{fmt.hits(s['judgments'])}］ • "
                f"[{fmt.ago(s['at'])}]({fmt.score_url(s['sid'])})"
            )

        async def page(items, start):
            embed = discord.Embed(
                title=f"{fmt.escape(map_data['artistName'], 40)} - {fmt.escape(map_data['songName'], 80)} "
                      f"［{fmt.escape(difficulty['name'], 40)}］",
                url=fmt.map_url(map_id), colour=config.status_colors[map_data["status"]],
                description="\n".join(line(start + i, s) for i, s in enumerate(items, 1)),
            )
            fmt.player_author(embed, profile)
            if map_data["backgroundImageUrl"]:
                embed.set_thumbnail(url=map_data["backgroundImageUrl"])
            embed.set_footer(text=f"{len(scores)} score{'s' if len(scores) != 1 else ''} on this difficulty")
            return embed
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
            embed = discord.Embed(
                title=f"First places ({len(scores)})", colour=0xFFD700,
                description="\n".join(f"**{start + i}.** {fmt.play_line(s, details.get(s['bid']))}"
                                      for i, s in enumerate(items, 1)))
            fmt.player_author(embed, profile)
            return embed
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

        def line(e):
            where = (f"[{fmt.escape(e.get('mapTitle'), 45)}]({fmt.map_url(e.get('mapId'))}) "
                     f"**{fmt.escape(e.get('difficultyName'), 30)}** • {fmt.ago(e['timestamp'])}")
            if e["type"] == "achieved_first_place":
                return f"🟢 Took #1 on {where}"
            return f"🔴 Lost #1 to **{fmt.escape(e.get('takenByUsername'))}** on {where}"

        async def page(items, start):
            embed = discord.Embed(title="First place history", colour=config.ACCENT,
                                  description="\n".join(line(e) for e in items))
            fmt.player_author(embed, profile)
            embed.set_footer(text=f"{counts['achieved_first_place']} taken, {counts['lost_first_place']} lost")
            return embed
        await send_list(ctx, events, page, per_page=8)

    # --- comparestats ------------------------------------------------------

    @commands.slash_command(name="comparestats", description="Compare two players' stats and scores")
    @user_option("player", "The player to compare against", required=True)
    @user_option("other", "Someone else than you")
    async def comparestats_slash(self, ctx, player, other=None):
        await self._comparestats(ctx, other, player)

    @commands.command(name="comparestats", aliases=["cs"])
    async def comparestats_prefix(self, ctx, first=None, second=None):
        # ">cs a" is me against a, ">cs a b" is a against b
        await self._comparestats(ctx, first if second else None, second or first)

    async def _comparestats(self, ctx, first, second):
        if not second:
            raise UserError("Say who to compare with, like `>cs NuzzyBat`.")
        await begin(ctx)
        id1, id2 = await resolve_player(ctx, first), await resolve_player(ctx, second)
        if id1 == id2:
            raise UserError("Those are the same player.")
        p1, p2, data = await asyncio.gather(api.profile(id1), api.profile(id2), api.compare(id1, id2))
        await send_card(ctx, await compare_card(p1, p2, data))


def setup(bot):
    bot.add_cog(Scores(bot))
