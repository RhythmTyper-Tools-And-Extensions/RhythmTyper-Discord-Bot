"""The API client against a local server that misbehaves on purpose"""
import asyncio, time, unittest
from unittest import mock

from aiohttp import web

import config
from cogs.user import verify_link
from utils import api, db
from utils.errors import ApiError, NotFound, UserError


class Client(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.answers, self.hits = [], 0

        async def handle(request):
            self.hits += 1
            await asyncio.sleep(0.01)
            status, headers = self.answers.pop(0) if self.answers else (200, {})
            return web.json_response({"hit": self.hits}, status=status, headers=headers)
        app = web.Application()
        app.router.add_get("/{path:.*}", handle)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.url = mock.patch.object(config, "API_URL", f"http://127.0.0.1:{port}")
        self.url.start()
        api._cache.clear()
        api._blocked_until.update(read=0.0, board=0.0)

    async def asyncTearDown(self):
        self.url.stop()
        await api.close_api()
        await self.runner.cleanup()
        api._cache.clear()
        api._blocked_until.update(read=0.0, board=0.0)

    async def test_overlapping_and_repeated_calls_share_one_request(self):
        await asyncio.gather(*(api._call("/x", ttl=60) for _ in range(10)))
        await api._call("/x", ttl=60)
        self.assertEqual(self.hits, 1)
        await api._call("/x", ttl=60, fresh=True)
        self.assertEqual(self.hits, 2)

    async def test_recovers_from_a_hiccup(self):
        self.answers = [(502, {})]
        self.assertEqual(await api._call("/x", ttl=60), {"hit": 2})

    async def test_outage_gives_the_old_answer_then_recovers(self):
        first = await api._call("/x", ttl=0)
        self.answers = [(500, {})] * 3
        self.assertEqual(await api._call("/x", ttl=0), first)
        self.answers = [(500, {})] * 3
        with self.assertRaises(ApiError):
            await api._call("/never-seen", ttl=0)
        self.assertEqual((await api._call("/never-seen", ttl=0))["hit"], self.hits)

    async def test_rate_limit_stops_that_budget_only(self):
        self.answers = [(429, {"Retry-After": "30"})]
        for _ in range(3):
            with self.assertRaises(ApiError):
                await api._call("/x", ttl=60, bucket="board")
        self.assertEqual(self.hits, 1)
        await api._call("/y", ttl=60, bucket="read")

    async def test_not_found_isnt_retried(self):
        self.answers = [(404, {})]
        with self.assertRaises(NotFound):
            await api._call("/x", ttl=60)
        self.assertEqual(self.hits, 1)


class Linking(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db.close_db()
        db.init_db(":memory:")

    def tearDown(self):
        db.close_db()

    async def test_code_in_the_profile_links_the_account(self):
        def pending(seconds):
            db.execute("INSERT OR REPLACE INTO link_codes VALUES (1, 'abc', 'alan', 'RT-ABC234', ?)", int(time.time()) + seconds)
        profile = {"userId": "abc", "username": "Alan", "profileDescription": "hi"}
        with mock.patch.object(api, "profile", mock.AsyncMock(side_effect=lambda *a, **k: profile)):
            pending(60)
            with self.assertRaises(UserError):
                await verify_link(1, 9)
            profile["profileDescription"] = "hi RT-ABC234 there"
            pending(-1)
            with self.assertRaises(UserError):
                await verify_link(1, 9)
            pending(60)
            await verify_link(1, 9)
        self.assertEqual(db.get_link(1)["username"], "Alan")
        self.assertEqual(len(db.fetch("SELECT * FROM guild_members")), 1)
        self.assertEqual(len(db.fetch("SELECT * FROM link_codes")), 0)


class Played(unittest.IsolatedAsyncioTestCase):
    RANKED = [{"mapsetId": "a", "difficulties": [{"name": "x"}, {"name": "y"}]}]

    async def ask(self, scores, unplayed):
        answers = {"bestScores": {"scores": scores}, "unplayedDifficulties": {"unplayed": unplayed}}
        with mock.patch.object(api, "_call", side_effect=lambda path, *a, **k: answers[path.split("/")[-1]]), \
                mock.patch.object(api, "_MOST", 2):
            return await api.played("1", self.RANKED)

    async def test_few_plays_need_one_answer(self):
        best, unplayed = await self.ask([{"mapId": "a", "difficultyName": "x", "pp": 5}], None)
        self.assertEqual((best, unplayed), ({("a", "x"): 5}, {("a", "y")}))

    async def test_a_full_answer_asks_what_is_left(self):
        scores = [{"mapId": "a", "difficultyName": n, "pp": None} for n in "xz"]
        _, unplayed = await self.ask(scores, [{"mapId": "a", "difficultyName": "y"}])
        self.assertEqual(unplayed, {("a", "y")})


if __name__ == "__main__":
    unittest.main()
