"""Build upcoming projections from the ESPN scoreboard and the archived lines."""

import json
import math
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock
from time import monotonic
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

if __package__:
    from .bankroll import enrich
    from .fetch_and_backtest import compare, spread_outcome, young_snap_share
else:
    from bankroll import enrich
    from fetch_and_backtest import compare, spread_outcome, young_snap_share


SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
SUMMARY = SCOREBOARD.rsplit("/", 1)[0] + "/summary"
EASTERN = ZoneInfo("America/New_York")
VARIANT = "size_and_injury"
TEAM_ALIASES = {"WSH": "WAS", "LAR": "LA"}


def scoreboard_events(url):
    with urlopen(url, timeout=6) as response:
        events = json.load(response)["events"]
    if not isinstance(events, list):
        raise ValueError("Missing ESPN events")
    return events


def week_key(event):
    return event["season"]["year"], event["season"]["type"], event["week"]["number"]


def next_week_events(events):
    if not events:
        return events
    try:
        current = week_key(events[0])
        if not all(event["status"]["type"]["state"] == "post" and week_key(event) == current
                   for event in events):
            return events
        year, season_type, week = current
        if season_type == 2:
            next_type, next_week = (2, week + 1) if week < 18 else (3, 1)
        elif season_type == 3 and week < 5:
            next_type, next_week = 3, week + 1
        else:
            return events
        query = urlencode({"dates": year, "seasontype": next_type, "week": next_week})
        upcoming = scoreboard_events(f"{SCOREBOARD}?{query}")
        if upcoming and all(week_key(event) == (year, next_type, next_week) for event in upcoming):
            return upcoming
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return events


class Scoreboard:
    def __init__(self):
        self.lock = Lock()
        self.checked = None
        self.events = []
        self.unavailable = False
        self.updated_at = None
        self.quotes = {}

    def read(self, refresh=False):
        with self.lock:
            ttl = 30 if refresh else 300
            if self.checked is None or monotonic() - self.checked >= ttl:
                try:
                    events = scoreboard_events(SCOREBOARD)
                except (OSError, ValueError, KeyError, TypeError):
                    self.events, self.unavailable, self.updated_at = [], True, None
                else:
                    self.events = self.with_closing_quotes(next_week_events(events))
                    self.unavailable = False
                    self.updated_at = datetime.now(timezone.utc).isoformat()
                self.checked = monotonic()
            return self.events, self.unavailable, self.updated_at

    def with_closing_quotes(self, events):
        current = current_week(events)
        self.quotes = {str(event["id"]): self.quotes[str(event["id"])]
                       for _, event, _ in current if str(event["id"]) in self.quotes}
        missing = []
        for _, event, row in current:
            game_id = row["game_id"]
            competition = event["competitions"][0]
            if row["game_status"] == "pre":
                if has_prices(row):
                    self.quotes[game_id] = ("last_pregame", competition["odds"][0])
            elif game_id in self.quotes:
                source, quote = self.quotes[game_id]
                competition["odds"], competition["odds_source"] = [quote], source
            elif has_prices(row):
                self.quotes[game_id] = ("scoreboard", competition["odds"][0])
            else:
                missing.append((game_id, competition))
        if missing:
            with ThreadPoolExecutor(max_workers=6) as pool:
                results = pool.map(closing_quote, (game_id for game_id, _ in missing))
                for (game_id, competition), quote in zip(missing, results):
                    if quote is not None:
                        self.quotes[game_id] = ("espn_closing", quote)
                        competition["odds"], competition["odds_source"] = [quote], "espn_closing"
        return [event for _, event, _ in current]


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


def odds_row(odds):
    home_line = odds.get("pointSpread", {}).get("home", {}).get("close", {}).get("line")
    spread = 0 if home_line in ("PK", "PICK") else number(home_line)
    prices = {"spread_line": -spread if spread is not None else None}
    for side in ("home", "away"):
        prices[f"{side}_moneyline"] = market_price(odds, "moneyline", side)
        prices[f"{side}_spread_odds"] = market_price(odds, "pointSpread", side)
    return prices


def has_prices(row):
    return bool((row["home_moneyline"] and row["away_moneyline"]) or
                (row["spread_line"] is not None and (row["home_spread_odds"] or row["away_spread_odds"])))


def closing_quote(game_id):
    try:
        with urlopen(SUMMARY + "?" + urlencode({"event": game_id}), timeout=6) as response:
            quotes = json.load(response).get("pickcenter") or []
        for quote in quotes:
            if has_prices(odds_row(quote)):
                return quote
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def schedule_event(event):
    season = event["season"]
    if season["type"] not in (2, 3):
        return None
    competition = event["competitions"][0]
    status = event["status"]["type"]
    if status["state"] not in ("pre", "in", "post"):
        return None
    start = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
    if start.tzinfo is None:
        return None
    local = start.astimezone(EASTERN)
    teams = {}
    for competitor in competition["competitors"]:
        team = competitor["team"]["abbreviation"]
        teams[competitor["homeAway"] + "_team"] = TEAM_ALIASES.get(team, team)
    if set(teams) != {"home_team", "away_team"}:
        return None
    odds = (competition.get("odds") or [{}])[0]
    prices = odds_row(odds)
    row = {
        **teams, "location": "Home" if competition.get("neutralSite") is False else "Neutral",
        "gametime": local.strftime("%H:%M"),
        "game_id": str(event["id"]), "gameday": local.date().isoformat(),
        "season": season["year"], "week": event["week"]["number"],
        "game_type": "REG" if season["type"] == 2 else "POST",
        "game_status": status["state"],
        "status_detail": status.get("shortDetail"),
        "odds_source": competition.get("odds_source", "scoreboard") if has_prices(prices) else None,
        **prices,
    }
    return start, row


def current_week(events):
    parsed = []
    for event in events:
        try:
            entry = schedule_event(event)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            continue
        if entry:
            start, row = entry
            parsed.append((start, event, row))
    parsed.sort(key=lambda entry: entry[0])
    if not parsed:
        return []
    first = next((row for _, _, row in parsed if row["game_status"] != "post"), parsed[-1][2])
    key = ("season", "week", "game_type")
    return [(start, event, row) for start, event, row in parsed if all(row[k] == first[k] for k in key)]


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
    game = {key: row[key] for key in ("home_team", "away_team", "game_id", "gameday", "season", "week", "game_type",
                                      "game_status", "status_detail", "odds_source")}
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
    current = current_week(events)
    if current:
        _, _, first = current[0]
        if any(has_prices(row) or row["game_status"] != "pre" for _, _, row in current):
            snapshots = {}
            games = []
            for start, _, row in current:
                cutoff = min(start, now)
                if cutoff not in snapshots:
                    snapshots[cutoff] = team_snapshots(seasons, cutoff)
                games.append(project(row, start, *snapshots[cutoff]))
            return {"mode": "live", "season": first["season"], "week": first["week"],
                    "updated_at": updated_at, "games": games}
    for season in reversed(seasons):
        for week in reversed(season["weeks"]):
            if any(game["result"] != "pending" for game in week["games"]):
                return {"mode": "preview", "reason": "espn_unavailable" if unavailable else "no_live_odds",
                        "season": season["season"], "week": week["week"]}
    return {"mode": "preview", "reason": "no_archive", "season": None, "week": None}
