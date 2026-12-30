import unittest
from unittest import mock

from cogs.upkeep import Upkeep, spread
from utils import api, db, farm, pp, upkeep
from utils.errors import ApiError, NotFound

HEAD = "function calculate(scoreData) {\n  // a comment 1.5\n  let a = 7;\n  " + upkeep._SPLIT + ";\n"


def code(ending, formula=pp.BUILT_IN):
    for name in pp.Formula.__dataclass_fields__:
        ending = ending.replace(f"@{name}@", f"{getattr(formula, name)}")
    return HEAD + ending


class FakeGame:
    """The API of a game that uses `formula`"""

    def __init__(self, formula, pp_code=None, scores_from=None):
        self.formula, self.scores_from = formula, scores_from or formula
        self.code = pp_code or code(upkeep._PP_END, formula), code(upkeep._STAR_END, formula)
        self.names = [f"m{i}" for i in range(60)]
        self.stars = {name: 1 + i / 7 for i, name in enumerate(self.names)}

    def _worth(self, stars, accuracy, misses):
        ours = pp.formula()
        pp.use(self.scores_from)
        value = pp.pp_for(pp.strain_from_stars(stars), accuracy, misses, 500)
        pp.use(ours)
        return value

    def _play(self, i, name):
        accuracy, misses = 99 - i / 6, i % 9
        return {"bid": name, "diff": "x", "mods": [], "acc": accuracy, "pp": self._worth(self.stars[name], accuracy, misses),
                "judgments": {"perfect": 500 - misses, "miss": misses}}

    def patch(self):
        plays = [self._play(i, name) for i, name in enumerate(self.names)]
        total = sum(v * self.formula.top_weight ** i for i, v in enumerate(sorted((p["pp"] for p in plays), reverse=True)))
        charts = {name: {"difficulties": [{"name": "x", "starRating": s, "starRatingNC": None, "starRatingHT": None}]} for name, s in self.stars.items()}

        def answer(value):
            return mock.AsyncMock(return_value=value)
        return mock.patch.multiple(
            api, pp_version=answer(self.formula.pp_version), star_version=answer(self.formula.star_version), formula_code=answer(self.code),
            players=answer([{"userId": "1", "username": "a", "totalPP": 5}]), profile=answer({"topPlays": plays, "totalPP": total}),
            map_details=answer(charts), search_maps=answer({"maps": [{"mapsetId": "m30", **charts["m30"]}]}),
            map_board=answer([self._play(i, "m30") for i in range(20)]))


class UpkeepTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.init_db(":memory:")
        db.execute("DELETE FROM notices")
        self.addCleanup(pp.use, pp.BUILT_IN)
        self.addCleanup(setattr, upkeep, "_proven", True)
        self.told = []
        self.cog = Upkeep(None)
        self.cog._tell = mock.AsyncMock(side_effect=self.told.append)

    async def round(self, game, broken=None):
        with game.patch(), mock.patch.object(upkeep, "check_api", mock.AsyncMock(return_value=broken or {})):
            await self.cog._full_check()
            return await upkeep.pp_ok(), await upkeep.stars_ok()

    def test_reads_the_code_it_knows(self):
        read = upkeep.read_formula(code(upkeep._PP_END), code(upkeep._STAR_END), "10.0.0", "10.0.0")
        self.assertEqual(read, pp.BUILT_IN)

    async def test_nothing_new_says_nothing(self):
        self.assertEqual(await self.round(FakeGame(pp.BUILT_IN)), (True, True))
        self.assertEqual(self.told, [])

    async def test_follows_new_numbers_and_says_so_once(self):
        new = pp.Formula("10.1.0", "10.1.0", scale=11.5, acc_power=6, nerf=25, bend=6, curve=0.5, top_weight=0.96)
        self.assertEqual(await self.round(FakeGame(new)), (True, True))
        self.assertEqual(pp.formula(), new)
        self.assertEqual(len(self.told), 2)  # the formula and the weight
        pp.use(pp.BUILT_IN)  # as after a restart
        self.assertEqual(await self.round(FakeGame(new)), (True, True))
        self.assertEqual(len(self.told), 2)

    async def test_a_new_kind_of_formula_hides_pp(self):
        new = pp.Formula("11.0.0", "11.0.0")
        game = FakeGame(new, pp_code=code(upkeep._PP_END, new).replace("Math.pow(acc,", "Math.sqrt(acc,"))
        self.assertEqual(await self.round(game), (False, False))
        self.assertEqual(pp.formula(), pp.BUILT_IN)
        self.assertIn("new way", self.told[0])

    async def test_only_the_stars_are_new(self):
        new = pp.Formula("10.1.0", "11.0.0", scale=11)
        game = FakeGame(new)
        game.code = game.code[0], game.code[1].replace("let a = 7", "let a = 8")
        self.assertEqual(await self.round(game), (True, False))

    async def test_numbers_that_miss_real_scores_stay_hidden_until_they_fit(self):
        new = pp.Formula("10.1.0", "10.1.0", scale=11)
        self.assertEqual(await self.round(FakeGame(new, scores_from=pp.BUILT_IN)), (False, False))
        self.assertIn("don't match", self.told[-1])
        self.assertEqual(await self.round(FakeGame(new)), (True, True))
        self.assertIn("again", self.told[-1])

    async def test_api_trouble_is_told_the_second_time_and_when_its_over(self):
        game = FakeGame(pp.BUILT_IN)
        await self.round(game, {"maps": "a map lost bpm"})
        self.assertEqual(self.told, [])
        for _ in range(3):
            await self.round(game, {"maps": "a map lost bpm"})
        self.assertEqual(len(self.told), 1)
        await self.round(game)
        self.assertIn("works again", self.told[-1])

    async def test_api_check_names_what_is_gone(self):
        with FakeGame(pp.BUILT_IN).patch(), mock.patch.object(api, "leaderboard", mock.AsyncMock(side_effect=ApiError("down"))):
            broken = await upkeep.check_api()
        self.assertIn("lost", broken["profile"])
        self.assertEqual(broken["leaderboards"], "down")

    async def test_an_outage_never_stops_the_loop(self):
        with mock.patch.object(upkeep, "check_formulas", mock.AsyncMock(side_effect=ApiError("down"))):
            await self.cog.check.coro(self.cog)
        self.assertIsNone(self.cog._last_full)

    async def test_farm_maps_are_kept_and_only_redone_daily(self):
        db.execute("DELETE FROM farm_study")
        found = {("a", "x", "NC"): (12, 1.25)}
        players = [{"userId": str(i), "username": "a", "totalPP": 100} for i in range(3)]
        profile = mock.AsyncMock(side_effect=[{"topPlays": []}, NotFound("gone"), {"topPlays": []}])
        with mock.patch.multiple(api, ranked_maps=mock.AsyncMock(return_value=[]), players=mock.AsyncMock(return_value=players), profile_once=profile), \
                mock.patch.object(farm.Study, "result", return_value=found), mock.patch("cogs.upkeep.asyncio.sleep", mock.AsyncMock()):
            await self.cog.study_farm.coro(self.cog)
            await self.cog.study_farm.coro(self.cog)
        self.assertEqual(db.farm_study(), (found, []))
        self.assertEqual(profile.await_count, 3)

    def test_spread_reaches_down_without_repeats(self):
        for count in (0, 5, 100, 101, 102, 5000):
            picked = spread([{"userId": i, "totalPP": 100} for i in range(count)])
            ids = [p["userId"] for p in picked]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertLessEqual(len(ids), 300)
            self.assertEqual(ids[:100], list(range(min(count, 100))))


if __name__ == "__main__":
    unittest.main()
