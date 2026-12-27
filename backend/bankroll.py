"""Settle archived bets and summarize O-Line and travel strategies."""

from collections import Counter
from decimal import Decimal, ROUND_HALF_UP


STAKE_CENTS = 10_000
GREAT_WALL = 10
MARKETS = ("moneyline", "ats")
STRATEGIES = ("all", "great_wall_dog", "chemistry_dog", "chemistry", "buffalo_stampede", "trench_bullies_fav", "vet_line_dog")
TRAVEL_STRATEGIES = ("home", "line", "line_dog", "chemistry", "chemistry_dog")
TRAVEL_COHORTS = {
    "west3": "East → West (3 zones)",
    "west2plus": "Westbound (2+ zones)",
    "east3": "West → East (3 zones)",
    "east3_early": "West → East (3 zones), 1 p.m. ET",
    "west2plus_short_rest": "Westbound (2+ zones), visitor also had less rest",
}
TEAM_ZONES = {
    code: offset
    for offset, codes in (
        (-5, "ATL BAL BUF CAR CIN CLE DET IND JAX MIA NE NYG NYJ PHI PIT TB WAS"),
        (-6, "CHI DAL GB HOU KC MIN NO TEN"),
        (-7, "ARI DEN"),
        (-8, "LA LAR LAC LV SEA SF"),
    )
    for code in codes.split()
}


def integer(raw):
    return int(raw) if raw not in (None, "") else None


def implied_probability(odds):
    return Decimal(-odds) / (100 - odds) if odds < 0 else Decimal(100) / (100 + odds)


def travel_flag(row):
    if row["location"] != "Home":
        return None
    home, away = TEAM_ZONES.get(row["home_team"]), TEAM_ZONES.get(row["away_team"])
    if home is None or away is None or abs(home - away) < 2:
        return None
    home_rest, away_rest = integer(row.get("home_rest")), integer(row.get("away_rest"))
    return {
        "direction": "west" if home < away else "east",
        "zones": abs(home - away),
        "early_et": home == -5 and row["gametime"] == "13:00",
        "home_rest": home_rest,
        "away_rest": away_rest,
        "visitor_short_rest": None if home_rest is None or away_rest is None else away_rest < home_rest,
    }


def settle(odds, margin, underdog):
    ticket = {"odds": odds, "underdog": underdog, "outcome": None, "profit_cents": None}
    if odds in (None, 0) or margin is None:
        return ticket
    if margin > 0:
        profit = STAKE_CENTS * odds // 100 if odds > 0 else int(
            (Decimal(STAKE_CENTS * 100) / -odds).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        )
        return {**ticket, "outcome": "win", "profit_cents": profit}
    if margin < 0:
        return {**ticket, "outcome": "loss", "profit_cents": -STAKE_CENTS}
    return {**ticket, "outcome": "push", "profit_cents": 0}


def enrich(row, game):
    score_margin = (game["home_score"] - game["away_score"]) if game["result"] != "pending" else None
    spread = game["spread_line"]
    cover_margin = game["home_cover_margin"]
    ml_odds = {side: integer(row.get(f"{side}_moneyline")) for side in ("home", "away")}
    bets = {key: {} for key in MARKETS}
    pick = game["predictions"]["size_and_injury"]["pick"]
    pick_side = ("home" if pick == game["home_team"] else "away") if pick else None
    pick_gap = game["predictions"]["size_and_injury"]["grade_gap"]
    own = game.get(f"{pick_side}_chemistry")
    other_side = "away" if pick_side == "home" else "home"
    opp = game.get(f"{other_side}_chemistry")
    chemistry_edge = own is not None and opp is not None and own > opp
    own_young = game.get(f"{pick_side}_young_oline_snap_share")
    opp_young = game.get(f"{other_side}_young_oline_snap_share")
    vet_line_edge = own_young is not None and opp_young is not None and own_young < opp_young
    for side, sign in (("home", 1), ("away", -1)):
        other = "away" if side == "home" else "home"
        price = ml_odds[side]
        ml_dog = (implied_probability(price) < implied_probability(ml_odds[other])
                  if price and ml_odds[other] else None)
        ats_dog = sign * spread < 0 if spread is not None else None
        bets["moneyline"][side] = settle(price, sign * score_margin if score_margin is not None else None, ml_dog)
        bets["ats"][side] = settle(integer(row.get(f"{side}_spread_odds")),
                                   sign * cover_margin if cover_margin is not None else None, ats_dog)
    signals = {}
    for market in MARKETS:
        dog = bool(pick_side and bets[market][pick_side]["underdog"])
        favorite = bool(pick_side and bets[market][other_side]["underdog"])
        great_wall = dog and pick_gap >= GREAT_WALL
        signals[market] = {
            "all": pick_side is not None,
            "great_wall_dog": great_wall,
            "chemistry_dog": dog and chemistry_edge,
            "chemistry": chemistry_edge,
            "trench_bullies_fav": favorite and chemistry_edge,
            "buffalo_stampede": great_wall and chemistry_edge,
            "vet_line_dog": dog and vet_line_edge,
        }
    return {"travel": travel_flag(row), "betting": bets, "signals": signals,
            "pick_side": pick_side, "vet_line_edge": vet_line_edge}


def stats(tickets):
    settled = [t for t in tickets if t["outcome"] is not None]
    record = Counter(t["outcome"] for t in settled)
    wins, losses, pushes = (record[key] for key in ("win", "loss", "push"))
    net = sum(t["profit_cents"] for t in settled)
    staked = len(settled) * STAKE_CENTS
    return {
        "bets": len(settled), "wins": wins, "losses": losses, "pushes": pushes,
        "win_pct": round(100 * wins / (wins + losses), 2) if wins + losses else None,
        "net_cents": net, "staked_cents": staked,
        "roi_pct": round(100 * net / staked, 2) if staked else None,
    }


def season_stats(tickets, seasons):
    tickets = list(tickets)
    by_season = [{"season": year, **stats(t for y, t in tickets if y == year)} for year in seasons]
    return {
        **stats(t for _, t in tickets),
        "profitable_seasons": sum(row["net_cents"] > 0 for row in by_season),
        "by_season": by_season,
    }


def summarize(games, seasons):
    book = {key: {} for key in (*STRATEGIES, "great_wall_no_chemistry")}
    for market in MARKETS:
        cohorts = {key: [] for key in book}
        for game in games:
            pick = game["pick_side"]
            if not pick:
                continue
            signals = game["signals"][market]
            shares_known = all(game.get(f"{side}_young_oline_snap_share") is not None
                               for side in ("home", "away"))
            edge = game["vet_line_edge"] if shares_known else None
            entry = (game["season"], game["betting"][market][pick], edge)
            for key in STRATEGIES:
                if signals[key]:
                    cohorts[key].append(entry)
            if signals["great_wall_dog"] and not signals["buffalo_stampede"]:
                cohorts["great_wall_no_chemistry"].append(entry)
        for key, qualifying in cohorts.items():
            book[key][market] = {
                **season_stats(((year, ticket) for year, ticket, _ in qualifying), seasons),
                "with_vet_line": season_stats(
                    ((year, ticket) for year, ticket, edge in qualifying if edge is True), seasons),
                "without_vet_line": season_stats(
                    ((year, ticket) for year, ticket, edge in qualifying if edge is False), seasons),
            }
    return book


def travel_cohorts(travel):
    if not travel:
        return ()
    if travel["direction"] == "west":
        keys = ["west2plus"]
        if travel["zones"] == 3:
            keys.append("west3")
        if travel["visitor_short_rest"]:
            keys.append("west2plus_short_rest")
        return keys
    if travel["zones"] == 3:
        return ("east3", "east3_early") if travel["early_et"] else ("east3",)
    return ()


def matches_travel_strategy(game, market, key):
    if key == "home":
        return True
    if game["pick_side"] != "home":
        return False
    if key == "line":
        return True
    if key == "line_dog":
        return game["betting"][market]["home"]["underdog"]
    return game["signals"][market][key]


def travel_backtest(games, seasons):
    cohorts = {key: [] for key in TRAVEL_COHORTS}
    for game in games:
        for key in travel_cohorts(game["travel"]):
            cohorts[key].append(game)
    return {
        cohort: {
            key: {
                market: season_stats(((g["season"], g["betting"][market]["home"]) for g in matches
                                      if matches_travel_strategy(g, market, key)), seasons)
                for market in MARKETS
            }
            for key in TRAVEL_STRATEGIES
        }
        for cohort, matches in cohorts.items()
    }
