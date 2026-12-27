# The '93 Bills Metric

Dallas first beat Buffalo in a Super Bowl on **January 31, 1993**, winning Super Bowl XXVII 52–17. Their rematch on January 30, 1994 ended 30–13 ([ESPN's Super Bowl results](https://www.espn.com/nfl/superbowl/history/winners)). The Great Wall Grade tests a narrow hypothesis inspired by those games: does the bigger projected offensive line pick the winner more often?

## Run the backtest

Python 3.10+ with system time-zone data; no third-party packages.

```sh
python3 backend/fetch_and_backtest.py
python3 -m backend.analyze_travel_bets
python3 -m unittest discover -s backend -v
```

The first run fetches [nflverse releases](https://github.com/nflverse/nflverse-data/releases) for schedules, weekly rosters, snap counts and injuries, caches CSVs under `data/`, and writes `data/backtest_results.json`. With a full cache the script runs offline. Use `--seasons 2025` to select seasons, and `--refresh` to refresh source files as new weekly data become available. Future schedule rows have predictions only when prior rotation and roster inputs exist; they never enter win-rate totals. For an in-progress season, confirm report freshness before using a projection.

## Browse the dashboard

Run `python3 backend/server.py` and open [localhost:8000](http://localhost:8000/) or the forwarded port in a phone browser. The dashboard has no external frontend dependencies. **Refresh** redownloads source files and rebuilds the bundle; the previous bundle stays available while it runs.

On Android, open the hosted HTTPS URL in Chrome, open the three-dot menu, and choose **Add to Home screen** (or **Install app**, if Chrome offers it). The shortcut uses the horned buffalo icon. The dashboard needs a network connection; there is no offline mode.

```sh
curl --compressed http://localhost:8000/api/data
curl http://localhost:8000/api/upcoming
curl -X POST -H 'Content-Type: application/json' -d '{}' http://localhost:8000/api/refresh
```

The preview server is unauthenticated and intended for local or trusted access. The dashboard covers injury-adjusted O-Line picks, chemistry, and archived moneyline and ATS results. Legacy defensive-line and combined grades remain in the bundle but are not shown on the dashboard.

**This Week** uses upcoming regular-season or playoff games and prices from ESPN's public scoreboard. It compares the latest available pregame projection for each team in the local bundle, which can be from a prior season; it does not fetch live injury reports or lineups. Only markets with an available price and a matching size/underdog or chemistry rule are flagged. Travel alone does not qualify a pick. **Refresh Live Slate** rechecks ESPN (rate-limited to once per 30 seconds); when the live slate is unavailable or has no prices, the tab previews archived weeks. **Strategies** ranks all four rules across both markets by total net profit or win rate.

## What goes into a grade

- Two tackle and two guard slots; generic offensive linemen can cover unmet slots. Listed centers are reported in a separate `centers` group and don't influence picks. Listed positions cannot distinguish all in-game position switches.
- The forecast uses the latest roster from a **previous** team game and offensive participation over up to four earlier team games, with missing player appearances counting as zero. This avoids same-week active/inactive roster or snap leakage, but can miss recent signings, promotions and reserve moves. Week 1 is abstained, with no previous same-season lookback.
- Players are weighted by projected participation; same-position healthy options fill vacancies first, with prior rotation usage as the ranking. Out = 0%, Doubtful = 25%, Questionable = 75%. Status not listed is modeled as full availability, **not** proof a player was healthy. If no replacements are available, projected slot coverage can be below target.
- Chemistry measures overlap between adjacent top-four non-center snap groups in the team's three previous games (0–8, shown as a percentage). If any of the three groups is missing, chemistry is unavailable. These positions cannot verify who was playing next to whom.
- The grade equally weights height and weight, scaling 72–80 inches and 280–360 lb to 0–100 and clipping each component. These fixed bounds, injury weights and grade-gap tiers (0–<2, 2–<5, 5+ points) are heuristic, not trained on wins. A heavier backup may raise the grade; the metric measures projected size, not blocking quality or the cost of losing a particular starter.
- Defensive tackles, ends, nose tackles and generic defensive linemen (DT, DE, NT, DL) are pooled over three projected slots. The D-Line model uses previous **defensive** snap shares and the same injury rules, with a 240–360 lb scale. Trenches is the equal-weight average of O-Line and D-Line grades; both grades are required. The difference between two Trenches grades is half the net OL-vs-DL edge, with the same direction.

## How to read the results

Higher grade picks the winner. Grade ties abstain; tied NFL games and future games do not count toward accuracy. The bundled Wilson intervals are nominal binomial intervals, not adjusted for repeated teams or selecting gap tiers. The home-team baseline uses the same picked games except neutral sites. Matchups are from the regular season and playoffs; team rankings average scored regular-season weeks only.

In ATS mode the pick is unchanged; only the result being scored changes. [nflverse](https://nflreadr.nflverse.com/articles/dictionary_schedules.html) encodes a positive spread as a favored home team, so the home team's cover margin is its final scoring margin minus `spread_line`. A zero cover margin is a push. A tied NFL score can still have an ATS winner. For bankroll results, each ticket stakes $100 at the archived price for that side, with no price fallback; pushes return the stake and are excluded from win rate. ROI divides net profit by all settled stakes, including pushes. Comparing the two moneyline prices identifies a moneyline underdog; the spread identifies an ATS underdog. The archive does not establish when the prices or spreads were available.

The travel backtest excludes neutral sites and compares the visiting and host teams' home time zones. Each travel row bets the host; the O-Line filters also require the O-Line pick to be the host. The early East Coast subset uses the listed 13:00 ET kickoff, and the shorter-rest subset uses schedule rest days, not flight or sleep data. Cohorts overlap. These historical comparisons do not establish a travel effect or a profitable forward rule.

`summary.all_games` evaluates each variant with its own picks. `paired_games` uses only matchups picked by both variants. `timestamped_paired_games` restricts that further to games with reports for both teams timestamped before kickoff. Only rows with a report timestamp before kickoff are used when timestamps are provided; the data are archived snapshots and discarded late rows cannot be reconstructed. The **2025** source lacks timestamps, so its adjusted results use the weekly designations as published in the archive, not independently verified pre-kickoff snapshots. Some team-weeks have no usable reports (including late playoff rounds in the **2023** source); those receive no adjustments and are labeled `missing`. The pure-size model does not rely on injury data.

The JSON contains model metadata, overall and per-season summaries, regular-season rankings, and `seasons[].weeks[].games[]` with outcomes, picks, spreads, home/away grades and each line's player breakdown. `projected_snap_share` is a share of all projected line slots and sums to one within a nonempty projection, whereas `prior_offense_snap_share` and `prior_defense_snap_share` are a player's share of the team's plays on the corresponding side of the ball. Neither is a calibrated win probability.
