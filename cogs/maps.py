import asyncio, re

import discord
from discord.ext import commands

import config
from utils import api, canvas as c, db, farm, fmt, mapsearch, mods as modlib, pp as ppmath, upkeep
from utils.args import MAP_LINK, Args, parse
from utils.checks import begin
from utils.errors import UserError
from utils.list_card import Head, Row, list_card
from utils.map_card import ACCURACIES, map_card
from utils.resolve import player_autocomplete, resolve_player
from utils.views import OwnedView, send_list

BOARD_SORTS = ["score", "pp", "accuracy", "misses"]
HAS_BOARD = ("ranked", "qualified", "loved")
FORMULA_CHANGED = "The game's pp formula just changed, so I can't work this out yet. I check for it by myself, so try again later."
FEW = 5  # with fewer new maps than this, >rec adds ones to improve on


def hardest(map_data):
    return max(map_data["difficulties"], key=lambda d: d["starRating"] or 0, default=None)


def read_filters(text):
    """The filters option of /farm and /recommend, which takes nothing else"""
    search, rest = mapsearch.read(text or "")
    if rest:
        raise UserError(f"I don't know the filter `{rest[:60].replace('`', '')}`. Try `length<1:30 bpm>180`.")
    return search


def aim(pick):
    """What to go for on a farm.Pick, like 182pp at 94.2% FC"""
    return f"{pick.pp:,.0f}pp at {ppmath.accuracy_for(pick.pp, ppmath.strain_from_stars(pick.stars)):.1f}% FC"


def beats(pick, old):
    """From which accuracy the old pp is beaten"""
    return f"over {ppmath.accuracy_for(old, ppmath.strain_from_stars(pick.stars)):.1f}% beats {old:,.0f}pp"


def check_picking(mods, search):
    if search.status or search.sort:
        raise UserError("This only looks at ranked maps, best ones first, so `status` and `sort` do nothing here.")
    if mods and set(mods) & set(modlib.UNRANKED):
        raise UserError("Those mods are unranked, so they give no pp.")


async def pp_table(map_data, difficulty, mods):
    """The pp at each accuracy on the card, or None"""
    if map_data["status"] != "ranked" or not await upkeep.stars_ok():
        return None
    stars = difficulty.get("starRating" + ("NC" if mods else ""))
    return [ppmath.pp_for(ppmath.strain_from_stars(stars), accuracy) for accuracy in ACCURACIES] if stars else None


async def draw_map(map_data, difficulty):
    plain, fast = await asyncio.gather(
        pp_table(map_data, difficulty, []), pp_table(map_data, difficulty, ["NC"])) if difficulty else (None, None)
    return await map_card(map_data, difficulty, [("NM", plain), ("NC", fast)])


def star_span(map_data):
    stars = sorted(d["starRating"] or 0 for d in map_data["difficulties"])
    if not stars:
        return ""
    return f"{stars[0]:.1f}★, " if len(stars) == 1 else f"{stars[0]:.1f} to {stars[-1]:.1f}★, "


class MapView(OwnedView):
    """The map card, with menus for its difficulties and the other search results"""

    def __init__(self, owner_id, channel_id, maps, map_data, difficulty, pick=hardest):
        super().__init__(owner_id)
        self.channel_id, self.maps = channel_id, maps
        self.map, self.difficulty, self.pick = map_data, difficulty, pick
        self._build()

    def _build(self):
        self.clear_items()
        if len(self.maps) > 1:
            self._menu("Results", self._pick_map, [
                discord.SelectOption(label=m["songName"][:100] or "Untitled", value=m["mapsetId"],
                                     description=f"{star_span(m)}{m['status']}, {m['artistName']}, by {m['mapper']}"[:100],
                                     default=m["mapsetId"] == self.map["mapsetId"]) for m in self.maps[:25]])
        difficulties = sorted(self.map["difficulties"], key=lambda d: -(d["starRating"] or 0))[:25]
        if len(difficulties) > 1:
            self._menu("Difficulty", self._pick_difficulty, [
                discord.SelectOption(label=(d["name"] or "Unnamed")[:100], value=d["id"],
                                     description=f"{d['starRating'] or 0:.2f}★ • OD {fmt.number(d['overallDifficulty'])}",
                                     default=d is self.difficulty) for d in difficulties])
        self.add_item(discord.ui.Button(label="Play", url=fmt.map_url(self.map["mapsetId"])))
        self.add_item(discord.ui.Button(label="Download", url=f"{config.API_URL}/downloadMap/{self.map['mapsetId']}"))
        if self.map["audioPreviewUrl"]:
            self.add_item(discord.ui.Button(label="Preview song", url=self.map["audioPreviewUrl"]))

    def _menu(self, placeholder, callback, options):
        select = discord.ui.Select(placeholder=placeholder, options=options)

        async def picked(interaction):
            await interaction.response.defer()
            callback(select.values[0])
            await self._show(interaction)
        select.callback = picked
        self.add_item(select)

    def _pick_map(self, map_id):
        self.map = next(m for m in self.maps if m["mapsetId"] == map_id)
        self.difficulty = self.pick(self.map)

    def _pick_difficulty(self, difficulty_id):
        self.difficulty = next(d for d in self.map["difficulties"] if d["id"] == difficulty_id)

    async def _show(self, interaction):
        self.remember()
        card = await draw_map(self.map, self.difficulty)
        self._build()
        # attachments=[] takes the old picture off
        await interaction.edit_original_response(**card.message(), content=None, attachments=[], view=self)

    def remember(self):
        db.set_channel_map(self.channel_id, self.map["mapsetId"], self.difficulty and self.difficulty["name"])


async def send_map(ctx, maps, difficulty_name=None, note=None, pick=hardest):
    maps = maps[:25]  # what fits in the menu
    map_data = maps[0]
    difficulty = fmt.find_difficulty(map_data["difficulties"], difficulty_name) if difficulty_name else None
    difficulty = difficulty or pick(map_data)
    view = MapView(ctx.author.id, ctx.channel.id, maps, map_data, difficulty, pick)
    view.remember()
    card = await draw_map(map_data, difficulty)
    card.content = note
    view.sent = await ctx.respond(**card.message(), view=view)


class Maps(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message):
        """Any map link in chat becomes the channel's map, so >c works on it"""
        if message.author.id == self.bot.user.id:
            return
        found = MAP_LINK.search(message.content or "")
        if found:
            db.set_channel_map(message.channel.id, found.group(1))

    # --- map ---------------------------------------------------------------

    @commands.slash_command(name="map", description="Find a map, or show the last one in this channel")
    @discord.option("search", str, description="Song, artist, mapper, tag, map link, or filters like bpm>180 length<1:30", required=False)
    @discord.option("min_stars", float, description="Has a difficulty at least this hard", min_value=0, max_value=100, required=False)
    @discord.option("max_stars", float, description="Has a difficulty at most this hard", min_value=0, max_value=100, required=False)
    @discord.option("status", str, description="Only maps with this status", choices=mapsearch.STATUSES, required=False)
    @discord.option("sort", str, description="How to order them", choices=list(mapsearch.SORTS), required=False)
    async def map_slash(self, ctx, search=None, min_stars=None, max_stars=None, status=None, sort=None):
        found, text = mapsearch.read(search or "")
        if min_stars is not None:
            found.limit("stars", ">", min_stars)
        if max_stars is not None:
            found.limit("stars", "<", max_stars)
        found.status, found.sort = status or found.status, sort or found.sort
        link = MAP_LINK.search(text)
        await self._map(ctx, Args([text] if text else [], map_id=link and link.group(1)), found)

    @commands.command(name="map", aliases=["m", "search"])
    async def map_prefix(self, ctx, *, text=""):
        found, text = mapsearch.read(text)
        args = parse(text)
        # Searches can hold small numbers, which other commands read as an index
        if not args.map_id and not args.difficulty:
            args = Args([text] if text else [])
        await self._map(ctx, args, found)

    async def _map(self, ctx, args, search):
        await begin(ctx)
        if args.map_id:
            return await send_map(ctx, [await api.get_map(args.map_id)], args.difficulty)
        if not args.text and not search.filtered:
            last = db.get_channel_map(ctx.channel.id)
            if not last:
                raise UserError(f"Say what to search for, like `{config.PREFIX}map kizuna` or `{config.PREFIX}map stars>6 bpm>180`.")
            return await send_map(ctx, [await api.get_map(last["map_id"])], args.difficulty or last["difficulty"])
        search.text = args.text or ""
        maps, note = await mapsearch.find(search)
        if not maps:
            what = f" for **{fmt.escape(search.text, 80)}**" if search.text else ""
            raise UserError(f"No maps found{what}{' with those filters' if search.filtered else ''}.")
        await send_map(ctx, maps, args.difficulty, note, search.pick)

    # --- map leaderboard ---------------------------------------------------

    @commands.slash_command(name="mapleaderboard", description="The leaderboard of the last map in this channel")
    @discord.option("difficulty", str, description="Difficulty name", required=False)
    @discord.option("mods", str, description="Only scores with these mods, like NC or NM", required=False)
    @discord.option("sort", str, description="What to rank by", choices=BOARD_SORTS, default="score")
    @discord.option("map", str, description="A map link, if not the last map", required=False)
    async def maplb_slash(self, ctx, difficulty=None, mods=None, sort="score", map=None):
        args = parse(map or "")
        if map and not args.map_id:
            raise UserError("That doesn't look like a RhythmTyper map link.")
        args.difficulty, args.sort, args.mods = difficulty, sort, modlib.parse(mods) if mods else None
        await self._board(ctx, args)

    @commands.command(name="mapleaderboard", aliases=["mlb", "maplb"])
    async def maplb_prefix(self, ctx, *, text=""):
        args = parse(text)
        args.difficulty = args.difficulty or args.text
        await self._board(ctx, args)

    async def _board(self, ctx, args):
        sort = {"acc": "accuracy", "miss": "misses"}.get(args.sort, args.sort or "score")
        if sort not in BOARD_SORTS:
            raise UserError(f"I can sort by {', '.join(f'`{s}`' for s in BOARD_SORTS)}.")
        if args.mods and set(args.mods) & set(modlib.UNRANKED):
            raise UserError("Those mods are unranked, so they're on no leaderboard.")
        await begin(ctx)
        last = db.get_channel_map(ctx.channel.id)
        if not args.map_id and not last:
            raise UserError("No map has come up in this channel yet. Add a map link, or use `/map` first.")
        map_data = await api.get_map(args.map_id or last["map_id"])
        title = f"{fmt.escape(map_data['artistName'], 40)} - {fmt.escape(map_data['songName'], 80)}"
        if map_data["status"] not in HAS_BOARD:
            raise UserError(f"**{title}** isn't ranked, so it has no leaderboard.")

        if args.difficulty:
            difficulty = fmt.find_difficulty(map_data["difficulties"], args.difficulty)
            if not difficulty:
                names = ", ".join(f"`{d['name']}`" for d in map_data["difficulties"])
                raise UserError(f"That map has no difficulty like that. It has {names}."[:1000])
        else:
            name = None if args.map_id else last["difficulty"]
            difficulty = fmt.find_difficulty(map_data["difficulties"], name) if name else None
            difficulty = difficulty or hardest(map_data)
        db.set_channel_map(ctx.channel.id, map_data["mapsetId"], difficulty["name"])

        rows = await api.map_board(map_data["mapsetId"], difficulty["name"],
                                   None if args.mods is None else ",".join(args.mods), sort)
        if not rows:
            raise UserError(f"Nobody has a score like that on **{title}** ［{fmt.escape(difficulty['name'])}］ yet.")
        link = db.get_link(ctx.author.id)

        order = "score" if sort == "score" else {"pp": "pp", "accuracy": "accuracy", "misses": "fewest misses"}[sort]
        head = Head(map_data["songName"], f"{difficulty['name']}  {modlib.stars(difficulty, args.mods or []):.2f}★",
                    f"By {order}" + (f", {modlib.label(args.mods)}" if args.mods is not None else ""),
                    cover=difficulty["backgroundUrl"] or map_data["backgroundImageUrl"],
                    links=[("Open map", fmt.map_url(map_data["mapsetId"]))])

        def row(r):
            missed = r["judgments"].get("miss") or 0
            facts = {"score": f"{r['sc']:,}", "pp": fmt.pp(r["pp"]) if r.get("pp") else "No pp", "accuracy": f"{r['acc']:.2f}%",
                     "misses": f"{missed:,} miss{'es' if missed != 1 else ''}" if missed else "FC"}
            return Row(r["username"], "", f"{modlib.label(r['mods'])}  {fmt.day(r['at'])}", f"#{r['rank']}", facts.pop(sort),
                       "  ".join([*facts.values(), f"{r['cb']:,}x"]), r["gr"] or "?",
                       mine=bool(link and r["uid"] == link["user_id"]), link=fmt.score_url(r["sid"]))

        async def page(items, start):
            return await list_card(head, [row(r) for r in items])
        await send_list(ctx, rows, page)

    # --- recommend ---------------------------------------------------------

    @commands.slash_command(name="recommend", description="New ranked maps that players like you have, or ones to beat your pp on")
    @discord.option("improve", bool, description="Only maps you've played where you could beat your pp", required=False)
    @discord.option("mods", str, description="Which speed to play at. DT counts the same as NC.", choices=["NM", "NC", "DT", "HT"], required=False)
    @discord.option("filters", str, description="Like length<1:30 bpm>180 stars<7", required=False)
    @discord.option("user", str, description="Username or @mention", required=False, autocomplete=player_autocomplete)
    async def recommend_slash(self, ctx, improve=False, mods=None, filters=None, user=None):
        await self._recommend(ctx, user, modlib.parse(mods) if mods else None, read_filters(filters), improve)

    @commands.command(name="recommend", aliases=["rec"])
    async def recommend_prefix(self, ctx, *, text=""):
        search, rest = mapsearch.read(text)
        words = rest.split()
        improve = "improve" in (w.lower() for w in words)
        args = parse(" ".join(w for w in words if w.lower() != "improve"))
        await self._recommend(ctx, args.user, args.mods, search, improve)

    async def _recommend(self, ctx, target, mods, search, improve):
        check_picking(mods, search)
        await begin(ctx)
        if improve and not await upkeep.stars_ok():
            raise UserError(FORMULA_CHANGED)
        user_id = await resolve_player(ctx, target)
        profile, level, ranked = await asyncio.gather(
            api.profile(user_id), api.search_maps(recommendedFor=user_id, status="ranked", limit=1), api.ranked_maps())
        span = level["recommendedRange"]
        best, unplayed = await api.played(user_id, ranked)
        name, speed = profile["username"], None if mods is None else farm.speed_of(mods)

        # Before the first study there's nothing to compare with, and it goes by stars alone
        players = (db.farm_study() or ({}, []))[1]
        liked = farm.liked_by_similar(profile["userId"], profile["topPlays"], players)
        new = [] if improve else farm.suggest(ranked, unplayed, span, liked, search, speed)
        better = []
        if len(new) < FEW and await upkeep.stars_ok():
            skill = farm.read_skill(profile["topPlays"], await api.map_details(p["bid"] for p in profile["topPlays"]))
            if len(skill.plays) >= 5:
                done = farm.only(ranked, lambda m, d: (m["mapsetId"], d["name"]) not in unplayed)
                better = farm.find(done, profile["topPlays"], skill, [speed] if speed else skill.speeds, search, liked=liked)
                if not improve:
                    better = sorted(better, key=lambda p: (p.gain >= 0.5, p.liked), reverse=True)[:FEW - len(new)]
            elif improve:
                raise UserError(f"**{fmt.escape(name)}** needs at least 5 ranked plays first, so I know what they could beat.")
        if not new and not better:
            if search.filtered or mods is not None:
                raise UserError(f"I found no map like that for **{fmt.escape(name)}**. Try other mods or fewer filters.")
            raise UserError(f"I found no map where **{fmt.escape(name)}** would beat their pp right now." if improve
                            else f"**{fmt.escape(name)}** has played every ranked map at their level!")

        def new_row(i, s):
            played = farm.SPEEDS[s.speed] if mods is None else mods
            length = (s.difficulty["length"] or fmt.map_length(s.map)) / modlib.rate(played)
            return Row(s.map["songName"], s.difficulty["name"], f"{modlib.label(played)}  by {s.map['mapper']}" if played else f"by {s.map['mapper']}",
                       str(i), f"{farm.difficulty_stars(s.difficulty, s.speed):.2f}★", f"{fmt.length(length)}  {s.map['playCount']:,} plays",
                       cover=s.difficulty["backgroundUrl"] or s.map["backgroundImageUrl"], link=fmt.map_url(s.map["mapsetId"]))

        def better_row(i, p):
            now = best.get((p.map["mapsetId"], p.difficulty["name"]), p.now)
            return Row(p.map["songName"], p.difficulty["name"], f"{modlib.label(farm.SPEEDS[p.speed] if mods is None else mods)}  {p.stars:.2f}★",
                       str(i), aim(p), (f"+{p.gain:.2f}pp total, " if improve else "played, ") + beats(p, now),
                       cover=p.difficulty["backgroundUrl"] or p.map["backgroundImageUrl"], color=c.BLUE, link=fmt.map_url(p.map["mapsetId"]))

        new, better = new[:25], better[:100]
        rows = [new_row(i, m) for i, m in enumerate(new, 1)] + [better_row(i, p) for i, p in enumerate(better, len(new) + 1)]
        if improve:
            about = f"Maps {name} played and could get more pp on, most total pp first"
        elif better and not new:
            about = f"{name} played everything that fits, so here's what to improve"
        elif liked:
            about = f"New to {name}, and in the top plays of similar players"
        else:
            about = f"Around {max(span['min'], 0):.1f} to {span['max']:.1f}★, going by {name}'s best plays"
        title = ("Maps to improve" if improve else "Maps to try") + (f" {modlib.label(mods)}" if mods is not None else "")
        note = f"{len(better)} map{'s' if len(better) != 1 else ''}" if improve else f"{len(new)} new, {len(better)} to improve" if better else ""
        head = Head(title, about, note, avatar=profile["profilePictureUrl"])

        async def page(items, start):
            return await list_card(head, items)
        await send_list(ctx, rows, page)

    # --- farm --------------------------------------------------------------

    @commands.slash_command(name="farm", description="Farm maps that would raise your pp the most")
    @discord.option("mods", str, description="Which speed to play at. DT counts the same as NC.", choices=["NM", "NC", "DT", "HT"], required=False)
    @discord.option("pp", int, description="Maps worth about this much for you", min_value=1, max_value=2000, required=False)
    @discord.option("filters", str, description="Like length<1:30 bpm>180 stars<7", required=False)
    @discord.option("user", str, description="Username or @mention", required=False, autocomplete=player_autocomplete)
    @discord.option("reset", bool, description="Forget which maps you were already shown", required=False)
    async def farm_slash(self, ctx, mods=None, pp=None, filters=None, user=None, reset=False):
        if reset:
            return await self._farm_reset(ctx)
        await self._farm(ctx, user, modlib.parse(mods) if mods else None, pp, read_filters(filters))

    @commands.command(name="farm", aliases=["f"])
    async def farm_prefix(self, ctx, *, text=""):
        if text.strip().lower() == "reset":
            return await self._farm_reset(ctx)
        search, rest = mapsearch.read(text)
        amount = re.search(r"(?<!\S)(\d{1,4})(?:pp)?(?!\S)", rest, re.I)
        if amount:
            rest = rest[:amount.start()] + rest[amount.end():]
        args = parse(rest)
        await self._farm(ctx, args.user, args.mods, amount and int(amount[1]), search)

    @staticmethod
    async def _farm_reset(ctx):
        db.forget_farm_seen(ctx.author.id)
        await ctx.respond("Done, `farm` starts from the best maps again.")

    async def _farm(self, ctx, target, mods, amount, search):
        check_picking(mods, search)
        if amount is not None and not 1 <= amount <= 2000:
            raise UserError("Give a pp value between 1 and 2000.")
        await begin(ctx)
        if not await upkeep.stars_ok():
            raise UserError(FORMULA_CHANGED)
        studied = db.farm_study()
        if not studied:
            raise UserError("I'm still finding out which maps are farm maps. That takes about 10 minutes after my first start, so try again soon.")
        known, players = studied
        profile = await api.profile(await resolve_player(ctx, target))
        details, maps = await asyncio.gather(api.map_details(p["bid"] for p in profile["topPlays"]), api.ranked_maps())
        skill = farm.read_skill(profile["topPlays"], details)
        name = fmt.escape(profile["username"])
        if len(skill.plays) < 5:
            raise UserError(f"**{name}** needs at least 5 ranked plays first, so I know what fits. `{config.PREFIX}m status=ranked stars<3` has easy ones.")
        speeds = skill.speeds if mods is None else [farm.speed_of(mods)]
        picks = farm.find(maps, profile["topPlays"], skill, speeds, search, amount, known,
                          farm.liked_by_similar(profile["userId"], profile["topPlays"], players))
        if not picks:
            ways = ["other mods"] + ["another pp amount"] * bool(amount) + ["fewer filters"] * bool(search.filtered)
            raise UserError(f"I found no farm map like that which would raise **{name}**'s pp. Try {' or '.join(ways)}, or `{config.PREFIX}rec` for any map.")

        def row(i, p):
            played = farm.SPEEDS[p.speed] if mods is None else mods
            rate = modlib.rate(played)
            length = (p.difficulty["length"] or fmt.map_length(p.map)) / rate
            return Row(p.map["songName"], p.difficulty["name"],
                       f"{modlib.label(played)}  {p.stars:.2f}★  {fmt.length(length)}  {fmt.number(round((p.map['bpm'] or 0) * rate))} BPM",
                       str(i), aim(p), f"+{p.gain:.2f}pp total" + (f", {beats(p, p.now)}" if p.now else ""),
                       cover=p.difficulty["backgroundUrl"] or p.map["backgroundImageUrl"], link=fmt.map_url(p.map["mapsetId"]))

        seen = db.farm_seen(ctx.author.id, profile["userId"])
        fresh = [p for p in picks if p.map["mapsetId"] not in seen]
        if fresh:
            note = f"{len(fresh)} {'left' if len(fresh) < len(picks) else 'map' if len(fresh) == 1 else 'maps'}"
        else:
            db.forget_farm_seen(ctx.author.id, profile["userId"], [p.map["mapsetId"] for p in picks])
            fresh, note = picks, "You saw them all, starting over"
        what = "Maps to farm" + (f" {modlib.label(mods)}" if mods is not None else "") + (f" for {amount:,}pp" if amount else "")
        head = Head(what, f"What would raise {profile['username']}'s total pp the most",
                    note, avatar=profile["profilePictureUrl"])

        async def page(items, start):
            card = await list_card(head, [row(start + i, p) for i, p in enumerate(items, 1)])
            db.add_farm_seen(ctx.author.id, profile["userId"], [p.map["mapsetId"] for p in items])
            return card
        await send_list(ctx, fresh[:100], page)


def setup(bot):
    bot.add_cog(Maps(bot))
