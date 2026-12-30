import unittest
from io import BytesIO

from utils import canvas, compare_card, list_card, map_card, profile_card, result_card, score_card
from utils.views import Card, Pages, post_card


def player(**changes):
    return {"username": "W" * 16, "country": "XX", "countryRank": None, "globalRank": 21199, "totalPP": 0,
            "accuracy": 0, "rankedScore": 0, "playCount": 0, "userId": "x", "profilePictureUrl": None, **changes}


def lead(pp, title="A very long song title that can't fit on the tile at all"):
    return {"mapId": "m", "mapTitle": title, "difficultyName": "進捗どうですか 🎉 Extra", "difference": {"pp": pp},
            "player1": {"pp": 1}, "player2": {"pp": 1}}


class Cards(unittest.TestCase):
    def draw(self, wins, ties, leads):
        result = {"player1Wins": wins[0], "player2Wins": wins[1], "ties": ties}
        covers = [[None] * len(side) for side in leads]
        return compare_card.draw_card(player(), player(country="US", countryRank=6894), result, leads,
                                      [None, None], [None, None], covers)

    def test_draws_with_nothing_loaded_and_nothing_shared(self):
        empty = self.draw((0, 0), 0, ([], []))
        full = self.draw((1234, 1), 9, ([lead(300), lead(2)], [lead(-1)]))
        self.assertEqual((empty.width, full.width), (1200, 1200))
        self.assertLess(empty.height, full.height)

    def test_profile_and_score_draw_with_almost_nothing(self):
        new = player(globalRank=0, createdAt=None, playTime=0, followerCount=0, grades={}, topPlays=[])
        self.assertEqual(profile_card.draw_card(new, [], None, None, None, None, []).size, (1200, 780))
        play = {"bt": "W" * 90, "ba": "進捗 🎉" * 20, "diff": "X" * 80, "pp": None, "acc": 0, "cb": 0, "sc": 0, "gr": None,
                "mods": ["NC", "NF", "SD"], "judgments": {}, "bid": "m", "sid": "s"}
        score_card.draw_card(new, play, None, None, None, ["Try #100", "Personal best #100"], None, None)
        play.update(gr="SS", pp=1234.5, judgments={"perfect": 5000, "miss": 1})
        score_card.draw_card(new, play, None, None, (1300.1, 100.0), [], None, None)
        busy = {**new, "topPlays": [play] * 3, "globalRank": 21199, "username": "W" * 40}
        history = [{"date": f"2026-01-0{i}", "rank": 21199} for i in range(1, 9)]  # never moved
        profile_card.draw_card(busy, history, "#1 on 1 Jan 2026", "same rank", None, None, [None] * 3)

    def test_map_draws_with_none_one_and_many_difficulties(self):
        def difficulty(i):
            return {"name": f"{'W' * 40} {i}", "starRating": i, "length": None, "overallDifficulty": 8.45, "keyCount": 41, "tapCount": 24700,
                    "holdCount": 1000, "typingCount": 1000, "catchCount": 1000}
        base = {"songName": "進捗" * 60, "artistName": "W" * 90, "mapper": "W" * 16, "status": "ranked", "playCount": 10 ** 7,
                "favoriteCount": 10 ** 5, "bpm": None, "duration": None, "explicit": True}
        for count in (0, 1, 7, 8, 100):
            difficulties = [difficulty(i) for i in range(count)]
            for chosen in (difficulties[:1] + difficulties[-1:]) or [None]:
                map_card.draw_card({**base, "difficulties": difficulties}, chosen, [("NM", None), ("NC", [12345.6] * 5)], None)

    def test_lists_draw_from_empty_to_overfull(self):
        full = list_card.Row("進捗 W" * 40, "W" * 90, "+NCNFSDPF  12.34★  30 Dec 2026", "#99999", "123,456.78pp", "100.00%  99,999x  12,345 misses",
                             "SS", avatar="", flag="x", color=(1, 2, 3), mine=True)
        for slim in (True, False):
            for rows in ([list_card.Row("")], [full] * 10, [full, list_card.Row("a")]):
                pictures = [None] * (3 + len(rows) * (2 if slim else 1))
                for head in (list_card.Head(""), list_card.Head("W" * 90, "W" * 200, "W" * 20, letter=True, cover="x")):
                    self.assertEqual(list_card.draw_card(head, rows, slim, pictures).width, 1200)

    def test_result_draws_with_one_to_three_numbers(self):
        for count in (1, 2, 3):
            result_card.draw_card(player(username="W" * 40), "W" * 90, [("W" * 20, "123,456.78pp", "W" * 60)] * count, "note" * (count % 2), None)

    def test_long_text_keeps_its_spacing(self):
        self.assertEqual(canvas.shorten("OD 6   30 keys\nx", 20, 700, 900), "OD 6   30 keys x")

    def test_finished_pictures_stay_within_their_limit(self):
        biggest = max(score_card.COVER, (list_card.INNER, list_card.TALL), compare_card.TILE, profile_card.PLAY, key=lambda s: s[0] * s[1])
        self.assertLess(biggest[0] * biggest[1] * 4, canvas._KEPT_PIXELS)

    def test_leads_skip_ties_and_maps_only_one_played(self):
        alone = {**lead(500), "player2": None}
        left, right = compare_card._leads([lead(5), lead(-9), lead(0), alone, lead(7), lead(6), lead(-2)])
        self.assertEqual([m["difference"]["pp"] for m in left], [7, 6])
        self.assertEqual([m["difference"]["pp"] for m in right], [-9, -2])

    def test_winner_is_the_lower_rank_and_nobody_when_equal(self):
        rows = {r[0]: r[3] for r in compare_card._stats(player(globalRank=1, accuracy=90), player(globalRank=2, accuracy=95))}
        self.assertEqual((rows["Global rank"], rows["Accuracy"], rows["Play count"]), (0, 1, None))

    def test_text_fits_and_odd_characters_dont_break_it(self):
        short = canvas.shorten("進捗どうですか " * 9, 29, 800, 300)
        self.assertLessEqual(canvas.text_width(short, 29, 800), 300)
        self.assertEqual(canvas.text_width("🎉", 29), 0)
        self.assertEqual(canvas.shorten(None, 29, 800, 300), "Unknown")

    def test_only_known_hosts_are_downloaded(self):
        for url in ("http://cdn.rhythmtyper.net/a.png", "https://evil.com/a.png", "https://googleusercontent.com.evil.com/a",
                    "https://127.0.0.1/a", None, ""):
            self.assertFalse(canvas._allowed(url), url)
        self.assertTrue(canvas._allowed("https://cdn.rhythmtyper.net/a.png"))
        self.assertTrue(canvas._allowed("https://lh3.googleusercontent.com/a"))


class PagedCards(unittest.IsolatedAsyncioTestCase):
    async def test_turning_a_page_swaps_the_picture_and_links(self):
        async def page(i):
            return Card(BytesIO(b"x"), "score.png", "d", [("Open map", f"https://x.y/{i}")], f"page {i}")
        sent = {}

        class Interaction:
            class response:
                async def defer():
                    pass

            async def edit_original_response(**kwargs):
                sent.update(kwargs)
        view = Pages(1, page, 3, 0, await page(0))
        await view._go(Interaction, 2)
        self.assertEqual((sent["attachments"], sent["content"]), ([], "page 2"))
        self.assertEqual([i.url for i in view.children if i.url], ["https://x.y/2"])
        self.assertTrue(view.next.disabled)

    async def test_posts_fall_back_to_text_without_permission(self):
        sent = {}

        class Channel:
            class guild:
                me = None
            allowed = True

            def permissions_for(self, who):
                return type("P", (), {"attach_files": self.allowed})

            async def send(self, **kwargs):
                sent.clear()
                sent.update(kwargs)
        channel, card = Channel(), Card(BytesIO(b"x"), "a.png", "the facts", [("Play", "https://x.y")])
        for _ in range(2):  # the same card goes to several channels
            await post_card(channel, card, "hi")
            self.assertEqual((sent["content"], sent["file"].fp.read()), ("hi", b"x"))
        channel.allowed = False
        await post_card(channel, card, "hi")
        self.assertNotIn("file", sent)
        self.assertIn("the facts", sent["content"])


if __name__ == "__main__":
    unittest.main()
