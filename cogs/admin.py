import random
from datetime import datetime, timezone

import discord
from discord.ext import bridge, commands, tasks

import config
from cogs.maps import draw_map, hardest, send_map
from utils import api, db, fmt
from utils.checks import begin, require_permission
from utils.errors import ApiError, UserError
from utils.logger import exception, warn
from utils.views import post_card


async def daily_map(day):
    """The map for one day. Every server gets the same one, and none comes back until all had a turn."""
    row = db.fetchrow("SELECT map_id FROM daily_maps WHERE day = ?", day)
    if row:
        return await api.get_map(row["map_id"])
    maps, cursor = [], None
    while True:
        data = await api.search_maps(status="ranked", sortBy="rankedDate", limit=50, cursor=cursor)
        maps += data["maps"]
        cursor = data.get("nextCursor")
        if not data["hasMore"] or not cursor:
            break
    if not maps:
        raise ApiError("There are no ranked maps to pick from.")
    used = [r["map_id"] for r in db.fetch("SELECT map_id FROM daily_maps ORDER BY day DESC LIMIT ?", len(maps) - 1)]
    choice = random.choice([m for m in maps if m["mapsetId"] not in used])
    db.execute("INSERT OR IGNORE INTO daily_maps VALUES (?, ?)", day, choice["mapsetId"])
    # Read back, in case a command and the timer picked at the same moment
    return await api.get_map(db.fetchrow("SELECT map_id FROM daily_maps WHERE day = ?", day)["map_id"])


def current_day():
    """The date of the newest daily map, which changes at DAILY_HOUR_UTC"""
    return datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() - config.DAILY_HOUR_UTC * 3600,
                                  timezone.utc).date().isoformat()


class Admin(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_ready(self):
        if not self.post_daily.is_running():
            self.post_daily.start()

    def cog_unload(self):
        self.post_daily.cancel()

    @bridge.bridge_command(name="dailychannel", aliases=["setdaily"], description="Set the channel daily maps get sent in")
    @discord.default_permissions(administrator=True)
    async def setdaily(self, ctx, channel: discord.TextChannel):
        require_permission(ctx, "administrator")
        mine = channel.permissions_for(ctx.guild.me)
        if not (mine.view_channel and mine.send_messages and mine.attach_files):
            raise UserError(f"I can't send pictures in {channel.mention}. Fix my permissions there first.")
        # Starts with the next daily, not with today's
        db.execute(
            """INSERT INTO daily_config (guild_id, channel_id, last_posted) VALUES (?, ?, ?)
               ON CONFLICT (guild_id) DO UPDATE SET channel_id = excluded.channel_id""",
            ctx.guild.id, channel.id, current_day())
        await ctx.respond(f"Daily maps will go to {channel.mention} at {config.DAILY_HOUR_UTC}:00 UTC.")

    @bridge.bridge_command(name="dailyrole", aliases=["setdailyping"], description="Set the role daily maps ping")
    @discord.default_permissions(administrator=True)
    async def setdailyping(self, ctx, role: discord.Role):
        require_permission(ctx, "administrator")
        db.execute(
            """INSERT INTO daily_config (guild_id, role_id, last_posted) VALUES (?, ?, ?)
               ON CONFLICT (guild_id) DO UPDATE SET role_id = excluded.role_id""",
            ctx.guild.id, role.id, current_day())
        await ctx.respond(f"Daily maps will ping {role.mention}.")

    @bridge.bridge_command(name="dailyoff", aliases=["stopdaily"], description="Stop sending daily maps")
    @discord.default_permissions(administrator=True)
    async def stopdaily(self, ctx):
        require_permission(ctx, "administrator")
        if not db.execute("DELETE FROM daily_config WHERE guild_id = ?", ctx.guild.id):
            raise UserError("Daily maps aren't set up here.")
        await ctx.respond("Daily maps are off.")

    @bridge.bridge_command(name="daily", description="Today's map")
    async def daily(self, ctx):
        await begin(ctx)
        await send_map(ctx, [await daily_map(current_day())])

    @tasks.loop(minutes=2)
    async def post_daily(self):
        try:
            day = current_day()
            waiting = db.fetch(
                "SELECT * FROM daily_config WHERE channel_id IS NOT NULL AND (last_posted IS NULL OR last_posted < ?)", day)
            if not waiting:
                return
            map_data = await daily_map(day)
            difficulty = hardest(map_data)
            card = await draw_map(map_data, difficulty)
            card.links = [("Play", fmt.map_url(map_data["mapsetId"]))]
        except ApiError as e:
            warn(f"Daily map is waiting for the API: {e}")
            return
        except Exception as e:
            exception("Daily map failed", e)
            return

        for row in waiting:
            channel = self.bot.get_channel(row["channel_id"])
            # Marked first, so a channel that fails can't get it twice
            db.execute("UPDATE daily_config SET last_posted = ? WHERE guild_id = ?", day, row["guild_id"])
            if not channel:
                warn(f"Daily channel {row['channel_id']} is gone")
                continue
            try:
                ping = f"<@&{row['role_id']}> " if row["role_id"] else ""
                await post_card(channel, card, f"{ping}**Today's map is here!** Play it, then use `/scores` to show how you did.",
                                allowed_mentions=discord.AllowedMentions(roles=True))
                db.set_channel_map(channel.id, map_data["mapsetId"], difficulty and difficulty["name"])
            except discord.HTTPException as e:
                warn(f"Couldn't send the daily map to channel {channel.id}: {e}")


def setup(bot):
    bot.add_cog(Admin(bot))
