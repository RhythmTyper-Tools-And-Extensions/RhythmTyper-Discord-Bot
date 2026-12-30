import asyncio

import discord
from discord.ext import commands

import config
from utils import api, db, fmt, mods as modlib, pp as ppmath
from utils.args import MAP_LINK, Args, parse
from utils.checks import begin
from utils.errors import ApiError, UserError
from utils.resolve import player_autocomplete, resolve_player
from utils.views import OwnedView, send_list

STATUSES = ["all", "ranked", "qualified", "loved", "unranked", "custom", "nominated"]
BOARD_SORTS = ["score", "pp", "accuracy", "misses"]
HAS_BOARD = ("ranked", "qualified", "loved")


def hardest(map_data):
    return max(map_data["difficulties"], key=lambda d: d["starRating"] or 0, default=None)


async def pp_table(map_data, difficulty, mods):
    """'95% 212pp • 98% ...' worked out from the best score with those mods, or None"""
    if map_data["status"] != "ranked":
        return None
    try:
        if await api.pp_version() != ppmath.FORMULA_VERSION:
            return None
        board = await api.map_board(map_data["mapsetId"], difficulty["name"], ",".join(mods), "pp", 1)
    except ApiError:
        return None
    strain = board and ppmath.strain_of(board[0]["pp"], board[0]["acc"], board[0]["judgments"])
    if not strain:
        return None
    return " • ".join(f"{acc}% **{ppmath.pp_for(strain, acc):,.0f}pp**" for acc in (95, 97, 98, 99, 100))


async def map_embed(map_data, difficulty):
    embed = discord.Embed(
        title=f"{fmt.escape(map_data['artistName'], 60)} - {fmt.escape(map_data['songName'], 120)}",
        url=fmt.map_url(map_data["mapsetId"]),
        colour=config.status_colors.get(map_data["status"], config.ACCENT),
    )
    status = map_data["status"].title()
    since = map_data.get(f"{map_data['status']}Date") or map_data["uploadedAt"]
    embed.description = (
        f"**{status}** {fmt.ago(since)} • mapped by [{fmt.escape(map_data['mapper'])}]({fmt.user_url(map_data['mapperId'])})\n"
        f"`{fmt.length(fmt.map_length(map_data))}` • `{fmt.number(map_data['bpm'])} BPM` • "
        f"▶ {map_data['playCount']:,} • ♥ {map_data['favoriteCount']:,}"
    )
    if difficulty:
        kinds = [f"{difficulty.get(key) or 0:,} {name}" for key, name in (
            ("tapCount", "taps"), ("holdCount", "holds"), ("typingCount", "typing"), ("catchCount", "catches"))
            if difficulty.get(key)]
        lines = [
            f"**{modlib.stars(difficulty):.2f}★** • NC {modlib.stars(difficulty, ['NC']):.2f}★ • "
            f"HT {modlib.stars(difficulty, ['HT']):.2f}★",
            f"`OD {fmt.number(difficulty['overallDifficulty'])}` • `{difficulty['keyCount']}K` • {' • '.join(kinds)}",
        ]
        plain, fast = await asyncio.gather(pp_table(map_data, difficulty, []), pp_table(map_data, difficulty, ["NC"]))
        if plain:
            lines.append(f"**NM** {plain}")
        if fast:
            lines.append(f"**NC** {fast}")
        embed.add_field(name=fmt.escape(difficulty["name"], 100), value="\n".join(lines), inline=False)
    others = sorted(map_data["difficulties"], key=lambda d: d["starRating"] or 0)
    if len(others) > 1:
        shown = " • ".join(f"{fmt.escape(d['name'], 25)} {d['starRating'] or 0:.2f}★" for d in others[-12:])
        embed.add_field(name=f"{len(others)} difficulties", value=shown, inline=False)
    if map_data["backgroundImageUrl"]:
        embed.set_image(url=map_data["backgroundImageUrl"])
    return embed


class MapView(OwnedView):
    """The map card, with menus for its difficulties and the other search results"""

    def __init__(self, owner_id, channel_id, maps, map_data, difficulty):
        super().__init__(owner_id)
        self.channel_id, self.maps = channel_id, maps
        self.map, self.difficulty = map_data, difficulty
        self._build()

    def _build(self):
        self.clear_items()
        if len(self.maps) > 1:
            self._menu("Other results", self._pick_map, [
                discord.SelectOption(label=m["songName"][:100] or "Untitled", value=m["mapsetId"],
                                     description=f"{m['artistName']}, by {m['mapper']} ({m['status']})"[:100],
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
        self.difficulty = hardest(self.map)

    def _pick_difficulty(self, difficulty_id):
        self.difficulty = next(d for d in self.map["difficulties"] if d["id"] == difficulty_id)

    async def _show(self, interaction):
        self.remember()
        embed = await map_embed(self.map, self.difficulty)
        self._build()
        await interaction.edit_original_response(embed=embed, view=self)

    def remember(self):
        db.set_channel_map(self.channel_id, self.map["mapsetId"], self.difficulty and self.difficulty["name"])


async def send_map(ctx, maps, difficulty_name=None):
    map_data = maps[0]
    difficulty = fmt.find_difficulty(map_data["difficulties"], difficulty_name) if difficulty_name else None
    difficulty = difficulty or hardest(map_data)
    view = MapView(ctx.author.id, ctx.channel.id, maps, map_data, difficulty)
    view.remember()
    view.sent = await ctx.respond(embed=await map_embed(map_data, difficulty), view=view)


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
    @discord.option("search", str, description="Song, artist, mapper, tag or a map link", required=False)
    @discord.option("status", str, description="Only maps with this status", choices=STATUSES, default="all")
    async def map_slash(self, ctx, search=None, status="all"):
        link = MAP_LINK.search(search or "")
        await self._map(ctx, Args([search] if search else [], map_id=link and link.group(1)), status)

    @commands.command(name="map", aliases=["m"])
    async def map_prefix(self, ctx, *, text=""):
        args = parse(text)
        # Searches can hold small numbers, which other commands read as an index
        if not args.map_id and not args.difficulty:
            args = Args([text] if text else [])
        await self._map(ctx, args)

    async def _map(self, ctx, args, status="all"):
        await begin(ctx)
        if args.map_id:
            return await send_map(ctx, [await api.get_map(args.map_id)], args.difficulty)
        if not args.text:
            last = db.get_channel_map(ctx.channel.id)
            if not last:
                raise UserError("Say what to search for, like `>map kizuna`.")
            return await send_map(ctx, [await api.get_map(last["map_id"])], args.difficulty or last["difficulty"])
        maps = (await api.search_maps(search=args.text, status=status, sortBy="playCount", limit=25))["maps"]
        if not maps:
            raise UserError(f"No maps found for `{args.text[:80]}`.")
        await send_map(ctx, maps, args.difficulty)

    # --- map leaderboard ---------------------------------------------------

    @commands.slash_command(name="maplb", description="The leaderboard of the last map in this channel")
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

    @commands.command(name="maplb", aliases=["mlb", "mapleaderboard"])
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

        def line(r):
            you = " ← you" if link and r["uid"] == link["user_id"] else ""
            worth = f" • **{fmt.pp(r['pp'])}**" if r.get("pp") else ""
            return (f"**#{r['rank']}** {fmt.grade(r['gr'])} [{fmt.escape(r['username'])}]({fmt.score_url(r['sid'])}) "
                    f"{modlib.label(r['mods'])}{you}\n"
                    f"{r['sc']:,} • {r['acc']:.2f}% • x{r['cb']:,}{worth} • {fmt.ago(r['at'])}")

        async def page(items, start):
            embed = discord.Embed(
                title=f"{title} ［{fmt.escape(difficulty['name'], 40)}］ [{modlib.stars(difficulty, args.mods or []):.2f}★]",
                url=fmt.map_url(map_data["mapsetId"]), colour=config.status_colors[map_data["status"]],
                description="\n".join(line(r) for r in items))
            if map_data["backgroundImageUrl"]:
                embed.set_thumbnail(url=map_data["backgroundImageUrl"])
            mods = f" • {modlib.label(args.mods)}" if args.mods is not None else ""
            embed.set_footer(text=f"Sorted by {sort}{mods}")
            return embed
        await send_list(ctx, rows, page)

    # --- recommend ---------------------------------------------------------

    @commands.slash_command(name="recommend", description="Ranked maps at your level you haven't played")
    @discord.option("user", str, description="Username or @mention", required=False, autocomplete=player_autocomplete)
    async def recommend_slash(self, ctx, user=None):
        await self._recommend(ctx, user)

    @commands.command(name="recommend", aliases=["rec"])
    async def recommend_prefix(self, ctx, *, text=""):
        await self._recommend(ctx, parse(text).user)

    async def _recommend(self, ctx, target):
        await begin(ctx)
        user_id = await resolve_player(ctx, target)
        data = await api.search_maps(recommendedFor=user_id, unplayedBy=user_id, status="ranked",
                                     sortBy="playCount", limit=25)
        if not data["maps"]:
            raise UserError("There's nothing left at that level, every ranked map has been played!")
        span = data["recommendedRange"]

        async def page(items, start):
            lines = []
            for i, m in enumerate(items, start + 1):
                fits = [d for d in m["difficulties"] if span["min"] <= (d["starRating"] or 0) <= span["max"]]
                names = ", ".join(f"**{fmt.escape(d['name'], 25)}** {d['starRating']:.2f}★" for d in fits[:3])
                lines.append(f"**{i}.** [{fmt.escape(m['songName'], 50)}]({fmt.map_url(m['mapsetId'])}) "
                             f"by {fmt.escape(m['mapper'])}\n{names} • `{fmt.length(fmt.map_length(m))}` • ▶ {m['playCount']:,}")
            embed = discord.Embed(title="Maps to try", colour=config.ACCENT, description="\n".join(lines))
            embed.set_footer(text=f"Around {max(span['min'], 0):.1f} to {span['max']:.1f}★, going by their best plays")
            return embed
        await send_list(ctx, data["maps"], page)


def setup(bot):
    bot.add_cog(Maps(bot))
