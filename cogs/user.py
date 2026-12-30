import secrets, time

import discord
from discord.ext import bridge, commands

import config
from utils import api, db, fmt, pp as ppmath
from utils.args import parse
from utils.checks import begin
from utils.errors import UserError
from utils.profile_card import profile_card
from utils.resolve import find_player, player_autocomplete, resolve_player
from utils.views import send_card

CODE_SECONDS = 900


class VerifyView(discord.ui.View):
    def __init__(self, owner_id):
        super().__init__(timeout=CODE_SECONDS)
        self.owner_id = owner_id

    @discord.ui.button(label="I've added it", style=discord.ButtonStyle.success)
    async def done(self, button, interaction):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This isn't your code.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            text = await verify_link(self.owner_id, interaction.guild_id)
        except UserError as e:
            await interaction.followup.send(embed=fmt.error_embed(str(e)), ephemeral=True)
            return
        await interaction.followup.send(text, ephemeral=True)
        self.stop()


async def verify_link(discord_id, guild_id=None):
    pending = db.fetchrow("SELECT * FROM link_codes WHERE discord_id = ?", discord_id)
    if not pending or pending["expires_at"] < time.time():
        raise UserError("You don't have a code waiting. Start with `/link <username>`.")
    profile = await api.profile(pending["user_id"], fresh=True)
    if pending["code"] not in profile["profileDescription"]:
        raise UserError(
            f"I can't see `{pending['code']}` in **{fmt.escape(profile['username'])}**'s profile description yet. "
            "Save your profile, then try again."
        )
    db.set_link(discord_id, profile["userId"], profile["username"])
    if guild_id:
        db.remember_member(guild_id, discord_id)
    return f"Linked to **{fmt.escape(profile['username'])}**! You can take the code out of your profile now."


class User(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # --- Linking -----------------------------------------------------------

    @bridge.bridge_command(name="link", description="Link your RhythmTyper account")
    async def link(self, ctx, username: str):
        await begin(ctx, ephemeral=True)
        current = db.get_link(ctx.author.id)
        if current:
            raise UserError(f"You're already linked to **{fmt.escape(current['username'])}**. Use `/unlink` first.")

        user_id, name = await find_player(username)
        if name.lower() != username.lower():
            raise UserError(f"There's no player called `{username[:32]}`. Did you mean `{name}`?")

        code = "RT-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
        db.execute("DELETE FROM link_codes WHERE expires_at < ?", int(time.time()))
        db.execute("INSERT OR REPLACE INTO link_codes VALUES (?, ?, ?, ?, ?)",
                   ctx.author.id, user_id, name, code, int(time.time()) + CODE_SECONDS)
        await ctx.respond(
            f"**1.** Put `{code}` anywhere in your [profile description](<{fmt.user_url(user_id)}>)\n"
            f"**2.** Press the button below, or use `/verify`\n"
            f"The code works for {CODE_SECONDS // 60} minutes, and you can remove it afterwards.",
            view=VerifyView(ctx.author.id), ephemeral=True,
        )

    @bridge.bridge_command(name="verify", description="Finish linking, once the code is in your profile")
    async def verify(self, ctx):
        await begin(ctx, ephemeral=True)
        await ctx.respond(await verify_link(ctx.author.id, ctx.guild and ctx.guild.id), ephemeral=True)

    @bridge.bridge_command(name="unlink", description="Unlink your RhythmTyper account")
    async def unlink(self, ctx):
        if not db.execute("DELETE FROM links WHERE discord_id = ?", ctx.author.id):
            raise UserError("You don't have a linked account.")
        db.execute("DELETE FROM guild_members WHERE discord_id = ?", ctx.author.id)
        await ctx.respond("Unlinked your account.", ephemeral=True)

    @bridge.bridge_command(name="account", aliases=["status"], description="See which account you're linked to")
    async def status(self, ctx):
        link = db.get_link(ctx.author.id)
        text = f"You're linked to **{fmt.escape(link['username'])}**." if link else "You're not linked. Use `/link`."
        await ctx.respond(text, ephemeral=True)

    # --- Profile -----------------------------------------------------------

    @commands.slash_command(name="profile", description="A player's profile")
    @discord.option("user", str, description="Username or @mention", required=False, autocomplete=player_autocomplete)
    async def profile_slash(self, ctx, user=None):
        await self._profile(ctx, user)

    @commands.command(name="profile", aliases=["user", "u", "p", "osu"])
    async def profile_prefix(self, ctx, *, text=""):
        await self._profile(ctx, parse(text).user)

    async def _profile(self, ctx, target):
        await begin(ctx)
        profile = await api.profile(await resolve_player(ctx, target))
        history = [h for h in profile["rankHistory"] if h.get("rank")]

        await send_card(ctx, await profile_card(
            profile, history, self._peak(profile, history), self._week_change(profile, history)))

    @staticmethod
    def _peak(profile, history):
        # Someone with no pp isn't really ranked
        if not profile["totalPP"] or not profile["globalRank"]:
            return None
        best_rank, best_at = profile["globalRank"], int(time.time())
        best_day = min(history, key=lambda h: h["rank"], default=None)  # the first day it was reached
        if best_day and best_day["rank"] <= best_rank:
            best_rank, best_at = best_day["rank"], int(fmt.parse_time(best_day["date"] + "T00:00:00Z").timestamp())
        # Stored too, since the history only holds one rank a day
        return db.update_peak(profile["userId"], best_rank, best_at)

    @staticmethod
    def _week_change(profile, history):
        if len(history) < 2:
            return None
        old = history[-8] if len(history) >= 8 else history[0]
        ranks, gained = old["rank"] - profile["globalRank"], profile["totalPP"] - (old.get("pp") or 0)
        arrow = f"{'▲' if ranks > 0 else '▼'} {abs(ranks):,} rank{'s' if abs(ranks) != 1 else ''}" if ranks else "same rank"
        return f"{arrow}, {gained:+,.2f}pp"

    # --- pp questions ------------------------------------------------------

    @commands.slash_command(name="whatif", description="What would a new play do to a player's pp?")
    @discord.option("pp", float, description="How much pp the new play gives", min_value=1, max_value=2000)
    @discord.option("user", str, description="Username or @mention", required=False, autocomplete=player_autocomplete)
    async def whatif_slash(self, ctx, pp, user=None):
        await self._whatif(ctx, pp, user)

    @commands.command(name="whatif", aliases=["wi"])
    async def whatif_prefix(self, ctx, pp: float, user=None):
        await self._whatif(ctx, pp, user)

    async def _whatif(self, ctx, value, target):
        if not 0 < value <= 2000:
            raise UserError("Give a pp value between 1 and 2000.")
        await begin(ctx)
        profile = await api.profile(await resolve_player(ctx, target))
        values = [p["pp"] or 0 for p in profile["topPlays"]]
        place = sum(v >= value for v in values) + 1
        name = fmt.escape(profile["username"])
        embed = discord.Embed(title=f"What if {name} got a {fmt.number(value)}pp play?", colour=config.ACCENT)
        fmt.player_author(embed, profile)
        if place > ppmath.MAX_TOP_PLAYS:
            embed.description = "It wouldn't make their top 100, so nothing would change."
        else:
            gain = ppmath.weighted_total([*values, value]) - ppmath.weighted_total(values)
            total = profile["totalPP"] + gain
            embed.description = (
                f"It would be their **#{place}** best play.\n"
                f"**{fmt.pp(profile['totalPP'])}** → **{fmt.pp(total)}** (+{gain:.2f})\n"
                f"{self._rank_change(profile, await self._rank_at(total, profile))}"
            )
            embed.set_footer(text="Assumes it's on a map they don't have a top play on")
        await ctx.respond(embed=embed)

    @commands.slash_command(name="pp", description="What play does someone need to reach a pp total?")
    @discord.option("goal", float, description="The total pp to reach", min_value=1, max_value=50000)
    @discord.option("user", str, description="Username or @mention", required=False, autocomplete=player_autocomplete)
    async def pp_slash(self, ctx, goal, user=None):
        await self._pp(ctx, goal, user)

    @commands.command(name="pp")
    async def pp_prefix(self, ctx, goal: float, user=None):
        await self._pp(ctx, goal, user)

    async def _pp(self, ctx, goal, target):
        if not 0 < goal <= 50000:
            raise UserError("Give a pp total between 1 and 50000.")
        await begin(ctx)
        profile = await api.profile(await resolve_player(ctx, target))
        name = fmt.escape(profile["username"])
        embed = discord.Embed(title=f"How {name} gets to {goal:,.0f}pp", colour=config.ACCENT)
        fmt.player_author(embed, profile)
        if goal <= profile["totalPP"]:
            embed.description = f"They're already there, with {fmt.pp(profile['totalPP'])}!"
        else:
            values = [p["pp"] or 0 for p in profile["topPlays"]]
            need = ppmath.pp_needed(values, goal)
            place = sum(v >= need for v in values) + 1
            embed.description = (
                f"They're missing **{fmt.pp(goal - profile['totalPP'])}**.\n"
                f"One new **{fmt.pp(need)}** play would do it, as their **#{place}** best.\n"
                f"{self._rank_change(profile, await self._rank_at(goal, profile))}"
            )
        await ctx.respond(embed=embed)

    @staticmethod
    def _rank_change(profile, rank):
        now = f"#{profile['globalRank']:,}"
        return f"They'd still be **{now}**." if rank == now else f"**{now}** → **{rank}**"

    @staticmethod
    async def _rank_at(total, profile):
        players = await api.players()
        rank = sum(p["totalPP"] > total for p in players if p["userId"] != profile["userId"]) + 1
        return f"#{rank:,}" if rank <= len(players) else f"below #{len(players):,}"


def setup(bot):
    bot.add_cog(User(bot))
