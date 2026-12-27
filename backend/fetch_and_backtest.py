"""Fetch nflverse inputs and score NFL offensive lines without using game-day snaps."""

import argparse
import csv
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

if __package__:
    from . import bankroll
else:
    import bankroll


DATA = Path(__file__).resolve().parents[1] / "data"
BASE_URL = "https://github.com/nflverse/nflverse-data/releases/download"
DEFAULT_SEASONS = tuple(range(2021, 2026))
EASTERN = ZoneInfo("America/New_York")
POSITIONS = {"T": "T", "OT": "T", "G": "G", "OG": "G", "OL": "OL", "C": "C"}
DEFENSE = {"DT", "DE", "NT", "DL"}
AVAILABILITY = {"Out": 0.0, "Doubtful": 0.25, "Questionable": 0.75}
TARGETS = {"T": 2, "G": 2, "C": 1}
DL_SLOTS = 3
OFFENSE_BOUNDS = (72, 80, 280, 360)
DEFENSE_BOUNDS = (72, 80, 240, 360)
LOOKBACK = 4
VARIANTS = ("size_only", "size_and_injury")
METRICS = {"offense": "predictions", "trenches": "trenches_predictions"}
LINE_KEYS = {"offense": "line", "defense": "dline", "trenches": "trenches"}
FADE_THRESHOLDS = (("all", 0), ("three", 3), ("six_and_half", 6.5))
TIERS = {"small": "0–<2", "medium": "2–<5", "great_wall": "5+"}
ROSTER_STATUSES = {"ACT", "INA"}


def fetch(data_dir, asset, refresh=False, optional=False):
    path = data_dir / asset.rsplit("/", 1)[1]
    if path.is_file() and path.stat().st_size and not refresh:
        return path
    request = Request(f"{BASE_URL}/{asset}", headers={"User-Agent": "bills-93-metric"})
    try:
        with urlopen(request, timeout=45) as response:
            with NamedTemporaryFile(dir=data_dir, delete=False) as temp:
                try:
                    copyfileobj(response, temp)
                    temp.close()
                    with open(temp.name, encoding="utf-8-sig") as downloaded:
                        header = downloaded.readline()
                        if not header.startswith(("season,", "game_id,")):
                            raise ValueError(f"{asset}: unexpected CSV header")
                    Path(temp.name).replace(path)
                finally:
                    Path(temp.name).unlink(missing_ok=True)
    except HTTPError as error:
        if optional and error.code == 404:
            return None
        raise
    return path


def csv_rows(path):
    if path is not None:
        with path.open(encoding="utf-8-sig", newline="") as source:
            yield from csv.DictReader(source)


def kickoff(game):
    if not game["gametime"]:
        return None
    return datetime.fromisoformat(f'{game["gameday"]}T{game["gametime"]}').replace(tzinfo=EASTERN)


def load_rosters(path):
    rosters = defaultdict(dict)
    for row in csv_rows(path):
        depth = row["depth_chart_position"]
        primary = row["position"]
        position = POSITIONS.get(depth) or POSITIONS.get(primary)
        if not position:
            position = depth if depth in DEFENSE else primary if primary in DEFENSE else None
        player_id = row["gsis_id"] or row["pfr_id"]
        if not (position and player_id and row["height"] and row["weight"]):
            continue
        if row["status"] not in ROSTER_STATUSES:
            continue
        rosters[row["team"], int(row["week"])][player_id] = {
            "player_id": player_id,
            "pfr_id": row["pfr_id"],
            "name": row["full_name"],
            "position": position,
            "height_inches": float(row["height"]),
            "weight_lbs": float(row["weight"]),
        }
    return rosters


def load_snaps(path):
    offense, defense = defaultdict(dict), defaultdict(dict)
    for row in csv_rows(path):
        if not row["pfr_player_id"]:
            continue
        for snaps, column in ((offense, "offense_pct"), (defense, "defense_pct")):
            if row[column]:
                snaps[row["game_id"], row["team"]][row["pfr_player_id"]] = float(row[column])
    return offense, defense


def oline_snap_groups(roster_path, snap_path):
    personnel = {}
    for row in csv_rows(roster_path):
        role = POSITIONS.get(row["depth_chart_position"]) or POSITIONS.get(row["position"])
        if role and row["pfr_id"]:
            years = bankroll.integer(row.get("years_exp"))
            if years is None:
                entry = bankroll.integer(row.get("entry_year") or row.get("rookie_year"))
                years = int(row["season"]) - entry if entry is not None else None
            personnel[row["team"], int(row["week"]), row["pfr_id"]] = role, years
    snaps = defaultdict(dict)
    experience = {}
    for row in csv_rows(snap_path):
        player = row["pfr_player_id"]
        count = int(row["offense_snaps"] or 0)
        if not player or count <= 0:
            continue
        position, years = personnel.get((row["team"], int(row["week"]), player),
                                        (POSITIONS.get(row["position"]), None))
        if position in {"T", "G", "OL"}:
            key = (row["game_id"], row["team"])
            group = snaps[key]
            group[player] = max(group.get(player, 0), count)
            experience[key, player] = years
    rotations = {
        key: frozenset(sorted(group, key=lambda player: (-group[player], player))[:4])
        for key, group in snaps.items() if len(group) >= 4
    }
    young_snaps = {
        key: (sum(count for player, count in group.items() if experience[key, player] <= 1),
              sum(group.values()))
        for key, group in snaps.items() if all(experience[key, player] is not None for player in group)
    }
    return rotations, young_snaps


def top_four_by_game(roster_path, snap_path):
    return oline_snap_groups(roster_path, snap_path)[0]


def young_snap_share(counts):
    window = counts[-LOOKBACK:]
    if not window or any(count is None for count in window):
        return None
    total = sum(count[1] for count in window)
    return sum(count[0] for count in window) / total if total else None


def continuity(team, current, earlier, rotations):
    start = kickoff(current)
    if start is None:
        return None
    eligible = [g for g in earlier if int(g["week"]) < int(current["week"])
                and kickoff(g) is not None and kickoff(g) < start]
    last_three = eligible[-3:]
    if len(last_three) < 3:
        return None
    a, b, c = (rotations.get((g["game_id"], team)) for g in last_three)
    return len(a & b) + len(b & c) if a and b and c else None


def load_injuries(path):
    injuries = defaultdict(list)
    for row in csv_rows(path):
        modified = row.get("date_modified")
        published = datetime.fromisoformat(modified.replace("Z", "+00:00")) if modified else None
        injuries[row["team"], int(row["week"])].append(
            (row["gsis_id"], row["report_status"], published)
        )
    return injuries


def pregame_injuries(rows, start):
    latest = {}
    accepted = []
    for player_id, status, published in rows:
        if published is not None and (start is None or published >= start):
            continue
        accepted.append(published)
        previous = latest.get(player_id)
        if previous is None or (published and (previous[0] is None or published >= previous[0])):
            latest[player_id] = published, status
    coverage = ("missing" if not accepted else
                "untimestamped" if any(date is None for date in accepted) else "timestamped")
    return {player_id: status for player_id, (_, status) in latest.items()}, coverage


def fill(weights, candidates, goal, limits, history):
    """Fill clear vacancies by prior rotation rank, splitting tied ranks evenly."""
    ranks = {i: (limits[i] == 1.0, history[i]) for i in candidates}
    for rank in sorted(set(ranks.values()), reverse=True):
        batch = [i for i in candidates if ranks[i] == rank and limits[i] > weights[i]]
        while batch:
            vacancy = goal - sum(weights.values())
            if vacancy <= 1e-9:
                return
            share = vacancy / len(batch)
            for i in batch:
                weights[i] = min(limits[i], weights[i] + share)
            batch = [i for i in batch if limits[i] - weights[i] > 1e-9]


def project_line(players, targets, history, availability, baseline=None):
    limits = {i: availability.get(i, 1.0) for i in players}
    weights = dict.fromkeys(players, 0.0)
    for position, goal in targets.items():
        eligible = DEFENSE if position == "DL" else {position}
        ids = [i for i, player in players.items() if player["position"] in eligible]
        if baseline is None:
            total = sum(history[i] for i in ids)
            group = {i: history[i] * min(1.0, goal / total) if total else 0.0 for i in ids}
        else:
            group = {i: baseline[i] * limits[i] for i in ids}
        fill(group, ids, goal, limits, history)
        weights.update(group)
    if baseline is not None:
        for i, player in players.items():
            if player["position"] == "OL":
                weights[i] = baseline[i] * limits[i]
    interchangeable = [i for i, player in players.items() if player["position"] in {"T", "G", "OL"}]
    if interchangeable:
        center_total = sum(weights[i] for i in players if players[i]["position"] == "C")
        fill(weights, interchangeable, sum(targets[p] for p in targets if p != "C") + center_total,
             limits, history)
    return weights


def grade(height, weight, bounds=OFFENSE_BOUNDS):
    min_height, max_height, min_weight, max_weight = bounds
    return round(50 * (min(1, max(0, (height - min_height) / (max_height - min_height))) +
                       min(1, max(0, (weight - min_weight) / (max_weight - min_weight)))), 4)


def average_line(players, weights, expected_slots, bounds):
    total = sum(weights.values())
    if not total:
        return None
    height = sum(p["height_inches"] * weights[i] for i, p in players.items()) / total
    weight = sum(p["weight_lbs"] * weights[i] for i, p in players.items()) / total
    return {
        "grade": grade(height, weight, bounds),
        "height_inches": round(height, 3),
        "weight_lbs": round(weight, 3),
        "projected_slots": round(total, 4),
        "expected_slots": expected_slots,
    }


def line_group(players, history, reports, targets):
    defense = "DL" in targets
    bounds = DEFENSE_BOUNDS if defense else OFFENSE_BOUNDS
    prior_key = "prior_defense_snap_share" if defense else "prior_offense_snap_share"
    availability = {i: AVAILABILITY.get(reports.get(i), 1.0) for i in players}
    pure = project_line(players, targets, history, {})
    adjusted = project_line(players, targets, history, availability, baseline=pure)
    totals = sum(pure.values()), sum(adjusted.values())
    breakdown = []
    for i, player in players.items():
        breakdown.append({
            **{k: v for k, v in player.items() if k != "pfr_id"},
            "injury_status": reports.get(i) or None,
            "availability": availability[i],
            prior_key: round(history[i], 5),
            "size_only_snap_share": round(pure[i] / totals[0], 6) if totals[0] else 0,
            "projected_snap_share": round(adjusted[i] / totals[1], 6) if totals[1] else 0,
        })
    return {
        "size_only": average_line(players, pure, sum(targets.values()), bounds),
        "size_and_injury": average_line(players, adjusted, sum(targets.values()), bounds),
        "players": sorted(breakdown, key=lambda p: (-p["projected_snap_share"], p["name"])),
    }


def team_line(team, prior, rosters, snaps, reports, coverage, defense=False):
    history_games = [snaps[g["game_id"], team] for g in prior if (g["game_id"], team) in snaps][-LOOKBACK:]
    roster_week = next((int(g["week"]) for g in reversed(prior) if (team, int(g["week"])) in rosters), None)
    if roster_week is None or not history_games:
        return None
    players = {i: p for i, p in rosters[team, roster_week].items()
               if (p["position"] in DEFENSE) == defense}
    if not players:
        return None
    history = {
        i: sum(s.get(p["pfr_id"], 0) for s in history_games) / len(history_games)
        for i, p in players.items()
    }
    line = {
        "team": team,
        "roster_week": roster_week,
        "prior_games_used": len(history_games),
        "injury_report_coverage": coverage,
    }
    if defense:
        return {**line, **line_group(players, history, reports, {"DL": DL_SLOTS})}
    regular = {i: player for i, player in players.items() if player["position"] != "C"}
    centers = {i: player for i, player in players.items() if player["position"] == "C"}
    return {
        **line,
        **line_group(regular, history, reports, {"T": TARGETS["T"], "G": TARGETS["G"]}),
        "centers": line_group(centers, history, reports, {"C": TARGETS["C"]}),
    }


def combine_lines(offense, defense):
    if offense is None or defense is None:
        return None
    combined = {"team": offense["team"]}
    for variant in VARIANTS:
        ol, dl = offense[variant], defense[variant]
        combined[variant] = None if ol is None or dl is None else {
            "grade": round((ol["grade"] + dl["grade"]) / 2, 4),
            "offense_grade": ol["grade"], "defense_grade": dl["grade"],
        }
    return combined


def spread_outcome(raw_line, home, away, home_score, away_score):
    spread = float(raw_line) if raw_line not in (None, "") else None
    favorite = (home if spread > 0 else away if spread < 0 else None) if spread is not None else None
    cover_margin = None
    ats_winner = None
    if spread is None:
        result = "no_line"
    elif home_score is None or away_score is None:
        result = "pending"
    else:
        cover_margin = round(home_score - away_score - spread, 4)
        result = "push" if cover_margin == 0 else "cover"
        ats_winner = home if cover_margin > 0 else away if cover_margin < 0 else None
    return {
        "spread_line": spread, "vegas_favorite": favorite, "ats_result": result,
        "home_cover_margin": cover_margin, "ats_winner": ats_winner,
    }


def compare(home_line, away_line, variant):
    home = home_line and home_line[variant]
    away = away_line and away_line[variant]
    if home is None or away is None:
        return {"pick": None, "grade_gap": None, "tier": None}
    difference = round(home["grade"] - away["grade"], 4)
    gap = abs(difference)
    team = home_line["team"] if difference > 0 else away_line["team"] if difference < 0 else None
    return {"pick": team, "grade_gap": gap, "tier": "small" if gap < 2 else "medium" if gap < 5 else "great_wall"}


def score_games(schedule, rosters, snaps, injuries, defense_snaps=None, rotations=None, young_snaps=None):
    defense_snaps = defense_snaps or {}
    rotations = rotations or {}
    young_snaps = young_snaps or {}
    history = defaultdict(list)
    rotation_history = defaultdict(list)
    games = []
    ordered = sorted(schedule, key=lambda g: (g["gameday"], g["gametime"], g["game_id"]))
    for game in ordered:
        week = int(game["week"])
        start = kickoff(game)
        home, away = game["home_team"], game["away_team"]
        lines, dlines, trenches = {}, {}, {}
        for team in (home, away):
            prior = [p for p in history[team] if int(p["week"]) < week and
                     (p["gameday"] < game["gameday"] or
                      (start and kickoff(p) and kickoff(p) < start))]
            reports, coverage = pregame_injuries(injuries.get((team, week), ()), start)
            lines[team] = team_line(team, prior, rosters, snaps, reports, coverage)
            dlines[team] = team_line(
                team, prior, rosters, defense_snaps, reports, coverage, defense=True,
            )
            trenches[team] = combine_lines(lines[team], dlines[team])
        home_score = int(game["home_score"]) if game["home_score"] else None
        away_score = int(game["away_score"]) if game["away_score"] else None
        complete = home_score is not None and away_score is not None
        winner = (home if home_score > away_score else away) if complete and home_score != away_score else None
        result = {
            "game_id": game["game_id"],
            "season": int(game["season"]),
            "week": week,
            "game_type": game["game_type"],
            "gameday": game["gameday"],
            "kickoff": start.isoformat() if start else None,
            "home_team": home,
            "away_team": away,
            "home_score": home_score,
            "away_score": away_score,
            "neutral_site": game["location"] == "Neutral",
            "result": "pending" if not complete else "tie" if winner is None else "final",
            "winner": winner,
            **spread_outcome(game.get("spread_line"), home, away, home_score, away_score),
            "home_line": lines[home],
            "away_line": lines[away],
            "home_chemistry": continuity(home, game, rotation_history[home], rotations),
            "away_chemistry": continuity(away, game, rotation_history[away], rotations),
            "home_dline": dlines[home],
            "away_dline": dlines[away],
            "home_trenches": trenches[home],
            "away_trenches": trenches[away],
            "predictions": {v: compare(lines[home], lines[away], v) for v in VARIANTS},
            "trenches_predictions": {v: compare(trenches[home], trenches[away], v) for v in VARIANTS},
        }
        for side, team in (("home", home), ("away", away)):
            prior = [young_snaps.get((p["game_id"], team)) for p in rotation_history[team]
                     if start and int(p["week"]) < week and kickoff(p) and kickoff(p) < start]
            result[f"{side}_young_oline_snap_share"] = young_snap_share(prior)
            result[f"{side}_young_oline_snaps"] = young_snaps.get((game["game_id"], team)) if complete else None
        result.update(bankroll.enrich(game, result))
        games.append(result)
        for team in (home, away):
            if complete:
                rotation_history[team].append(game)
            if (game["game_id"], team) in snaps or (game["game_id"], team) in defense_snaps:
                history[team].append(game)
    return games


def accuracy(correct, count):
    if not count:
        return {"correct": correct, "picks": count, "win_pct": None, "wilson_95_pct": None}
    proportion = correct / count
    z = 1.96
    denominator = 1 + z**2 / count
    midpoint = (proportion + z**2 / (2 * count)) / denominator
    radius = z * math.sqrt((proportion * (1 - proportion) + z**2 / (4 * count)) / count) / denominator
    return {
        "correct": correct,
        "picks": count,
        "win_pct": round(100 * proportion, 2),
        "wilson_95_pct": [round(100 * max(0, midpoint - radius), 2), round(100 * min(1, midpoint + radius), 2)],
    }


def evaluate(games, variant, metric="offense"):
    key = METRICS[metric]
    decided = [g for g in games if g["winner"]]
    picks = [g for g in decided if g[key][variant]["pick"]]
    tiers = {}
    for tier in TIERS:
        group = [g for g in picks if g[key][variant]["tier"] == tier]
        tiers[tier] = accuracy(sum(g[key][variant]["pick"] == g["winner"] for g in group), len(group))
    home_games = [g for g in picks if not g["neutral_site"]]
    return {
        **accuracy(sum(g[key][variant]["pick"] == g["winner"] for g in picks), len(picks)),
        "completed_games": sum(g["result"] != "pending" for g in games),
        "decided_games_without_pick": len(decided) - len(picks),
        "ties": sum(g["result"] == "tie" for g in games),
        "home_baseline_non_neutral_same_picks": accuracy(
            sum(g["home_team"] == g["winner"] for g in home_games), len(home_games)
        ),
        "tiers": tiers,
    }


def ats_record(games, key, variant):
    decided = [g for g in games if g["ats_winner"]]
    wins = sum(g[key][variant]["pick"] == g["ats_winner"] for g in decided)
    return {
        **accuracy(wins, len(decided)),
        "losses": len(decided) - wins,
        "pushes": sum(g["ats_result"] == "push" for g in games),
    }


def evaluate_ats(games, variant, metric):
    key = METRICS[metric]
    picks = [g for g in games if g["result"] != "pending" and g[key][variant]["pick"]]
    fades = [g for g in picks if g["vegas_favorite"] and g[key][variant]["pick"] != g["vegas_favorite"]]
    return {
        **ats_record(picks, key, variant),
        "missing_line": sum(g["ats_result"] == "no_line" for g in picks),
        "tiers": {tier: ats_record([g for g in picks if g[key][variant]["tier"] == tier], key, variant)
                  for tier in TIERS},
        "favorite_fades": {
            label: ats_record([g for g in fades if abs(g["spread_line"]) >= minimum], key, variant)
            for label, minimum in FADE_THRESHOLDS
        },
    }


def is_timestamped(game):
    return all(game[key] and game[key]["injury_report_coverage"] == "timestamped"
               for key in ("home_line", "away_line"))


def is_paired(game):
    return all(game["predictions"][v]["pick"] for v in VARIANTS)


def summarize(games):
    paired = [g for g in games if is_paired(g)]
    timestamped = [g for g in paired if is_timestamped(g)]
    coverage = dict.fromkeys(("timestamped", "untimestamped", "missing", "no_line"), 0)
    for game in games:
        if game["result"] != "pending":
            for key in ("home_line", "away_line"):
                line = game[key]
                coverage[line["injury_report_coverage"] if line else "no_line"] += 1
    return {
        "all_games": {v: evaluate(games, v) for v in VARIANTS},
        "trenches_straight_up": {v: evaluate(games, v, "trenches") for v in VARIANTS},
        "ats": {metric: {v: evaluate_ats(games, v, metric) for v in VARIANTS}
                for metric in METRICS},
        "paired_games": {v: evaluate(paired, v) for v in VARIANTS},
        "timestamped_paired_games": {v: evaluate(timestamped, v) for v in VARIANTS},
        "completed_team_game_injury_coverage": coverage,
    }


def rank_teams(games, metric="offense"):
    suffix = LINE_KEYS[metric]
    columns = ("grade", "offense_grade", "defense_grade") if metric == "trenches" else (
        "grade", "height_inches", "weight_lbs"
    )
    totals = defaultdict(list)
    chemistry = defaultdict(list)
    for game in games:
        if game["game_type"] != "REG" or game["result"] == "pending":
            continue
        for key in (f"home_{suffix}", f"away_{suffix}"):
            line = game[key]
            if line and line["size_and_injury"]:
                totals[line["team"]].append(line["size_and_injury"])
                if metric == "offense":
                    score = game[key.replace("_line", "_chemistry")]
                    if score is not None:
                        chemistry[line["team"]].append(score)
    rankings = [
        {
            "team": team,
            "games": len(lines),
            **{key: round(sum(line[key] for line in lines) / len(lines), 3)
               for key in columns},
        }
        for team, lines in totals.items()
    ]
    if metric == "offense":
        for row in rankings:
            scores = chemistry[row["team"]]
            row["chemistry_pct"] = round(100 * sum(scores) / (8 * len(scores)), 2) if scores else None
            row["chemistry_games"] = len(scores)
    return sorted(rankings, key=lambda r: (-r["grade"], r["team"]))


def make_bundle(data_dir, seasons, refresh):
    data_dir.mkdir(parents=True, exist_ok=True)
    schedule = fetch(data_dir, "schedules/games.csv", refresh)
    selected = {season: [] for season in seasons}
    for row in csv_rows(schedule):
        if int(row["season"]) in selected:
            selected[int(row["season"])].append(row)
    season_data = []
    all_games = []
    for season in seasons:
        if not selected[season]:
            raise ValueError(f"{season}: no scheduled games found")
        roster = fetch(data_dir, f"weekly_rosters/roster_weekly_{season}.csv", refresh)
        snaps = fetch(data_dir, f"snap_counts/snap_counts_{season}.csv", refresh)
        injuries = fetch(data_dir, f"injuries/injuries_{season}.csv", refresh, optional=True)
        offense_snaps, defense_snaps = load_snaps(snaps)
        rotations, young_snaps = oline_snap_groups(roster, snaps)
        games = score_games(selected[season], load_rosters(roster), offense_snaps,
                            load_injuries(injuries), defense_snaps, rotations, young_snaps)
        rankings = rank_teams(games)
        by_week = defaultdict(list)
        for game in games:
            by_week[game["week"]].append(game)
        season_data.append({
            "season": season,
            "summary": summarize(games),
            "rankings": rankings,
            "defense_rankings": rank_teams(games, "defense"),
            "trenches_rankings": rank_teams(games, "trenches"),
            "top_teams": rankings[:5],
            "bottom_teams": list(reversed(rankings[-5:])),
            "weeks": [{"week": week, "games": by_week[week]} for week in sorted(by_week)],
        })
        all_games.extend(games)
    return {
        "schema_version": 3,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": {
            "name": "Great Wall Grade",
            "center_included": False,
            "lookback_team_games": LOOKBACK,
            "grade_bounds": {"height_inches": OFFENSE_BOUNDS[:2], "weight_lbs": OFFENSE_BOUNDS[2:]},
            "defense_grade_bounds": {"height_inches": DEFENSE_BOUNDS[:2], "weight_lbs": DEFENSE_BOUNDS[2:]},
            "defense_slots": DL_SLOTS,
            "trenches_offense_weight": 0.5,
            "ats_break_even_at_minus_110": round(100 * 110 / 210, 2),
            "favorite_fade_thresholds": dict(FADE_THRESHOLDS),
            "availability": AVAILABILITY,
            "gap_tiers": TIERS,
            "great_wall_dog_gap": bankroll.GREAT_WALL,
            "flat_bet_stake_cents": bankroll.STAKE_CENTS,
            "chemistry_total_overlap": 8,
        },
        "summary": summarize(all_games),
        "bankroll": bankroll.summarize(all_games, seasons),
        "travel_backtest": bankroll.travel_backtest(all_games, seasons),
        "seasons": season_data,
    }


def stat_line(stats):
    if stats["win_pct"] is None:
        return "no picks"
    lo, hi = stats["wilson_95_pct"]
    return f'{stats["win_pct"]:.2f}% ({stats["correct"]}/{stats["picks"]}; 95% Wilson {lo:.2f}–{hi:.2f}%)'


def ats_line(stats):
    return f'{stat_line(stats)}; {stats["correct"]}–{stats["losses"]}–{stats["pushes"]} W–L–P'


def print_summary(bundle):
    seasons = bundle["seasons"]
    summary = bundle["summary"]
    overall = summary["all_games"]
    print(f'Seasons covered: {", ".join(str(s["season"]) for s in seasons)}')
    print(f'Completed games: {overall["size_only"]["completed_games"]} including '
          f'{overall["size_only"]["ties"]} ties (excluded from accuracy)')
    for metric, label, su_key in (("offense", "O-Line Only", "all_games"),
                                  ("trenches", "Trenches (OL + DL)", "trenches_straight_up")):
        print(label)
        for variant in VARIANTS:
            su = summary[su_key][variant]
            ats = summary["ats"][metric][variant]
            print(f'  {variant}: Straight-up {stat_line(su)}; ATS {ats_line(ats)}')
        adjusted = summary["ats"][metric]["size_and_injury"]
        su_adjusted = summary[su_key]["size_and_injury"]
        print("  Straight-up home baseline (same picks, non-neutral): " +
              stat_line(su_adjusted["home_baseline_non_neutral_same_picks"]))
        print("  Straight-up by gap (Size + Injuries): " + "; ".join(
            f'{tier} {stat_line(stats)}' for tier, stats in su_adjusted["tiers"].items()
        ))
        print("  ATS by gap (Size + Injuries): " + "; ".join(
            f'{tier} {ats_line(stats)}' for tier, stats in adjusted["tiers"].items()
        ))
        print("  Favorite fades (Size + Injuries):")
        for key, minimum in FADE_THRESHOLDS:
            label = "All favorites" if not minimum else f"Favorites by {minimum:g}+ pts"
            print(f'    {label}: {ats_line(adjusted["favorite_fades"][key])}')
        print("  By season (Size + Injuries):")
        for season in seasons:
            stats = season["summary"]
            print(f'    {season["season"]}: SU {stat_line(stats[su_key]["size_and_injury"])}; '
                  f'ATS {ats_line(stats["ats"][metric]["size_and_injury"])}')
    print("ATS rate excludes pushes; -110 break-even is 52.38%.")
    for subset in ("paired_games", "timestamped_paired_games"):
        print(f'O-Line straight-up {subset}: ' +
              "; ".join(f'{v} {stat_line(s)}' for v, s in summary[subset].items()))
    latest = seasons[-1]
    for label, key in (("O-Line", "rankings"), ("D-Line", "defense_rankings"),
                       ("Trenches", "trenches_rankings")):
        print(f'{latest["season"]} {label} top/bottom 5: ' + " / ".join(
            ", ".join(f'{r["team"]} {r["grade"]:.2f}' for r in rows)
            for rows in (latest[key][:5], list(reversed(latest[key][-5:])))
        ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--seasons", type=int, nargs="+", default=DEFAULT_SEASONS)
    parser.add_argument("--refresh", action="store_true", help="Re-download the source files")
    args = parser.parse_args()
    bundle = make_bundle(args.data_dir, sorted(set(args.seasons)), args.refresh)
    output = args.data_dir / "backtest_results.json"
    with NamedTemporaryFile(dir=args.data_dir, encoding="utf-8", mode="w", delete=False) as temp:
        try:
            json.dump(bundle, temp, separators=(",", ":"), allow_nan=False)
            temp.write("\n")
            temp.close()
            Path(temp.name).replace(output)
        finally:
            Path(temp.name).unlink(missing_ok=True)
    print_summary(bundle)
    print(f'Wrote {output}')


if __name__ == "__main__":
    main()
