import discord
from discord.ext import bridge, commands

import config
from utils import db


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

    @bridge.bridge_command(name="ping", description="Check that the bot is alive")
    async def ping(self, ctx):
        await ctx.respond(f"pong! {round(self.bot.latency * 1000)}ms")

    @bridge.bridge_command(name="uptime", description="How long the bot has been running")
    async def uptime(self, ctx):
        await ctx.respond(f"I started <t:{int(config.start_time)}:R>, on <t:{int(config.start_time)}:f>.")


def setup(bot):
    bot.add_cog(Misc(bot))
