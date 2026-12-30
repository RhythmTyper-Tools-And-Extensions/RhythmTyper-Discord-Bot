"""python -m unittest"""
import unittest

from cogs.tracking import new_top_plays
from utils import db, fmt, mods, pp
from utils.args import parse
from utils.errors import UserError


class PP(unittest.TestCase):
    # Two real scores on the same difficulty with the same mods
    A = (333.2559824015477, 98.38709677419355, {"perfect": 845, "good": 18, "ok": 0, "miss": 5})
    B = (312.983496561289, 97.20622119815668, {"perfect": 829, "good": 29, "ok": 1, "miss": 9})

    def test_any_score_gives_the_same_strain(self):
        self.assertAlmostEqual(pp.strain_of(*self.A), pp.strain_of(*self.B), places=6)

    def test_one_score_predicts_another(self):
        _, accuracy, judgments = self.B
        self.assertAlmostEqual(pp.pp_for(pp.strain_of(*self.A), accuracy, judgments["miss"], 868), self.B[0], places=6)

    def test_if_fc(self):
        value, accuracy = pp.if_fc(*self.A)
        self.assertGreater(value, self.A[0])
        self.assertAlmostEqual(accuracy, 100 * (850 + 9) / 868)
        self.assertIsNone(pp.if_fc(200, 100, {"perfect": 100, "miss": 0}))
        self.assertIsNone(pp.if_fc(0, 90, {"perfect": 100, "miss": 3}))

    def test_accuracy_for_is_just_enough(self):
        strain = pp.strain_of(*self.A)
        for goal in (50, 109, 200.123, strain):
            needed = pp.accuracy_for(goal, strain)
            self.assertGreaterEqual(pp.pp_for(strain, needed), goal - 1e-6)
            self.assertLess(pp.pp_for(strain, needed - 0.11), goal)
        self.assertEqual((pp.accuracy_for(strain, strain), pp.accuracy_for(strain * 2, strain), pp.accuracy_for(0, strain)), (100, 100, 0))

    def test_all_misses(self):
        self.assertIsNone(pp.strain_of(0, 0, {"miss": 10}))

    def test_pp_needed_reaches_the_goal(self):
        plays = [200 - i for i in range(100)]
        need = pp.pp_needed(plays, pp.weighted_total(plays) + 50)
        self.assertAlmostEqual(pp.weighted_total([*plays, need]), pp.weighted_total(plays) + 50, places=4)
        self.assertEqual(pp.pp_needed(plays, 10), 0)


class Arguments(unittest.TestCase):
    def test_everything_at_once(self):
        args = parse('Alan1234 +ncsd 3 -s acc -d "F#ck You!"')
        self.assertEqual((args.user, args.mods, args.index, args.sort, args.difficulty),
                         ("Alan1234", ["NC", "SD"], 3, "acc", "F#ck You!"))

    def test_no_mods_is_not_any_mods(self):
        self.assertEqual(parse("+NM").mods, [])
        self.assertIsNone(parse("").mods)

    def test_number_usernames(self):
        self.assertEqual((parse("123").user, parse("123").index), ("123", None))

    def test_links_quotes_and_mistakes(self):
        self.assertEqual(parse("https://rhythmtyper.net/map/abc123").map_id, "abc123")
        self.assertEqual(parse("https://rhythmtyper.net/beatmap/abc123").map_id, "abc123")
        self.assertEqual(parse("don't").words, ["don't"])
        self.assertEqual(parse('"open').words, ["open"])
        for bad in ("+XY", "-i", "-i abc", "-i 0"):
            with self.assertRaises(UserError):
                parse(bad)
        with self.assertRaises(UserError):
            parse("two names").user


class Mods(unittest.TestCase):
    def test_board_grouping(self):
        self.assertTrue(mods.same(["DT"], ["NC", "SD"]))
        self.assertTrue(mods.same([], ["PF"]))
        self.assertFalse(mods.same(["DT", "SD"], ["NC"]))
        self.assertFalse(mods.same([], ["NC"]))

    def test_difficulty_values(self):
        d = {"starRating": 5, "starRatingNC": 6, "starRatingHT": 4, "overallDifficulty": 5,
             "overallDifficultyNC": 7.78, "overallDifficultyHT": 0}
        self.assertEqual((mods.stars(d, ["DT"]), mods.stars(d, ["SD"]), mods.od(d, ["HT"])), (6, 5, 0))
        self.assertEqual(mods.rate(["CR"], {"rate": 1.2}), 1.2)


class Formatting(unittest.TestCase):
    def test_player_text_cant_break_messages(self):
        self.assertNotIn("[", fmt.escape("x](http://evil) **a**"))
        self.assertNotIn("]", fmt.escape("x](http://evil) **a**"))
        self.assertLessEqual(len(fmt.escape("a" * 500, 60)), 60)

    def test_small_things(self):
        self.assertEqual(fmt.length(119.7), "2:00")
        self.assertEqual((fmt.number(180), fmt.number(7.78), fmt.number(0)), ("180", "7.78", "0"))
        found = fmt.find_difficulty([{"name": "Piger's Expert"}, {"name": "EXPERT"}, {"name": "Expert"}], "Expert")
        self.assertEqual(found["name"], "Expert")


class Database(unittest.TestCase):
    def setUp(self):
        db.close_db()
        db.init_db(":memory:")

    def tearDown(self):
        db.close_db()

    def test_account_moves_to_the_newest_link(self):
        db.set_link(1, "abc", "alan")
        db.set_link(2, "abc", "alan")
        self.assertIsNone(db.get_link(1))
        self.assertEqual(db.get_link(2)["user_id"], "abc")

    def test_peak_only_improves(self):
        self.assertEqual(db.update_peak("abc", 10, 100), (10, 100))
        self.assertEqual(db.update_peak("abc", 20, 200), (10, 100))
        self.assertEqual(db.update_peak("abc", 5, 300), (5, 300))

    def test_only_linked_people_join_the_server_board(self):
        db.remember_member(9, 1)
        db.set_link(1, "abc", "alan")
        db.remember_member(9, 1)
        db.remember_member(9, 1)
        self.assertEqual(len(db.fetch("SELECT * FROM guild_members")), 1)


class Tracker(unittest.TestCase):
    def test_only_new_plays_inside_the_top(self):
        plays = [{"at": "2026-01-03T00:00:00.000Z"}, {"at": "2026-01-01T00:00:00.000Z"},
                 {"at": "2026-01-02T12:00:00.000Z"}, {"at": "2026-01-09T00:00:00.000Z"}]
        tracker = {"last_seen": "2026-01-02T00:00:00+00:00", "top": 3}
        self.assertEqual([place for place, _ in new_top_plays({"topPlays": plays}, tracker)], [3, 1])


if __name__ == "__main__":
    unittest.main()
