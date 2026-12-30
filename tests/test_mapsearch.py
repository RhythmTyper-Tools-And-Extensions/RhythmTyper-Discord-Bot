import unittest
from unittest.mock import patch

from utils import mapsearch
from utils.errors import UserError


def song(name, mapper="m", artist="a", status="unranked", plays=0, stars=(5,), bpm=150, length=60, keys=30):
    return {"mapsetId": name + mapper, "songName": name, "artistName": artist, "mapper": mapper, "status": status,
            "playCount": plays, "bpm": bpm, "duration": length, "difficulties": [
                {"name": f"d{s}", "starRating": s, "overallDifficulty": s, "length": length, "keyCount": keys} for s in stars]}


class Reading(unittest.TestCase):
    def test_filters_come_out_of_the_text(self):
        search, rest = mapsearch.read("freedom stars>6 BPM>=180 dive len<1:30 status=ranked -s new")
        self.assertEqual(rest, "freedom dive")
        self.assertEqual((search.ranges["stars"][0], search.ranges["bpm"][0], search.ranges["length"][1]), (6, 180, 90))
        self.assertEqual((search.status, search.sort), ("ranked", "new"))

    def test_plain_text_is_left_alone(self):
        for text in ("2 phut hon", "a > b", "<3", "Re:Zero", "https://rhythmtyper.net/map/abc"):
            search, rest = mapsearch.read(text)
            self.assertEqual((rest, search.filtered), (text, False))

    def test_equals_means_the_whole_star(self):
        self.assertEqual(mapsearch.read("sr=6")[0].ranges["stars"], [6, 6.99])
        self.assertEqual(mapsearch.read("bpm=180")[0].ranges["bpm"], [180, 180])

    def test_nonsense_is_refused(self):
        for text in ("stars>abc", "stars>8 stars<3", "status=cool", "sort=x", "keys=12", "length<x"):
            with self.assertRaises(UserError, msg=text):
                mapsearch.read(text)


class Finding(unittest.IsolatedAsyncioTestCase):
    async def find(self, text, maps):
        """Runs a search against `maps`, matching words the way the API does"""
        async def fake(search=None, status="all", **_):
            words = (search or "").lower().split()
            return {"hasMore": False, "maps": [m for m in maps if status in ("all", m["status"]) and all(
                w in f"{m['songName']} {m['artistName']} {m['mapper']} {m.get('tags', '')}".lower() for w in words)]}
        search, search.text = mapsearch.read(text)
        with patch("utils.api.search_maps", fake):
            found, note = await mapsearch.find(search)
        return [m["songName"] for m in found], note, search

    async def test_exact_title_beats_more_played(self):
        names, note, _ = await self.find("king", [song("Woodpecking", plays=900), song("KING", plays=5), song("King Slime", plays=50)])
        self.assertEqual((names, note), (["KING", "King Slime", "Woodpecking"], None))

    async def test_typos_find_the_closest_name(self):
        names, note, _ = await self.find("fredom dive", [song("FREEDOM DiVE"), song("Dive into you")])
        self.assertEqual(names, ["FREEDOM DiVE"])
        self.assertIn("closest", note)

    async def test_tag_matches_say_so(self):
        names, note, _ = await self.find("phut hon", [{**song("SACRIFICE"), "tags": "phut hon"}])
        self.assertEqual(names, ["SACRIFICE"])
        self.assertIn("tags", note)

    async def test_filters_apply_and_pick_a_fitting_difficulty(self):
        maps = [song("Slow", bpm=100), song("Fast", bpm=200, stars=(3, 6, 9)), song("Fast easy", bpm=200, stars=(1,))]
        names, _, search = await self.find("bpm>180 stars>5 stars<7 status=all", maps)
        self.assertEqual(names, ["Fast"])
        self.assertEqual(search.pick(maps[1])["name"], "d6")

    async def test_unranked_maps_are_tried_when_no_ranked_one_fits(self):
        names, note, _ = await self.find("bpm>180", [song("Fast", bpm=200)])
        self.assertEqual(names, ["Fast"])
        self.assertIn("unranked", note)


class ReadForPlays(unittest.TestCase):
    def test_sorting_plays_is_left_alone(self):
        search, rest = mapsearch.read("alan stars=9 +NC -s acc", plays=True)
        self.assertEqual((search.ranges, search.sort, rest), ({"stars": [9, 9.99]}, None, "alan +NC -s acc"))
        for text in ("sort=new", "status=ranked"):
            with self.assertRaises(UserError):
                mapsearch.read(text, plays=True)

    def test_filters_only(self):
        self.assertFalse(mapsearch.read_filters(None).filtered)
        for text in ("stars>5 alan", "-s acc"):
            with self.assertRaises(UserError):
                mapsearch.read_filters(text, plays=True)


if __name__ == "__main__":
    unittest.main()
