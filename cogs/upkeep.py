import asyncio, time

import discord
from discord.ext import commands, tasks

import config
from utils import api, db, farm, upkeep
from utils.errors import ApiError, NotFound
from utils.logger import exception, info, warn

_FULL_CHECK = 24 * 3600
_STUDIED = 300  # players whose top plays show what the farm maps are


def spread(players):
    """The top 100, then fewer and fewer further down, so easy farm maps are found too"""
    players = [p for p in players if p["totalPP"] >= 60]
    rest = max(_STUDIED - 100, 1)
    spots = [100 + int((len(players) - 101) * (i / rest) ** 1.6) for i in range(rest)] if len(players) > 101 else []
    return [players[i] for i in sorted({*range(min(100, len(players))), *spots})]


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
        if not self.study_farm.is_running():
            self.study_farm.start()

    def cog_unload(self):
        self.check.cancel()
        self.study_farm.cancel()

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

    @tasks.loop(minutes=10)
    async def study_farm(self):
        try:
            last = db.fetchrow("SELECT found_at FROM farm_study")
            if last and time.time() - last["found_at"] < _FULL_CHECK:
                return
            await self._study(pause=3 if last else 1)  # the first time somebody may be waiting for it
        except ApiError as e:
            warn(f"[Farm] Trying again in 10 minutes: {e}")
        except Exception as e:
            exception("Looking for farm maps failed", e)

    async def _study(self, pause):
        study = farm.Study(await api.ranked_maps())
        for player in spread(await api.players()):
            try:
                study.add(await api.profile_once(player["userId"]))
            except NotFound:
                pass  # banned or deleted a moment ago
            await asyncio.sleep(pause)
        found = study.result()
        if found:
            db.set_farm_study(found, study.players)
        info(f"[Farm] Found {len(found)} farm maps in the top plays of {len(study.players)} players")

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
