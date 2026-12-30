import unittest

from utils import farm, mapsearch, pp


def chart(name, stars, nc=None, length=60):
    return {"name": name, "starRating": stars, "starRatingNC": nc, "starRatingHT": None, "overallDifficulty": 5,
            "overallDifficultyNC": 7, "overallDifficultyHT": 4, "length": length, "backgroundUrl": None}


def mapset(map_id, *charts):
    return {"mapsetId": map_id, "songName": map_id, "bpm": 100, "difficulties": list(charts)}


def play(map_id, name, points, mods=()):
    return {"bid": map_id, "diff": name, "pp": points, "mods": list(mods)}


class FarmTest(unittest.TestCase):
    def setUp(self):
        self.search = mapsearch.read("")[0]
        # Someone who gets half of the full pp on everything from 3 to 5 stars
        self.maps = [mapset(f"m{i}", chart("x", 3 + i / 10, 4 + i / 10)) for i in range(21)]
        self.plays = [play(m["mapsetId"], "x", pp.strain_from_stars(m["difficulties"][0]["starRating"]) / 2) for m in self.maps]
        self.skill = farm.read_skill(self.plays, {m["mapsetId"]: m for m in self.maps})

    def test_stars_give_the_games_pp(self):
        # A real 98.39% play with 5 misses on 9.82 stars is worth 333.26pp
        strain = pp.strain_from_stars(9.82)
        self.assertAlmostEqual(strain, 372.51, delta=0.1)
        self.assertAlmostEqual(pp.strain_from_stars(5), pp.strain_from_stars(5.000001), delta=0.01)

    def test_skill_comes_from_the_plays(self):
        self.assertAlmostEqual(self.skill.share(4, "NM"), 0.5)
        self.assertEqual(self.skill.speeds, ["NM"])
        self.assertLess(self.skill.reach, 5)

    def test_best_gain_first_and_nothing_already_beaten(self):
        fresh = [mapset("low", chart("x", 3.1)), mapset("high", chart("x", 4.4)), mapset("too hard", chart("x", 9))]
        picks = farm.find(self.maps + fresh, self.plays, self.skill, ["NM"], self.search)
        self.assertEqual([p.map["mapsetId"] for p in picks], ["high", "low"])
        self.assertTrue(all(p.gain > 0 for p in picks))

    def test_an_old_play_is_replaced_not_added(self):
        better = [mapset("m5", chart("x", 3.5, 4.4))]
        pick, = farm.find(better, self.plays, self.skill, ["NC"], self.search)
        self.assertGreater(pick.now, 0)
        values = [p["pp"] for p in self.plays]
        after = pp.weighted_total([v for v in values if v != pick.now] + [pick.pp])
        self.assertAlmostEqual(pick.gain, after - pp.weighted_total(values))

    def test_filters_count_the_mod(self):
        maps = [mapset("a", chart("x", 3, 4.2, length=90))]
        for text, speed, found in (("length<1:10", "NC", 1), ("length<1:10", "NM", 0), ("bpm>140", "NC", 1), ("stars>4", "NC", 1), ("stars>4", "NM", 0)):
            picks = farm.find(maps, self.plays, self.skill, [speed], mapsearch.read(text)[0])
            self.assertEqual(len(picks), found, (text, speed))

    def test_unknown_stars_and_new_players(self):
        self.assertEqual(farm.find([mapset("a", chart("x", 3))], self.plays, self.skill, ["NC", "HT"], self.search), [])
        self.assertEqual(farm.read_skill([], {}).plays, [])

    def test_only_farm_maps_when_asked(self):
        maps = [mapset("a", chart("x", 4.4)), mapset("b", chart("x", 4.4))]
        plain, = [p for p in farm.find(maps, self.plays, self.skill, ["NM"], self.search) if p.map["mapsetId"] == "b"]
        pick, = farm.find(maps, self.plays, self.skill, ["NM"], self.search, known={("b", "x", "NM"): (9, 1.2)})
        self.assertAlmostEqual(pick.pp, plain.pp * 1.2)

    def test_study_finds_popular_and_generous_maps(self):
        maps = [mapset(f"m{i}", chart("x", 3 + i / 50, 5 + i / 50)) for i in range(100)]
        study = farm.Study(maps)
        for player in range(30):
            has = [0, 1] + [2 + (player * 7 + k * 3) % 98 for k in range(25)]  # 0 and 1 are in everybody's top plays
            share = lambda i: 0.2 if i == 1 else 0.5
            study.add({"topPlays": [play(f"m{i}", "x", pp.strain_from_stars(3 + i / 50) * share(i)) for i in dict.fromkeys(has)]})
        found = study.result()
        self.assertEqual(study.players, 30)
        self.assertIn(("m0", "x", "NM"), found)
        self.assertNotIn(("m1", "x", "NM"), found)  # everybody has it, but it pays badly
        self.assertLess(len(found), 10)
        self.assertEqual(farm.Study(maps).result(), {})

    def test_only_keeps_the_wanted_difficulties(self):
        maps = [mapset("a", chart("easy", 1), chart("hard", 4)), mapset("b", chart("easy", 1))]
        kept = farm.only(maps, lambda m, d: d["name"] == "hard")
        self.assertEqual([(m["mapsetId"], [d["name"] for d in m["difficulties"]]) for m in kept], [("a", ["hard"])])
        self.assertEqual(len(maps[0]["difficulties"]), 2)  # the shared list stays whole

    def test_asking_for_an_amount(self):
        picks = farm.find([mapset(f"n{i}", chart("x", 3 + i / 5)) for i in range(20)], self.plays, self.skill, ["NM"], self.search, 40)
        self.assertTrue(picks)
        self.assertTrue(all(abs(p.pp - 40) <= 3.2 for p in picks))


if __name__ == "__main__":
    unittest.main()
