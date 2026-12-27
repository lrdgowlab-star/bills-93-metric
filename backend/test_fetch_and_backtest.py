import unittest

from backend import fetch_and_backtest as model


def player(i, position, height=76, weight=320):
    return {
        "player_id": i, "pfr_id": i, "name": i, "position": position,
        "height_inches": height, "weight_lbs": weight,
    }


def game(week, home_score="24", away_score="17"):
    return {
        "game_id": f"game{week}", "season": "2024", "week": str(week), "game_type": "REG",
        "gameday": f"2024-09-{week * 7:02}", "gametime": "13:00", "location": "Home",
        "home_team": "BUF", "away_team": "DAL", "home_score": home_score, "away_score": away_score,
    }


class LineTests(unittest.TestCase):
    def test_young_snap_share_excludes_current_and_later_games(self):
        games = [game(1), game(2), game(3, "", "")]
        young = {("game1", "BUF"): (0, 20), ("game2", "BUF"): (15, 30), ("game3", "BUF"): (10, 10)}
        first, second, pending = model.score_games(games, {}, {}, {}, young_snaps=young)
        self.assertIsNone(first["home_young_oline_snap_share"])
        self.assertEqual(second["home_young_oline_snap_share"], 0)
        self.assertEqual(pending["home_young_oline_snap_share"], 0.3)
        self.assertIsNone(pending["home_young_oline_snaps"])
        self.assertIsNone(pending["away_young_oline_snap_share"])
        self.assertEqual(model.young_snap_share([(20, 20)] + [(0, 20)] * 4), 0)
        self.assertIsNone(model.young_snap_share([(0, 20), None]))

    def test_injury_transfers_to_same_position_backup(self):
        players = {
            i: player(i, p, weight=w) for i, p, w in
            [("t1", "T", 350), ("t2", "T", 335), ("t3", "T", 305), ("t4", "T", 300),
             ("g1", "G", 320), ("g2", "G", 315)]
        }
        history = dict(t1=1, t2=0.8, t3=0.2, t4=0, g1=1, g2=1)
        line = model.line_group(players, history, {"t1": "Out", "t2": "Questionable"}, {"T": 2, "G": 2})
        projected = {p["player_id"]: p for p in line["players"]}
        self.assertEqual(line["size_and_injury"]["projected_slots"], 4)
        self.assertEqual(projected["t1"]["projected_snap_share"], 0)
        self.assertEqual(projected["t2"]["projected_snap_share"], 0.15)
        self.assertEqual(projected["t3"]["projected_snap_share"], 0.25)
        self.assertEqual(projected["t4"]["projected_snap_share"], 0.1)
        self.assertEqual(projected["g1"]["projected_snap_share"], 0.25)
        self.assertLess(line["size_and_injury"]["grade"], line["size_only"]["grade"])

    def test_empty_or_all_unavailable_line(self):
        self.assertIsNone(model.line_group({}, {}, {}, {"C": 1})["size_only"])
        center = model.line_group({"c": player("c", "C")}, {"c": 1}, {"c": "Out"}, {"C": 1})
        self.assertIsNotNone(center["size_only"])
        self.assertIsNone(center["size_and_injury"])

    def test_generic_ol_can_fill_uncovered_guard_or_tackle_slots(self):
        line = model.line_group({"x": player("x", "OL")}, {"x": 0.5}, {}, {"T": 2, "G": 2})
        self.assertEqual(line["size_only"]["projected_slots"], 1)
        self.assertEqual(line["size_only"], line["size_and_injury"])

    def test_fixed_grade_bounds(self):
        self.assertEqual(model.grade(60, 100), 0)
        self.assertEqual(model.grade(76, 320), 50)
        self.assertEqual(model.grade(88, 450), 100)

    def test_only_latest_report_before_kickoff(self):
        start = model.kickoff(game(2))
        rows = [
            ("a", "Questionable", start.replace(hour=10)),
            ("a", "Doubtful", start.replace(hour=11)),
            ("a", "Out", start),
            ("b", "Out", start.replace(hour=14)),
        ]
        self.assertEqual(model.pregame_injuries(rows, start), ({"a": "Doubtful"}, "timestamped"))
        self.assertEqual(model.pregame_injuries(rows, None), ({}, "missing"))
        self.assertEqual(model.pregame_injuries([("a", "Out", None)], start), ({"a": "Out"}, "untimestamped"))

    def test_week_one_skipped_and_current_rosters_and_snaps_not_used(self):
        games = [game(1), game(2)]
        rosters = {
            ("BUF", 1): {"a": player("a", "T", 78), "b": player("b", "T", 78), "c": player("c", "C", 72)},
            ("DAL", 1): {"x": player("x", "T", 75)},
            ("DAL", 2): {"y": player("y", "T", 80)},
        }
        snaps = {
            ("game1", "BUF"): {"a": 1, "b": 1, "c": 1},
            ("game1", "DAL"): {"x": 1},
            ("game2", "BUF"): {"a": 0, "b": 0, "c": 0},
        }
        first, second = model.score_games(games, rosters, snaps, {})
        self.assertIsNone(first["home_line"])
        self.assertEqual(second["home_line"]["size_only"]["height_inches"], 78)
        self.assertEqual(second["home_line"]["players"][0]["prior_offense_snap_share"], 1)
        self.assertEqual(second["home_line"]["centers"]["size_only"]["height_inches"], 72)
        self.assertEqual(second["away_line"]["players"][0]["player_id"], "x")
        self.assertEqual(second["predictions"]["size_only"]["pick"], "BUF")

    def test_tie_and_pending_games_do_not_count_as_losses(self):
        first, second = model.score_games([game(1, "17"), game(2, "", "")], {}, {}, {})
        self.assertEqual(first["result"], "tie")
        self.assertEqual(second["result"], "pending")
        stats = model.evaluate([first, second], "size_only")
        self.assertEqual(stats["completed_games"], 1)
        self.assertEqual(stats["ties"], 1)
        self.assertIsNone(stats["win_pct"])

    def test_defensive_rotation_uses_only_prior_defensive_snaps(self):
        rosters = {
            ("BUF", 1): {i: player(i, pos) for i, pos in
                         [("a", "DT"), ("b", "DE"), ("c", "NT"), ("d", "DL"), ("t", "T")]},
            ("DAL", 1): {"e": player("e", "DE"), "x": player("x", "G")},
        }
        offense = {("game1", "BUF"): {"t": 1, "d": 1}, ("game1", "DAL"): {"x": 1}}
        defense = {
            ("game1", "BUF"): {"a": 1, "b": 1, "c": 1},
            ("game1", "DAL"): {"e": 1},
            ("game2", "BUF"): {"d": 1},
        }
        start = model.kickoff(game(2))
        first, second = model.score_games(
            [game(1), game(2)], rosters, offense,
            {("BUF", 2): [("c", "Out", start.replace(hour=11))]}, defense,
        )
        self.assertIsNone(first["home_dline"])
        self.assertEqual([p["player_id"] for p in second["home_line"]["players"]], ["t"])
        players = {p["player_id"]: p for p in second["home_dline"]["players"]}
        self.assertEqual(players["d"]["prior_defense_snap_share"], 0)
        self.assertEqual(players["c"]["projected_snap_share"], 0)
        self.assertAlmostEqual(players["d"]["projected_snap_share"], 1 / 3, places=5)
        combined = second["home_trenches"]["size_and_injury"]
        self.assertEqual(combined["grade"], round((combined["offense_grade"] + combined["defense_grade"]) / 2, 4))

    def test_spread_sign_from_nflverse_examples(self):
        cases = [
            ("10", "TB", "DAL", 31, 29, "TB", "DAL"),
            ("-1.5", "KC", "SF", 25, 22, "SF", "KC"),
            ("0", "BUF", "DAL", 24, 21, None, "BUF"),
        ]
        for spread, home, away, hs, aws, favorite, cover in cases:
            with self.subTest(spread=spread):
                result = model.spread_outcome(spread, home, away, hs, aws)
                self.assertEqual(result["vegas_favorite"], favorite)
                self.assertEqual(result["ats_winner"], cover)

    def test_ats_pushes_and_fade_thresholds(self):
        fixtures = [("7", 24, 17), ("3", 23, 21), ("3", 31, 21), ("-1", 21, 20), ("", 24, 17)]
        games = []
        for spread, hs, aws in fixtures:
            result = model.spread_outcome(spread, "BUF", "DAL", hs, aws)
            pick = {"pick": "DAL", "tier": "small"}
            games.append({"result": "final", "predictions": {"size_and_injury": pick}, **result})
        self.assertEqual(games[0]["ats_result"], "push")
        self.assertIsNone(games[0]["ats_winner"])
        self.assertEqual(model.spread_outcome("7", "BUF", "DAL", None, None)["ats_result"], "pending")
        result = model.evaluate_ats(games, "size_and_injury", "offense")
        self.assertEqual((result["correct"], result["losses"], result["pushes"], result["missing_line"]), (1, 2, 1, 1))
        self.assertEqual(result["win_pct"], 33.33)
        self.assertEqual(result["favorite_fades"]["three"]["win_pct"], 50)
        self.assertEqual(result["favorite_fades"]["six_and_half"]["pushes"], 1)
        self.assertIsNone(result["favorite_fades"]["six_and_half"]["win_pct"])


if __name__ == "__main__":
    unittest.main()
