import asyncio
from datetime import datetime, timezone

import discord
from discord.ext import commands, tasks

import config
from cogs.scores import play_card
from utils import api, db, fmt
from utils.args import parse
from utils.checks import begin, require_permission
from utils.errors import ApiError, NotFound, UserError
from utils.logger import exception, warn
from utils.resolve import player_autocomplete, resolve_player
from utils.views import post_card


def new_top_plays(profile, tracker):
    """[(place, play)] in the tracked part of the top plays since the last look, oldest first"""
    seen = fmt.parse_time(tracker["last_seen"])
    fresh = [(place, play) for place, play in enumerate(profile["topPlays"][:tracker["top"]], 1)
             if fmt.parse_time(play["at"]) > seen]
    return sorted(fresh, key=lambda item: item[1]["at"])


class Tracking(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_ready(self):
        if not self.check.is_running():
            self.check.start()

    def cog_unload(self):
        self.check.cancel()

    @commands.slash_command(name="track", description="Post a player's new top plays in this channel")
    @discord.default_permissions(manage_guild=True)
    @discord.option("user", str, description="Username or @mention", autocomplete=player_autocomplete)
    @discord.option("top", int, description="Only plays in their best N", min_value=1, max_value=100, default=50)
    async def track_slash(self, ctx, user, top=50):
        await self._track(ctx, user, top)

    @commands.command(name="track")
    async def track_prefix(self, ctx, *, text=""):
        args = parse(text)
        await self._track(ctx, args.user, args.top or args.index or 50)

    async def _track(self, ctx, target, top):
        require_permission(ctx, "manage_guild")
        if not target:
            raise UserError("Say who to track, like `>track NuzzyBat -top 20`.")
        if not 1 <= top <= 100:
            raise UserError("Pick a top from 1 to 100.")
        await begin(ctx)
        profile = await api.profile(await resolve_player(ctx, target))
        existing = db.fetchrow("SELECT 1 FROM trackers WHERE channel_id = ? AND user_id = ?",
                               ctx.channel.id, profile["userId"])
        count = db.fetchrow("SELECT count(*) AS n FROM trackers WHERE guild_id = ?", ctx.guild.id)["n"]
        if not existing and count >= config.MAX_TRACKED_PER_GUILD:
            raise UserError(f"This server already tracks {count} players, which is the most it can.")
        db.execute(
            """INSERT INTO trackers VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (channel_id, user_id) DO UPDATE SET top = excluded.top""",
            ctx.channel.id, profile["userId"], ctx.guild.id, profile["username"], top,
            datetime.now(timezone.utc).isoformat())
        await ctx.respond(f"New plays in **{fmt.escape(profile['username'])}**'s top {top} will show up here.")

    @commands.slash_command(name="untrack", description="Stop posting a player's top plays in this channel")
    @discord.default_permissions(manage_guild=True)
    @discord.option("user", str, description="Username or @mention", autocomplete=player_autocomplete)
    async def untrack_slash(self, ctx, user):
        await self._untrack(ctx, user)

    @commands.command(name="untrack")
    async def untrack_prefix(self, ctx, user=None):
        await self._untrack(ctx, user)

    async def _untrack(self, ctx, target):
        require_permission(ctx, "manage_guild")
        if not target:
            raise UserError("Say who to stop tracking.")
        await begin(ctx)
        # By the saved name first, which still works for deleted accounts
        removed = db.execute("DELETE FROM trackers WHERE channel_id = ? AND lower(username) = lower(?)",
                             ctx.channel.id, target)
        if not removed:
            removed = db.execute("DELETE FROM trackers WHERE channel_id = ? AND user_id = ?",
                                 ctx.channel.id, await resolve_player(ctx, target))
        if not removed:
            raise UserError("That player isn't tracked in this channel.")
        await ctx.respond("Stopped tracking them here.")

    @commands.slash_command(name="tracklist", description="Players tracked in this server")
    async def tracked_slash(self, ctx):
        await self._tracked(ctx)

    @commands.command(name="tracklist", aliases=["tl", "tracked", "tracking"])
    async def tracked_prefix(self, ctx):
        await self._tracked(ctx)

    async def _tracked(self, ctx):
        if not ctx.guild:
            raise UserError("That only works in a server.")
        rows = db.fetch("SELECT * FROM trackers WHERE guild_id = ? ORDER BY channel_id, username", ctx.guild.id)
        if not rows:
            raise UserError("Nobody is tracked here yet. Add someone with `/track`.")
        await ctx.respond(embed=discord.Embed(title="Tracked players", colour=config.ACCENT, description="\n".join(
            f"<#{r['channel_id']}> [{fmt.escape(r['username'])}]({fmt.user_url(r['user_id'])}), top {r['top']}"
            for r in rows)))

    @tasks.loop(minutes=config.TRACK_INTERVAL_MINUTES)
    async def check(self):
        by_player = {}
        for row in db.fetch("SELECT * FROM trackers"):
            by_player.setdefault(row["user_id"], []).append(row)
        for user_id, trackers in by_player.items():
            try:
                profile = await api.profile(user_id, fresh=True)
                for tracker in trackers:
                    await self._announce(profile, tracker)
            except NotFound:
                pass  # banned or deleted, and a ban can be lifted
            except ApiError as e:
                warn(f"Tracking stopped until the next round: {e}")
                return
            except Exception as e:
                exception(f"Tracking {user_id} failed", e)
            await asyncio.sleep(1)

    async def _announce(self, profile, tracker):
        plays = new_top_plays(profile, tracker)
        if not plays:
            return
        # Saved first, so a failure can't post the same play every round
        db.execute("UPDATE trackers SET last_seen = ?, username = ? WHERE channel_id = ? AND user_id = ?",
                   plays[-1][1]["at"], profile["username"], tracker["channel_id"], tracker["user_id"])
        channel = self.bot.get_channel(tracker["channel_id"])
        if not channel:
            return
        for place, play in plays[-5:]:
            card = await play_card(profile, play, [f"Personal best #{place}"])
            try:
                await post_card(channel, card, f"**{fmt.escape(profile['username'])}** has a new #{place} best play! {fmt.ago(play['at'])}")
            except discord.HTTPException as e:
                warn(f"Couldn't post a tracked play in channel {channel.id}: {e}")
                return
            db.set_channel_map(channel.id, play["bid"], play["diff"])


def setup(bot):
    bot.add_cog(Tracking(bot))
