import os, platform, sys

import discord
from discord.ext import bridge, commands

import config
from utils import api, db
from utils.errors import ApiError, UserError
from utils.fmt import error_embed
from utils.logger import error, exception, info, warn


class RhythmBot(bridge.Bot):
    async def on_ready(self):
        # Discord calls this again after every reconnect, so nothing is set up here
        info(f"Ready as {self.user} in {len(self.guilds)} servers "
             f"(Python {platform.python_version()}, py-cord {discord.__version__})")
        try:
            await api.players()  # makes the first command and the username suggestions fast
        except ApiError as e:
            warn(f"RhythmTyper's API isn't reachable: {e}")

    async def close(self):
        await super().close()
        await api.close_api()
        db.close_db()

    async def on_command_error(self, ctx, err):
        if not isinstance(err, commands.CommandNotFound):
            await self._report(ctx, err)

    async def on_application_command_error(self, ctx, err):
        await self._report(ctx, err)

    async def _report(self, ctx, err):
        cause = getattr(err, "original", err)
        if isinstance(cause, UserError):
            message = str(cause)
        elif isinstance(cause, commands.MissingRequiredArgument):
            message = f"You're missing the **{cause.param.name.replace('_', ' ')}**. See `{config.PREFIX}help`."
        elif isinstance(cause, commands.UserInputError):
            message = f"I couldn't read that. See `{config.PREFIX}help`."
        elif isinstance(cause, (commands.CheckFailure, discord.CheckFailure)):
            message = "You can't use that here."
        elif isinstance(cause, discord.Forbidden):
            message = "I'm missing a permission here. I need **Send Messages**, **Embed Links** and **Attach Files**."
        else:
            exception(f"{ctx.command} failed", cause)
            message = "Something broke on my side, sorry. Try again in a bit."
        try:
            await ctx.respond(embed=error_embed(message), ephemeral=True)
        except discord.HTTPException as e:
            warn(f"Couldn't report an error: {e}")


def create_bot():
    intents = discord.Intents.default()
    intents.message_content = True
    bot = RhythmBot(
        command_prefix=config.PREFIX, intents=intents, help_command=None, case_insensitive=True,
        # Names and titles come from players, so nothing pings unless a message asks for it
        allowed_mentions=discord.AllowedMentions.none(),
    )
    for path in sorted((config.ROOT / "cogs").glob("*.py")):
        bot.load_extension(f"cogs.{path.stem}")
    return bot


def main():
    token = os.getenv("TOKEN")
    if not token:
        sys.exit("TOKEN is missing from the .env file.")
    db.init_db()
    try:
        create_bot().run(token)
    except discord.LoginFailure:
        error("Invalid token. Check your .env file.")


if __name__ == "__main__":
    main()
