import unittest
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from backend.analyze_cody_metrics import (
    COHORTS, features, prior_snaps, projected_unit, tag_flags, update_history,
)


class CodyMetricTests(unittest.TestCase):
    def test_prior_experience_uses_total_snaps_and_skips_unknowns(self):
        self.assertEqual(prior_snaps([(30, (15, 20)), (10, (0, 10))]), (Fraction(3, 8), Fraction(3, 4)))
        self.assertEqual(prior_snaps([(30, (15, 20)), (10, None)]), (None, None))
        self.assertEqual(prior_snaps([]), (None, None))

    def test_active_unit_and_prior_statuses(self):
        start = datetime(2025, 10, 1, tzinfo=timezone.utc)
        snaps, results, injuries = defaultdict(list), defaultdict(list), defaultdict(set)
        coverage = set()
        game = {"week": 1, "winner": "BUF"}
        reports = {("BUF", 1): [
            ("a", "Out", start - timedelta(hours=1)),
            ("b", "Out", start + timedelta(hours=1)),
            ("c", "Doubtful", start - timedelta(hours=1)),
        ]}
        ep = {("BUF", 1, player): 0 if player == "e" else 1 for player in "abcde"}
        reserves = {("BUF", 1): {"a", "e"}}
        update_history(game, start, "BUF", dict.fromkeys("abcd", 60), ep, reports, reserves,
                       snaps, results, injuries, coverage)
        self.assertEqual(dict(injuries), {"a": {1}, "c": {1}, "e": {1}})
        line = {"roster_week": 1, "players": [
            {"player_id": p, "projected_snap_share": 0.25 if p != "e" else 0} for p in "abcde"
        ]}
        self.assertEqual(projected_unit(line), frozenset("abcd"))
        current = {"week": 2, "home_team": "BUF", "home_line": line}
        self.assertEqual(features(current, "home", ep, snaps, results, injuries, coverage, {"a": 3}),
                         (0, 1, False, 2, 5, 1))
        current["home_line"] = None
        self.assertEqual(features(current, "home", ep, snaps, results, injuries, coverage, None),
                         (0, 1, None, None, None, None))

    def test_cohorts_require_strict_edges_and_known_comparators(self):
        own = (0, Fraction(1, 10), False, 0, None, Fraction(1, 2))
        opponent = (Fraction(1, 10), Fraction(1, 10), True, 1, 2, Fraction(1, 3))
        self.assertEqual([label for label, flag in zip(COHORTS, tag_flags(own, opponent)) if flag],
                         ["Baseline", "Fewer rookie snaps", "No projected rookie vs. projected rookie",
                          "Fewer injury weeks (current season)", "Higher same-unit win rate"])
