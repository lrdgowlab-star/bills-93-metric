import unittest
from copy import deepcopy

from backend import bankroll
from backend.fetch_and_backtest import continuity, score_games


def fixture(week=1, home="LA", away="BUF", start="13:00", **overrides):
    return {
        "game_id": f"game{week}", "season": "2025", "week": str(week), "game_type": "REG",
        "gameday": f"2025-09-{week * 6:02}", "gametime": start, "location": "Home",
        "home_team": home, "away_team": away, "home_score": "24", "away_score": "17",
        "home_rest": "7", "away_rest": "6", "home_moneyline": "135", "away_moneyline": "-150",
        "home_spread_odds": "-110", "away_spread_odds": "-112", "spread_line": "7", **overrides,
    }


class BankrollTests(unittest.TestCase):
    def test_shifts_and_neutral_games(self):
        west = bankroll.travel_flag(fixture())
        self.assertEqual((west["direction"], west["zones"], west["visitor_short_rest"]), ("west", 3, True))
        self.assertEqual(set(bankroll.travel_cohorts(west)), {"west3", "west2plus", "west2plus_short_rest"})
        east = bankroll.travel_flag(fixture(home="BUF", away="LA"))
        self.assertEqual(bankroll.travel_cohorts(east), ("east3", "east3_early"))
        self.assertEqual(bankroll.travel_cohorts(bankroll.travel_flag(fixture(home="BUF", away="LA", start="16:25"))),
                         ("east3",))
        self.assertIsNone(bankroll.travel_flag(fixture(location="Neutral")))
        self.assertIsNone(bankroll.travel_flag(fixture(home="KC", away="BUF")))

    def test_strict_pregame_chemistry_and_missing_rotation(self):
        old = [fixture(w) for w in range(1, 4)]
        current = fixture(4)
        rotations = {
            ("game1", "LA"): set("abcd"), ("game2", "LA"): set("abce"),
            ("game3", "LA"): set("abef"), ("game4", "LA"): set("abef"),
            ("game5", "LA"): set("abef"),
        }
        self.assertEqual(continuity("LA", current, old + [current, fixture(5)], rotations), 6)
        self.assertIsNone(continuity("LA", current, old[1:], rotations))
        self.assertIsNone(continuity("BUF", current, old, rotations))
        game = score_games(old + [current], {}, {}, {}, rotations=rotations)[-1]
        self.assertEqual(game["home_chemistry"], 6)
        self.assertIsNone(game["away_chemistry"])

    def test_prices_push_unsettled_and_home_travel_benchmark(self):
        game = score_games([fixture()], {}, {}, {})[0]
        self.assertEqual(game["betting"]["moneyline"]["home"]["profit_cents"], 13_500)
        self.assertTrue(game["betting"]["moneyline"]["home"]["underdog"])
        self.assertFalse(game["betting"]["ats"]["home"]["underdog"])
        self.assertEqual(game["betting"]["ats"]["home"]["outcome"], "push")
        self.assertEqual(bankroll.settle(-110, 1, True)["profit_cents"], 9_091)
        self.assertIsNone(bankroll.settle(None, 1, True)["profit_cents"])
        self.assertIsNone(bankroll.settle(-110, None, True)["profit_cents"])
        cohort = bankroll.travel_backtest([game], [2024, 2025])["west3"]
        self.assertEqual(cohort["home"]["moneyline"]["profitable_seasons"], 1)
        self.assertEqual(cohort["home"]["ats"]["pushes"], 1)
        self.assertIsNone(cohort["home"]["ats"]["win_pct"])
        self.assertEqual(cohort["line"]["moneyline"]["bets"], 0)

    def test_signal_thresholds_use_market_specific_underdogs(self):
        row = fixture()
        game = score_games([row], {}, {}, {})[0]
        game["predictions"]["size_and_injury"] = {"pick": "LA", "grade_gap": 10}
        game["home_chemistry"], game["away_chemistry"] = 8, 6
        game["home_young_oline_snap_share"], game["away_young_oline_snap_share"] = 0, 0.25
        game.update(bankroll.enrich(row, game))
        self.assertTrue(game["signals"]["moneyline"]["great_wall_dog"])
        self.assertTrue(game["signals"]["moneyline"]["chemistry_dog"])
        self.assertFalse(game["signals"]["ats"]["great_wall_dog"])
        self.assertTrue(game["signals"]["ats"]["chemistry"])
        self.assertFalse(game["signals"]["moneyline"]["trench_bullies_fav"])
        self.assertTrue(game["signals"]["ats"]["trench_bullies_fav"])
        self.assertTrue(game["vet_line_edge"])
        self.assertTrue(game["signals"]["moneyline"]["vet_line_dog"])
        self.assertFalse(game["signals"]["ats"]["vet_line_dog"])
        self.assertTrue(game["signals"]["moneyline"]["buffalo_stampede"])
        self.assertFalse(game["signals"]["ats"]["buffalo_stampede"])
        book = bankroll.summarize([game], [2025])
        self.assertEqual(book["great_wall_dog"]["moneyline"]["net_cents"], 13_500)
        self.assertEqual(book["great_wall_dog"]["ats"]["bets"], 0)
        self.assertEqual(book["buffalo_stampede"]["moneyline"]["net_cents"], 13_500)
        self.assertEqual(book["buffalo_stampede"]["ats"]["bets"], 0)
        self.assertEqual(book["trench_bullies_fav"]["moneyline"]["bets"], 0)
        self.assertEqual(book["trench_bullies_fav"]["ats"]["pushes"], 1)
        self.assertEqual(book["vet_line_dog"]["moneyline"]["net_cents"], 13_500)
        self.assertEqual(book["vet_line_dog"]["ats"]["bets"], 0)
        game["away_chemistry"] = 8
        self.assertFalse(bankroll.enrich(row, game)["signals"]["moneyline"]["chemistry"])
        for share in (0, None):
            game["away_young_oline_snap_share"] = share
            self.assertFalse(bankroll.enrich(row, game)["vet_line_edge"])

    def test_stampede_requires_both_size_and_a_known_strict_chemistry_edge(self):
        row = fixture()
        game = score_games([row], {}, {}, {})[0]
        game["home_chemistry"] = 8
        for gap, visiting_chemistry in ((9.99, 6), (10, 8), (10, None)):
            with self.subTest(gap=gap, visiting_chemistry=visiting_chemistry):
                game["predictions"]["size_and_injury"] = {"pick": "LA", "grade_gap": gap}
                game["away_chemistry"] = visiting_chemistry
                self.assertFalse(bankroll.enrich(row, game)["signals"]["moneyline"]["buffalo_stampede"])

    def test_vet_line_stacks_only_count_bets_in_both_cohorts(self):
        row = fixture()
        original = score_games([row], {}, {}, {})[0]
        original["predictions"]["size_and_injury"] = {"pick": "LA", "grade_gap": 10}
        original["home_chemistry"], original["away_chemistry"] = 8, 6
        original["home_young_oline_snap_share"] = 0.10
        games = []
        for gap, opponent_share, chemistry in (
            (10, 0.25, 6), (10, 0.05, 6), (10, None, 6), (9, 0.25, 6), (10, 0.1, 8),
        ):
            game = deepcopy(original)
            game["predictions"]["size_and_injury"]["grade_gap"] = gap
            game["away_young_oline_snap_share"] = opponent_share
            game["away_chemistry"] = chemistry
            game.update(bankroll.enrich(row, game))
            games.append(game)
        book = bankroll.summarize(games, [2025])
        stampede = book["buffalo_stampede"]["moneyline"]
        self.assertEqual(stampede["bets"], 3)
        self.assertEqual(stampede["with_vet_line"]["bets"], 1)
        self.assertEqual(stampede["with_vet_line"]["net_cents"], 13_500)
        self.assertEqual(stampede["without_vet_line"]["bets"], 1)
        self.assertEqual(book["great_wall_dog"]["moneyline"]["bets"], 4)
        great_wall_only = book["great_wall_no_chemistry"]["moneyline"]
        self.assertEqual(great_wall_only["with_vet_line"]["bets"], 0)
        self.assertEqual(great_wall_only["without_vet_line"]["wins"], 1)
        self.assertEqual(book["all"]["moneyline"]["with_vet_line"]["bets"], 2)
        self.assertEqual(book["all"]["moneyline"]["without_vet_line"]["bets"], 2)
        self.assertEqual(book["chemistry_dog"]["moneyline"]["with_vet_line"]["bets"], 2)
        self.assertEqual(book["chemistry"]["ats"]["with_vet_line"]["pushes"], 2)
        empty = book["buffalo_stampede"]["ats"]["with_vet_line"]
        self.assertEqual(empty["bets"], 0)
        self.assertIsNone(empty["win_pct"])
        self.assertIsNone(book["buffalo_stampede"]["ats"]["without_vet_line"]["roi_pct"])

    def test_favorite_requires_a_strict_market_favorite_and_chemistry_edge(self):
        for odds, spread, chemistry, expected in (
            ("-170", "3.5", 6, (True, True)),
            ("-150", "0", 6, (False, False)),
            ("", "", 6, (False, False)),
            ("-170", "3.5", 8, (False, False)),
            ("-170", "3.5", None, (False, False)),
        ):
            with self.subTest(odds=odds, spread=spread, chemistry=chemistry):
                row = fixture(home_moneyline=odds, spread_line=spread)
                game = score_games([row], {}, {}, {})[0]
                game["predictions"]["size_and_injury"] = {"pick": "LA", "grade_gap": 5}
                game["home_chemistry"], game["away_chemistry"] = 8, chemistry
                signals = bankroll.enrich(row, game)["signals"]
                self.assertEqual(tuple(signals[market]["trench_bullies_fav"] for market in ("moneyline", "ats")),
                                 expected)
