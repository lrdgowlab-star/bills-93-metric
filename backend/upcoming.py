"""Build upcoming projections from the ESPN scoreboard and the archived lines."""

import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from threading import Lock
from time import monotonic
from urllib.request import urlopen
from zoneinfo import ZoneInfo

if __package__:
    from .bankroll import enrich
    from .fetch_and_backtest import compare, spread_outcome, young_snap_share
else:
    from bankroll import enrich
    from fetch_and_backtest import compare, spread_outcome, young_snap_share


SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
EASTERN = ZoneInfo("America/New_York")
VARIANT = "size_and_injury"
TEAM_ALIASES = {"WSH": "WAS", "LAR": "LA"}


class Scoreboard:
    def __init__(self):
        self.lock = Lock()
        self.checked = None
        self.events = []
        self.unavailable = False
        self.updated_at = None

    def read(self, refresh=False):
        with self.lock:
            ttl = 30 if refresh else 300
            if self.checked is None or monotonic() - self.checked >= ttl:
                try:
                    with urlopen(SCOREBOARD, timeout=6) as response:
                        events = json.load(response)["events"]
                    if not isinstance(events, list):
                        raise ValueError("Missing ESPN events")
                except (OSError, ValueError, KeyError, TypeError):
                    self.events, self.unavailable, self.updated_at = [], True, None
                else:
                    self.events, self.unavailable = events, False
                    self.updated_at = datetime.now(timezone.utc).isoformat()
                self.checked = monotonic()
            return self.events, self.unavailable, self.updated_at


def number(value):
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def market_price(odds, market, side):
    quote = odds.get(market, {}).get(side, {}).get("close", {})
    text = quote.get("odds")
    price = 100.0 if text in ("EVEN", "EV") else number(text)
    if price is not None and price.is_integer() and abs(price) >= 100:
        return int(price)
    return None


def schedule_event(event, now):
    season = event["season"]
    if season["type"] not in (2, 3):
        return None
    competition = event["competitions"][0]
    if event["status"]["type"]["state"] != "pre":
        return None
    start = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
    if start <= now:
        return None
    local = start.astimezone(EASTERN)
    teams = {}
    for competitor in competition["competitors"]:
        team = competitor["team"]["abbreviation"]
        teams[competitor["homeAway"] + "_team"] = TEAM_ALIASES.get(team, team)
    if set(teams) != {"home_team", "away_team"}:
        return None
    odds = (competition.get("odds") or [{}])[0]
    home_line = odds.get("pointSpread", {}).get("home", {}).get("close", {}).get("line")
    spread = 0 if home_line in ("PK", "PICK") else number(home_line)
    row = {
        **teams, "location": "Home" if competition.get("neutralSite") is False else "Neutral",
        "gametime": local.strftime("%H:%M"),
        "game_id": str(event["id"]), "gameday": local.date().isoformat(),
        "season": season["year"], "week": event["week"]["number"],
        "game_type": "REG" if season["type"] == 2 else "POST",
        "spread_line": -spread if spread is not None else None,
    }
    for side in ("home", "away"):
        row[f"{side}_moneyline"] = market_price(odds, "moneyline", side)
        row[f"{side}_spread_odds"] = market_price(odds, "pointSpread", side)
    return start, row


def team_snapshots(seasons, before):
    latest = {}
    snap_history = defaultdict(list)
    for season in seasons:
        for week in season["weeks"]:
            for game in week["games"]:
                if game["result"] == "pending" or not game.get("kickoff"):
                    continue
                stamp = datetime.fromisoformat(game["kickoff"])
                if stamp >= before:
                    continue
                for side in ("home", "away"):
                    team = game[f"{side}_team"]
                    snap_history[team].append((stamp, game["season"], game.get(f"{side}_young_oline_snaps")))
                    line = game[f"{side}_line"]
                    if line and line[VARIANT] and (team not in latest or stamp > latest[team][0]):
                        latest[team] = stamp, game["season"], line, game[f"{side}_chemistry"]
    young_shares = {}
    for team, history in snap_history.items():
        year = max(row[1] for row in history)
        counts = [row[2] for row in sorted(history, key=lambda row: row[0]) if row[1] == year]
        young_shares[team] = young_snap_share(counts)
    return latest, young_shares


def project(row, start, snapshots, young_shares):
    game = {key: row[key] for key in ("home_team", "away_team", "game_id", "gameday", "season", "week", "game_type")}
    game.update(result="pending", kickoff=start.isoformat())
    for side in ("home", "away"):
        _, year, line, chemistry = snapshots.get(row[f"{side}_team"], (None, None, None, None))
        game[f"{side}_line"] = {VARIANT: {"grade": line[VARIANT]["grade"]}} if line else None
        game[f"{side}_chemistry"] = chemistry
        game[f"{side}_grade_season"] = year
        game[f"{side}_young_oline_snap_share"] = young_shares.get(row[f"{side}_team"])
    home, away = row["home_team"], row["away_team"]
    game["predictions"] = {VARIANT: compare(
        {"team": home, **game["home_line"]} if game["home_line"] else None,
        {"team": away, **game["away_line"]} if game["away_line"] else None, VARIANT)}
    game.update(spread_outcome(row["spread_line"], home, away, None, None))
    game.update(enrich(row, game))
    return game


def slate(bundle, events, unavailable, updated_at, now=None):
    now = now or datetime.now(timezone.utc)
    seasons = bundle["seasons"]
    parsed = []
    for event in events:
        try:
            entry = schedule_event(event, now)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            continue
        if entry:
            parsed.append(entry)
    parsed.sort(key=lambda entry: entry[0])
    if parsed:
        _, first = parsed[0]
        key = ("season", "week", "game_type")
        current = [(start, row) for start, row in parsed if all(row[k] == first[k] for k in key)]
        if any((row["home_moneyline"] and row["away_moneyline"]) or
               (row["spread_line"] is not None and (row["home_spread_odds"] or row["away_spread_odds"]))
               for _, row in current):
            snapshots, young_shares = team_snapshots(seasons, now)
            return {"mode": "live", "season": first["season"], "week": first["week"],
                    "updated_at": updated_at,
                    "games": [project(row, start, snapshots, young_shares) for start, row in current]}
    for season in reversed(seasons):
        for week in reversed(season["weeks"]):
            if any(game["result"] != "pending" for game in week["games"]):
                return {"mode": "preview", "reason": "espn_unavailable" if unavailable else "no_live_odds",
                        "season": season["season"], "week": week["week"]}
    return {"mode": "preview", "reason": "no_archive", "season": None, "week": None}
