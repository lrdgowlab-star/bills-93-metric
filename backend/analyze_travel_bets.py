"""Print the cached travel backtest: python3 -m backend.analyze_travel_bets."""

import json

from backend.bankroll import TRAVEL_COHORTS
from backend.fetch_and_backtest import DATA


def main():
    bundle = json.loads((DATA / "backtest_results.json").read_text(encoding="utf-8"))
    print("Traveler's opponent (home team) at archived side-specific prices, $100 per bet")
    print("Seasons: " + ", ".join(str(s["season"]) for s in bundle["seasons"]))
    print("Home bets do not require an O-Line pick; every other row requires an O-Line pick of the home team.")
    print("A dash denotes no decided bets. Net and ROI include refunded push stakes in turnover.")
    for key, name in TRAVEL_COHORTS.items():
        print(f"\n{name}")
        print("Filter | Market | Bets | W–L–P | Win % | Net | ROI | Profitable seasons")
        for strategy, markets in bundle["travel_backtest"][key].items():
            for market, stats in markets.items():
                win = "—" if stats["win_pct"] is None else f'{stats["win_pct"]:.2f}%'
                roi = "—" if stats["roi_pct"] is None else f'{stats["roi_pct"]:+.2f}%'
                net = stats["net_cents"] / 100
                sign = "-" if net < 0 else "+"
                print(f'{strategy} | {market} | {stats["bets"]} | '
                      f'{stats["wins"]}–{stats["losses"]}–{stats["pushes"]} | {win} | '
                      f'{sign}${abs(net):,.2f} | {roi} | '
                      f'{stats["profitable_seasons"]}/{len(stats["by_season"])}')


if __name__ == "__main__":
    main()
