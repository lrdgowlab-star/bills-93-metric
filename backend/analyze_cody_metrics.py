"""Backtest pregame O-Line tags: python3 -m backend.analyze_cody_metrics [--json]."""

import argparse
import json
from collections import defaultdict
from fractions import Fraction

from backend.bankroll import MARKETS, season_stats
from backend.fetch_and_backtest import (
    DATA, LOOKBACK, POSITIONS, csv_rows, kickoff, load_injuries,
    load_rosters, load_snaps, pregame_injuries, score_games,
)


SEASONS = tuple(range(2021, 2026))
LINE_POSITIONS = {"T", "G", "OL"}
SERIOUS = {"Out", "Doubtful", "IR", "Injured Reserve"}
COHORTS = (
    "Baseline", "Fewer rookie snaps", "More rookie snaps", "Fewer young snaps",
    "More young snaps", "No projected rookie vs. projected rookie",
    "At least one projected rookie", "Fewer injury weeks (current season)",
    "Fewer injury weeks (current & prior season)", "Higher same-unit win rate",
)


def personnel(roster):
    identity, experience, reserves = {}, {}, defaultdict(set)
    for row in csv_rows(roster):
        team, week = row["team"], int(row["week"])
        player = row["gsis_id"] or row["pfr_id"]
        if not player:
            continue
        years = row["years_exp"]
        if not years:
            entry = row["entry_year"] or row["rookie_year"]
            if entry:
                years = int(row["season"]) - int(entry)
        if years != "":
            experience[team, week, player] = int(years)
        role = POSITIONS.get(row["depth_chart_position"]) or POSITIONS.get(row["position"])
        if role and row["pfr_id"]:
            identity[team, week, row["pfr_id"]] = (player, role)
        if row["status"] == "RES" and row["status_description_abbr"] == "R01":
            reserves[team, week].add(player)
    return identity, experience, reserves


def game_snaps(path, identity):
    groups = defaultdict(dict)
    for row in csv_rows(path):
        team, week = row["team"], int(row["week"])
        pfr = row["pfr_player_id"]
        player, role = identity.get((team, week, pfr), (pfr, POSITIONS.get(row["position"])))
        count = int(row["offense_snaps"] or 0)
        if player and count > 0 and role in LINE_POSITIONS:
            group = groups[row["game_id"], team]
            group[player] = max(count, group.get(player, 0))
    return groups


def prior_snaps(history):
    games = history[-LOOKBACK:]
    total = sum(item[0] for item in games)
    if not total or any(item[1] is None for item in games):
        return None, None
    return tuple(Fraction(sum(item[1][index] for item in games), total) for index in (0, 1))


def leaders(weights):
    return frozenset(sorted(weights, key=lambda player: (-weights[player], player))[:4]) if len(weights) >= 4 else None


def projected_unit(line):
    return leaders({p["player_id"]: p["projected_snap_share"] for p in line["players"]
                    if p["projected_snap_share"] > 0}) if line else None


def update_history(game, start, team, group, exp, reports, reserves, snaps, results, injuries, coverage):
    week = game["week"]
    known = {p: exp.get((team, week, p)) for p in group}
    totals = None if None in known.values() else (
        sum(group[p] for p, years in known.items() if years == 0),
        sum(group[p] for p, years in known.items() if years <= 1),
    )
    snaps[team].append((sum(group.values()), totals))
    actual = leaders(group)
    if actual is not None:
        results[team, actual].append(1 if game["winner"] == team else Fraction(1, 2) if not game["winner"] else 0)
    statuses, quality = pregame_injuries(reports.get((team, week), ()), start)
    if quality != "missing":
        coverage.add(team)
    for player in {p for p, status in statuses.items() if status in SERIOUS} | reserves.get((team, week), set()):
        injuries[player].add(week)


def tag_flags(own, opp):
    rookie, young, projected, injury, extended, unit = own
    opp_rookie, opp_young, opp_projected, opp_injury, opp_extended, opp_unit = opp
    return (
        True,
        comparable(rookie, opp_rookie),
        comparable(opp_rookie, rookie),
        comparable(young, opp_young),
        comparable(opp_young, young),
        projected is False and opp_projected is True,
        projected is True,
        comparable(injury, opp_injury),
        comparable(extended, opp_extended),
        comparable(opp_unit, unit),
    )


def comparable(first, second):
    return first is not None and second is not None and first < second


def features(game, side, exp, snaps, results, injuries, coverage, previous):
    team, week = game[side + "_team"], game["week"]
    line = game[side + "_line"]
    rookie, young = prior_snaps(snaps[team])
    unit = projected_unit(line)
    if unit is None:
        return rookie, young, None, None, None, None
    years = {exp.get((team, line["roster_week"], player)) for player in unit}
    record = results.get((team, unit))
    recent = sum(len(injuries[player]) for player in unit) if team in coverage else None
    longer = None if recent is None or previous is None else recent + sum(previous.get(p, 0) for p in unit)
    return (rookie, young, None if None in years else 0 in years, recent, longer,
            sum(record) / len(record) if record else None)


def analyze(data_dir=DATA, seasons=SEASONS):
    schedule = defaultdict(list)
    for row in csv_rows(data_dir / "games.csv"):
        schedule[int(row["season"])].append(row)
    book = defaultdict(list)
    previous = None
    for season in seasons:
        roster_path = data_dir / f"roster_weekly_{season}.csv"
        snaps_path = data_dir / f"snap_counts_{season}.csv"
        reports = load_injuries(data_dir / f"injuries_{season}.csv")
        dated = {key: [row for row in rows if row[2] is not None] for key, rows in reports.items()}
        identity, exp, reserves = personnel(roster_path)
        actual = game_snaps(snaps_path, identity)
        offense, _ = load_snaps(snaps_path)
        games = score_games(schedule[season], load_rosters(roster_path), offense, dated)
        snaps, results, injuries = defaultdict(list), defaultdict(list), defaultdict(set)
        coverage = set()
        starts = {row["game_id"]: kickoff(row) for row in schedule[season]}
        history = []
        completed = sorted((g for g in games if g["result"] != "pending" and starts[g["game_id"]]),
                           key=lambda g: starts[g["game_id"]])
        if any(a["week"] > b["week"] for a, b in zip(completed, completed[1:])):
            raise ValueError(f"{season}: NFL weeks overlap in kickoff order")
        for game in completed:
            start = starts[game["game_id"]]
            prior = [g for g in history if g["week"] < game["week"] and starts[g["game_id"]] < start]
            for earlier in prior:
                past = starts[earlier["game_id"]]
                for side in ("home", "away"):
                    team = earlier[side + "_team"]
                    update_history(earlier, past, team, actual.get((earlier["game_id"], team), {}),
                                   exp, reports, reserves, snaps, results, injuries, coverage)
                history.remove(earlier)
            history.append(game)
            side = game["pick_side"]
            if not side:
                continue
            other = "home" if side == "away" else "away"
            members = [features(game, s, exp, snaps, results, injuries, coverage, previous) for s in (side, other)]
            for cohort, use in zip(COHORTS, tag_flags(*members)):
                if not use:
                    continue
                for market in MARKETS:
                    ticket = game["betting"][market][side]
                    book["All picks", cohort, market].append((season, ticket))
                    if ticket["underdog"]:
                        book["Underdogs", cohort, market].append((season, ticket))
        for game in history:
            for side in ("home", "away"):
                update_history(game, starts[game["game_id"]], game[side + "_team"], {}, exp, reports,
                               reserves, snaps, results, injuries, coverage)
        previous = {player: len(weeks) for player, weeks in injuries.items()}
    return {market: {sample: {cohort: season_stats(book[sample, cohort, market], seasons)
                              for cohort in COHORTS} for sample in ("All picks", "Underdogs")} for market in MARKETS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Include exact by-season results as JSON")
    args = parser.parse_args()
    summary = analyze()
    if args.json:
        print(json.dumps(summary, indent=2))
        return
    print("2021–2025, $100 flat at archived prices; record = wins–losses–pushes.")
    for market, samples in summary.items():
        for sample, data in samples.items():
            print(f"\n{market.upper()} / {sample}")
            for label, stats in data.items():
                record = "–".join(str(stats[key]) for key in ("wins", "losses", "pushes"))
                win, roi = (f"{stats[k]:+.2f}%" if stats[k] is not None else "—" for k in ("win_pct", "roi_pct"))
                print(f"{label:45} {stats['bets']:4}  {record:12}  {win.lstrip('+'):>7}  "
                      f"${stats['net_cents'] / 100:+9,.2f}  {roi:>8}  {stats['profitable_seasons']}/{len(SEASONS)}")


if __name__ == "__main__":
    main()
