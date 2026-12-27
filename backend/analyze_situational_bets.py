"""Run the cached O-Line situational backtest: python3 -m backend.analyze_situational_bets."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from backend.bankroll import implied_probability
from backend.fetch_and_backtest import DATA, continuity, csv_rows, top_four_by_game


SEASONS = tuple(range(2021, 2026))
STAKE = Decimal(100)
CENT = Decimal("0.01")


@dataclass(frozen=True)
class Ticket:
    season: int
    underdog: bool
    result: str
    profit: Decimal
    filters: frozenset


def conditions(row, side, gap, own_continuity, other_continuity):
    other = "away" if side == "home" else "home"
    flags = set()
    if row["roof"] in {"outdoors", "open"}:
        temp = int(row["temp"]) if row["temp"] else None
        wind = int(row["wind"]) if row["wind"] else None
        if (temp is not None and temp <= 45) or (wind is not None and wind >= 12):
            flags.add("mud")
        if (temp is not None and temp <= 40) or (wind is not None and wind >= 15):
            flags.add("tight_mud")
    if own_continuity is not None and other_continuity is not None:
        if own_continuity >= other_continuity:
            flags.add("continuity")
        if own_continuity > other_continuity:
            flags.add("strict_continuity")
    if row["location"] != "Neutral":
        flags.add(side)
    if row[f"{side}_rest"] and row[f"{other}_rest"] and int(row[f"{side}_rest"]) > int(row[f"{other}_rest"]):
        flags.add("rest")
    if gap >= 5:
        flags.add("gap5")
    if gap >= 10:
        flags.add("gap10")
    return frozenset(flags)


def settle(season, odds, margin, underdog, flags):
    if margin < 0:
        return Ticket(season, underdog, "loss", -STAKE, flags)
    if margin == 0:
        return Ticket(season, underdog, "push", Decimal(0), flags)
    profit = STAKE * (Decimal(odds) / 100 if odds > 0 else Decimal(100) / abs(odds))
    return Ticket(season, underdog, "win", profit.quantize(CENT, rounding=ROUND_HALF_UP), flags)


def evaluate_season(rows, picks, rotations, season):
    history = defaultdict(list)
    markets = {"ML": [], "ATS": []}
    coverage = Counter()
    for row in sorted(rows, key=lambda g: (g["gameday"], g["gametime"], g["game_id"])):
        game = picks[row["game_id"]]
        home, away = row["home_team"], row["away_team"]
        prediction = game["predictions"]["size_and_injury"]
        pick = prediction["pick"]
        if pick:
            side, other = ("home", "away") if pick == home else ("away", "home")
            opp = away if side == "home" else home
            own = continuity(pick, row, history[pick], rotations)
            opposing = continuity(opp, row, history[opp], rotations)
            coverage["continuity_scored"] += own is not None and opposing is not None
            if row["roof"] in {"outdoors", "open"}:
                coverage["outdoor_picks"] += 1
                coverage["outdoor_weather_unavailable"] += not row["temp"] and not row["wind"]
            flags = conditions(row, side, prediction["grade_gap"], own, opposing)
            sign = 1 if side == "home" else -1
            home_margin = int(row["home_score"]) - int(row["away_score"])
            spread = Decimal(row["spread_line"])
            ml, ml_other = int(row[f"{side}_moneyline"]), int(row[f"{other}_moneyline"])
            ats = int(row[f"{side}_spread_odds"])
            ml_dog = implied_probability(ml) < implied_probability(ml_other)
            markets["ML"].append(settle(season, ml, sign * home_margin, ml_dog, flags))
            markets["ATS"].append(settle(season, ats, sign * (home_margin - spread), sign * spread < 0, flags))
        history[home].append(row)
        history[away].append(row)
    return markets, coverage


def summarize(tickets):
    outcomes = Counter(t.result for t in tickets)
    profits = dict.fromkeys(SEASONS, Decimal(0))
    for ticket in tickets:
        profits[ticket.season] += ticket.profit
    wins, losses, pushes = (outcomes[k] for k in ("win", "loss", "push"))
    bets = len(tickets)
    net = sum(profits.values())
    return {
        "bets": bets, "wins": wins, "losses": losses, "pushes": pushes,
        "win_rate": Decimal(100 * wins) / (wins + losses) if wins + losses else None,
        "net": net, "roi": Decimal(100) * net / (bets * STAKE) if bets else None,
        "profitable": sum(profit > 0 for profit in profits.values()), "by_season": profits,
    }


def percent(value):
    return "—" if value is None else f"{value:.2f}%"


def money(value):
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def report(markets):
    filters = [
        ("baseline", "No situational filter"), ("mud", "Mud Bowl"),
        ("tight_mud", "Mud Bowl: stricter"), ("continuity", "Continuity ≥ opponent"),
        ("strict_continuity", "Continuity > opponent"), ("rest", "Rest advantage"),
        ("gap5", "Grade gap ≥5"), ("gap10", "Grade gap ≥10"),
        ("home", "Home underdog"), ("away", "Away underdog"),
    ]
    for dogs_only in (False, True):
        print("Underdogs only" if dogs_only else "All O-Line picks")
        print("Filter | Market | Bets | W–L–P | Win % | Net | ROI | Profitable seasons | Annual net (2021 → 2025)")
        for key, name in filters:
            if not dogs_only and key in {"home", "away"}:
                continue
            for market, tickets in markets.items():
                filtered = [t for t in tickets if (not dogs_only or t.underdog)
                            and (key == "baseline" or key in t.filters)]
                if key == "tight_mud" and len(filtered) < 30:
                    print(f"{name} | {market} | {len(filtered)} | not reported: fewer than 30 bets")
                    continue
                s = summarize(filtered)
                record = f'{s["wins"]}–{s["losses"]}–{s["pushes"]}'
                annual = ", ".join(money(n) for n in s["by_season"].values())
                print(f'{name} | {market} | {s["bets"]} | {record} | {percent(s["win_rate"])} | '
                      f'{money(s["net"])} | {percent(s["roi"])} | {s["profitable"]}/5 | {annual}')
        print()


def main():
    bundle = json.loads((DATA / "backtest_results.json").read_text(encoding="utf-8"))
    schedule = defaultdict(list)
    for row in csv_rows(DATA / "games.csv"):
        if int(row["season"]) in SEASONS and row["home_score"] and row["away_score"]:
            schedule[int(row["season"])].append(row)
    bets = {"ML": [], "ATS": []}
    coverage = Counter()
    for season in bundle["seasons"]:
        year = season["season"]
        if year not in SEASONS:
            continue
        outcomes = {g["game_id"]: g for w in season["weeks"] for g in w["games"]}
        rotations = top_four_by_game(DATA / f"roster_weekly_{year}.csv", DATA / f"snap_counts_{year}.csv")
        markets, available = evaluate_season(schedule[year], outcomes, rotations, year)
        for market, tickets in markets.items():
            bets[market].extend(tickets)
        coverage.update(available)
    print("Seasons: 2021–2025; $100 per bet at archived side prices; pushes excluded from win %.")
    print("Weather, odds and 2025 injury timing is unverified. No current-game snaps enter continuity.")
    print(f'Coverage: {coverage["continuity_scored"]} picks scored for continuity; '
          f'{coverage["outdoor_weather_unavailable"]} of {coverage["outdoor_picks"]} outdoor/open picks missing weather.')
    print()
    report(bets)


if __name__ == "__main__":
    main()
