import time

import discord
from discord.ext import commands, tasks

import config
from utils import db, upkeep
from utils.errors import ApiError
from utils.logger import exception, info, warn

_FULL_CHECK = 24 * 3600


class Upkeep(commands.Cog):
    """Checks on the game by itself, and tells the bot's owner what changed"""

    def __init__(self, bot):
        self.bot = bot
        self._last_full = None
        self._broken = {}  # what the last round found wrong with the API

    @commands.Cog.listener()
    async def on_ready(self):
        if not self.check.is_running():
            self.check.start()

    def cog_unload(self):
        self.check.cancel()

    @tasks.loop(minutes=config.UPKEEP_MINUTES)
    async def check(self):
        try:
            # A full check once a day, or every round while something is off
            due = self._last_full is None or time.monotonic() - self._last_full >= _FULL_CHECK
            if due or self._broken or not await upkeep.stars_ok(fresh=True):
                await self._full_check()
        except ApiError as e:
            warn(f"[Upkeep] Waiting for the API: {e}")
        except Exception as e:
            exception("Upkeep failed", e)

    async def _full_check(self):
        news = await upkeep.check_formulas()
        for key, message in news:
            await self._tell_once(key, message)
        if not any(key.startswith("proof ") for key, _ in news) and db.fetchrow("SELECT 1 FROM notices WHERE key LIKE 'proof %'"):
            db.execute("DELETE FROM notices WHERE key LIKE 'proof %'")
            if await upkeep.pp_ok():
                await self._tell("My pp numbers match real scores again, so pp estimates are back.")
        broken = await upkeep.check_api()
        for part, problem in broken.items():
            warn(f"[Upkeep] {part}: {problem}")
            if part in self._broken:  # wrong twice in a row, so it wasn't a hiccup
                await self._tell_once(f"api {part}", f"The game's API changed or is failing ({part}): {problem}. Some commands may not work.")
        for part in {row["key"][4:] for row in db.fetch("SELECT key FROM notices WHERE key LIKE 'api %'")} - set(broken):
            db.execute("DELETE FROM notices WHERE key = ?", f"api {part}")
            await self._tell(f"The game's API works again ({part}).")
        self._broken = broken
        self._last_full = time.monotonic()

    async def _tell_once(self, key, message):
        if not db.fetchrow("SELECT 1 FROM notices WHERE key = ?", key):
            db.execute("INSERT INTO notices (key, told_at) VALUES (?, ?)", key, int(time.time()))
            await self._tell(message)

    async def _tell(self, message):
        info(f"[Upkeep] {message}")
        try:
            app = await self.bot.application_info()
            owner = await self.bot.fetch_user(app.team.owner_id if app.team else app.owner.id)
            await owner.send(message)
        except discord.HTTPException as e:
            warn(f"[Upkeep] Couldn't message the owner: {e}")


def setup(bot):
    bot.add_cog(Upkeep(bot))
