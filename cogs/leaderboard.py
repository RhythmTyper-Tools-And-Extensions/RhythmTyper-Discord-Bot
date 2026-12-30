import re

import discord
from discord.ext import commands

import config
from utils import api, db, fmt, mods as modlib
from utils.args import parse
from utils.checks import begin
from utils.errors import BadRequest, UserError
from utils.flags import flag_url
from utils.views import send_list, send_pages

PER_PAGE = 10
LAST_RANK = 500  # the API's boards end here


class Leaderboard(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.slash_command(name="leaderboard", description="The best players, worldwide or in one country")
    @discord.option("country", str, description="Two letter code, like US", required=False, min_length=2, max_length=2)
    @discord.option("sort", str, description="What to rank by", choices=["pp", "score"], default="pp")
    @discord.option("rank", int, description="Jump to this rank", min_value=1, max_value=LAST_RANK, default=1)
    async def leaderboard_slash(self, ctx, country=None, sort="pp", rank=1):
        await self._players(ctx, country, sort, rank)

    @commands.command(name="leaderboard", aliases=["lb"])
    async def leaderboard_prefix(self, ctx, *, text=""):
        """Takes a country, pp or score, and a rank (or a range like 20-30) in any order"""
        country, sort, rank = parse(text).country, "pp", 1
        for word in text.split():
            if word.lower() in ("pp", "score"):
                sort = word.lower()
            elif re.fullmatch(r"\d{1,3}(-\d{1,3})?", word):
                rank = int(word.split("-")[0])
            elif re.fullmatch(r"[A-Za-z]{2}", word):
                country = word
        await self._players(ctx, country, sort, rank)

    async def _players(self, ctx, country, sort, rank):
        if not 1 <= rank <= LAST_RANK:
            raise UserError(f"Pick a rank from 1 to {LAST_RANK}.")
        country = country and country.upper()
        await begin(ctx)
        by = "totalPP" if sort == "pp" else "rankedScore"

        def line(place, r):
            flag = "" if country else fmt.flag(r["country"]) + " "
            value = fmt.pp(r["totalPP"]) if sort == "pp" else f"{r['rankedScore']:,}"
            return (f"**#{place}** {flag}[{fmt.escape(r['username'])}]({fmt.user_url(r['userId'])}) • "
                    f"**{value}** • {r['accuracy']:.2f}%")

        async def page(index):
            start = index * PER_PAGE
            try:
                rows = await api.leaderboard(start, PER_PAGE, by, country)
            except BadRequest:
                raise UserError(f"`{country}` isn't a country code I know. Try one like `US`.") from None
            if not rows:
                raise UserError(f"Nobody from `{country}` is there." if country else "Nobody is ranked there.")
            embed = discord.Embed(colour=config.ACCENT, description="\n".join(
                line(start + i, r) for i, r in enumerate(rows, 1)))
            embed.set_author(name=f"{country or 'Global'} leaderboard" + (" by score" if sort == "score" else ""),
                             url=f"{config.SITE_URL}/leaderboards", icon_url=flag_url(country))
            return embed
        await send_pages(ctx, page, LAST_RANK // PER_PAGE, (rank - 1) // PER_PAGE)

    @commands.slash_command(name="records", description="The highest pp plays in the whole game")
    async def topplays_slash(self, ctx):
        await self._top_plays(ctx)

    @commands.command(name="records", aliases=["tp", "topplays"])
    async def topplays_prefix(self, ctx):
        await self._top_plays(ctx)

    async def _top_plays(self, ctx):
        await begin(ctx)
        per_page = 5
        _, total = await api.top_plays_board(0, per_page)
        if not total:
            raise UserError("There are no plays yet.")

        async def page(index):
            rows, _ = await api.top_plays_board(index * per_page, per_page)
            return discord.Embed(title="Highest pp plays", colour=0xFFD700, description="\n".join(
                f"**#{r['rank']}** **{fmt.pp(r['pp'])}** by [{fmt.escape(r['username'])}]({fmt.user_url(r['userId'])}) • "
                f"{r['accuracy']:.2f}% {modlib.label(r['mods'])} • {fmt.ago(r['playedAt'])}\n"
                f"[{fmt.escape(r['mapTitle'], 45)}]({fmt.map_url(r['mapId'])}) **{fmt.escape(r['difficultyName'], 30)}**"
                for r in rows))
        await send_pages(ctx, page, -(-total // per_page))

    @commands.slash_command(name="countryleaderboard", description="Countries ranked by pp")
    async def countries_slash(self, ctx):
        await self._countries(ctx)

    @commands.command(name="countryleaderboard", aliases=["clb", "countries"])
    async def countries_prefix(self, ctx):
        await self._countries(ctx)

    async def _countries(self, ctx):
        await begin(ctx)
        total = (await api.countries(0, PER_PAGE))["total"]

        async def page(index):
            rows = (await api.countries(index * PER_PAGE, PER_PAGE))["countries"]
            return discord.Embed(title="Country leaderboard", colour=config.ACCENT, description="\n".join(
                f"**#{r['rank']}** {fmt.flag(r['countryCode'])} {r['countryCode']} • **{r['totalPP']:,.0f}pp** • "
                f"{r['playerCount']:,} players" for r in rows))
        await send_pages(ctx, page, -(-total // PER_PAGE))

    @commands.slash_command(name="serverleaderboard", description="Linked players in this server, ranked by pp")
    async def serverlb_slash(self, ctx):
        await self._server(ctx)

    @commands.command(name="serverleaderboard", aliases=["slb", "serverlb", "server"])
    async def serverlb_prefix(self, ctx):
        await self._server(ctx)

    async def _server(self, ctx):
        if not ctx.guild:
            raise UserError("That only works in a server.")
        await begin(ctx)
        db.remember_member(ctx.guild.id, ctx.author.id)
        members = db.fetch(
            """SELECT l.discord_id, l.user_id, l.username FROM guild_members g
               JOIN links l ON l.discord_id = g.discord_id WHERE g.guild_id = ?""", ctx.guild.id)
        if not members:
            raise UserError("Nobody here has linked their account yet. Use `/link` to be the first!")
        ranked = {p["userId"]: (rank, p) for rank, p in enumerate(await api.players(), 1)}
        rows = []
        for m in members:
            rank, player = ranked.get(m["user_id"], (None, None))
            rows.append((player["totalPP"] if player else 0, rank, player["username"] if player else m["username"], m))
        rows.sort(key=lambda r: r[0], reverse=True)

        async def page(items, start):
            embed = discord.Embed(colour=config.ACCENT, description="\n".join(
                f"**#{start + i}** [{fmt.escape(name)}]({fmt.user_url(m['user_id'])}) (<@{m['discord_id']}>) • "
                + (f"**{fmt.pp(points)}** • #{rank:,}" if rank else "outside the top 10,000")
                for i, (points, rank, name, m) in enumerate(items, 1)))
            embed.set_author(name=f"{ctx.guild.name} leaderboard", icon_url=ctx.guild.icon and ctx.guild.icon.url)
            embed.set_footer(text="Linked players show up once they've used the bot here")
            return embed
        await send_list(ctx, rows, page, PER_PAGE)


def setup(bot):
    bot.add_cog(Leaderboard(bot))
