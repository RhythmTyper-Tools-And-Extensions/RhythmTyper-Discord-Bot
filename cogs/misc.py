import time

import discord
from discord.ext import bridge, commands

import config
from utils import db

P = config.PREFIX
HELP = {
    "You": [
        ("link", "connect your RhythmTyper account"),
        ("profile", f"rank graph, grades and best plays (`{P}u`)"),
        ("whatif", f"what a new play would do (`{P}wi 200`)"),
        ("pp", f"the play you need for a total (`{P}pp 3000`)"),
        ("recommend", f"unplayed maps at your level (`{P}rec`)"),
    ],
    "Scores": [
        ("recent", f"latest play, with if-FC pp (`{P}rs`)"),
        ("top", f"best plays (`{P}top +NC -s acc`)"),
        ("compare", f"your scores on the last map here (`{P}c`)"),
        ("comparestats", f"two players' stats side by side (`{P}cs NuzzyBat`)"),
        ("firsts", "every #1 a player holds"),
        ("snipes", "first places taken and lost"),
    ],
    "Maps": [
        ("map", f"search, stars and pp per accuracy (`{P}m kizuna`)"),
        ("maplb", f"a map's leaderboard (`{P}mlb +NC`)"),
        ("daily", "today's map"),
    ],
    "Leaderboards": [
        ("leaderboard", f"global or a country (`{P}lb US 50`)"),
        ("serverlb", f"this server (`{P}slb`)"),
        ("topplays", f"highest pp plays in the game (`{P}tp`)"),
        ("countries", "countries by pp"),
    ],
    "Server setup": [
        ("track", "post someone's new top plays here"),
        ("setdaily", "send the daily map to a channel"),
        ("setdailyping", "ping a role with it"),
    ],
}


class Misc(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_command_completion(self, ctx):
        self._seen(ctx)

    @commands.Cog.listener()
    async def on_application_command_completion(self, ctx):
        self._seen(ctx)

    @staticmethod
    def _seen(ctx):
        if ctx.guild:
            db.remember_member(ctx.guild.id, ctx.author.id)

    @bridge.bridge_command(name="help", description="Everything the bot can do")
    async def help(self, ctx):
        embed = discord.Embed(
            title="RhythmTyper bot", colour=config.ACCENT,
            description=f"Every command works as `/command` or `{P}command`. Add a username or @mention to see someone else.")
        for title, rows in HELP.items():
            embed.add_field(name=title, value="\n".join(f"**{name}** {text}" for name, text in rows), inline=False)
        embed.set_footer(text=f"Filters: +NC mods, -s sort, -i number, -d \"difficulty\". Example: {P}top alan +NM -s date")
        await ctx.respond(embed=embed)

    @bridge.bridge_command(name="ping", description="Check that the bot is alive")
    async def ping(self, ctx):
        await ctx.respond(f"pong! {round(self.bot.latency * 1000)}ms")

    @bridge.bridge_command(name="uptime", description="How long the bot has been running")
    async def uptime(self, ctx):
        await ctx.respond(f"Up since <t:{int(config.start_time)}:R> ({int(time.time() - config.start_time) // 3600} hours)")


def setup(bot):
    bot.add_cog(Misc(bot))
