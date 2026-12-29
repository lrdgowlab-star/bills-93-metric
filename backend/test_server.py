import gzip
import json
import subprocess
import threading
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock
from urllib.parse import parse_qs, urlsplit

from backend import server


class APITests(unittest.TestCase):
    def setUp(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.DashboardHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.client = HTTPConnection("127.0.0.1", httpd.server_port, timeout=5)
        self.addCleanup(self.client.close)
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bundle = Path(folder.name) / "backtest_results.json"
        for mock in (patch.object(server, "BUNDLE", self.bundle),
                     patch.object(server.DashboardHandler, "log_message")):
            mock.start()
            self.addCleanup(mock.stop)

    def request(self, method, path, **headers):
        self.client.request(method, path, headers=headers)
        response = self.client.getresponse()
        return response.status, response.headers, response.read()

    def test_static_and_data(self):
        self.bundle.write_text('{"seasons":[]}', encoding="utf-8")
        status, headers, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "text/html")
        self.assertIn(b"Bills Metric", body)
        status, headers, body = self.request("GET", "/api/data", **{"Accept-Encoding": "gzip"})
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Encoding"], "gzip")
        self.assertEqual(json.loads(gzip.decompress(body)), {"seasons": []})
        status, headers, body = self.request("GET", "/api/data", **{"Accept-Encoding": "gzip;q=bad"})
        self.assertIsNone(headers.get("Content-Encoding"))
        self.assertEqual(json.loads(body), {"seasons": []})
        self.assertEqual(self.request("GET", "/data/games.csv")[0], 404)

    def test_missing_bundle(self):
        status, _, body = self.request("GET", "/api/data")
        self.assertEqual(status, 503)
        self.assertIn("No backtest bundle", json.loads(body)["error"])

    def test_home_screen_assets(self):
        status, _, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b'<link rel="manifest" href="./manifest.webmanifest" crossorigin="use-credentials">', page)
        self.assertIn(b'<link rel="apple-touch-icon" href="./icon-192.png">', page)
        status, headers, body = self.request("GET", "/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "application/manifest+json")
        manifest = json.loads(body)
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["start_url"], "./")
        self.assertEqual(manifest["scope"], "./")
        self.assertEqual([icon["sizes"] for icon in manifest["icons"]], ["192x192", "512x512"])
        for icon in manifest["icons"]:
            with self.subTest(icon=icon["src"]):
                self.assertTrue(icon["src"].startswith("./"))
                status, headers, image = self.request("GET", icon["src"][1:])
                self.assertEqual(status, 200)
                self.assertEqual(headers.get_content_type(), "image/png")
                self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
                dimensions = [int.from_bytes(image[i:i + 4], "big") for i in (16, 20)]
                self.assertEqual(dimensions, [int(size) for size in icon["sizes"].split("x")])

    def test_upcoming_preview_and_missing_bundle(self):
        self.assertEqual(self.request("GET", "/api/upcoming")[0], 503)
        self.bundle.write_text(json.dumps({"seasons": [
            {"season": 2025, "weeks": [{"week": 18, "games": [{"result": "final"}]}]},
        ]}), encoding="utf-8")
        with patch.object(server.SCOREBOARD, "read", return_value=([], True, None)) as scoreboard:
            status, _, body = self.request("GET", "/api/upcoming?refresh=1")
        scoreboard.assert_called_once_with(refresh=True)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {
            "mode": "preview", "reason": "espn_unavailable", "season": 2025, "week": 18,
        })

    def test_upcoming_live_uses_espn_prices_and_latest_line(self):
        game = {"result": "final", "kickoff": "2098-12-26T18:00:00+00:00", "season": 2098,
                "home_team": "LA", "away_team": "BUF", "home_chemistry": 8, "away_chemistry": 4,
                "home_young_oline_snaps": (18, 200), "away_young_oline_snaps": (42, 200),
                "home_line": {"size_and_injury": {"grade": 70}},
                "away_line": {"size_and_injury": {"grade": 55}}}
        self.bundle.write_text(json.dumps({"seasons": [
            {"season": 2098, "weeks": [{"week": 18, "games": [game]}]},
        ]}), encoding="utf-8")
        upcoming = {"id": "1", "date": "2099-01-04T18:00:00Z", "season": {"year": 2098, "type": 2},
                    "week": {"number": 19}, "status": {"type": {"state": "pre"}},
                    "competitions": [{"neutralSite": False, "competitors": [
                        {"homeAway": "home", "team": {"abbreviation": "LAR"}},
                        {"homeAway": "away", "team": {"abbreviation": "BUF"}},
                    ], "odds": [{
                        "moneyline": {"home": {"close": {"odds": "+150"}}, "away": {"close": {"odds": "-170"}}},
                        "pointSpread": {"home": {"close": {"line": "+3.5", "odds": "-110"}},
                                        "away": {"close": {"line": "-3.5", "odds": "-110"}}},
                    }]}]}
        now = datetime(2098, 12, 30, tzinfo=timezone.utc)
        clock = Mock(wraps=datetime)
        clock.now.return_value = now
        with patch.object(server.upcoming, "datetime", clock), patch.object(
            server.SCOREBOARD, "read", return_value=([upcoming], False, now.isoformat()),
        ):
            status, _, body = self.request("GET", "/api/upcoming")
            upcoming["competitions"][0]["odds"][0]["moneyline"]["home"]["close"]["odds"] = "-180"
            _, _, favorite_body = self.request("GET", "/api/upcoming")
            upcoming["competitions"][0]["odds"] = []
            _, _, preview = self.request("GET", "/api/upcoming")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual((data["mode"], data["week"]), ("live", 19))
        projected = data["games"][0]
        self.assertEqual((projected["home_team"], projected["home_chemistry"], projected["spread_line"]), ("LA", 8, -3.5))
        self.assertEqual(projected["travel"]["zones"], 3)
        self.assertTrue(projected["signals"]["ats"]["great_wall_dog"])
        self.assertTrue(projected["signals"]["moneyline"]["chemistry_dog"])
        self.assertTrue(projected["signals"]["moneyline"]["buffalo_stampede"])
        self.assertTrue(projected["signals"]["ats"]["buffalo_stampede"])
        self.assertTrue(projected["vet_line_edge"])
        self.assertEqual(projected["home_young_oline_snap_share"], 0.09)
        self.assertTrue(projected["signals"]["ats"]["vet_line_dog"])
        favorite = json.loads(favorite_body)["games"][0]
        self.assertTrue(favorite["signals"]["moneyline"]["trench_bullies_fav"])
        self.assertFalse(favorite["signals"]["ats"]["trench_bullies_fav"])
        self.assertIsNone(projected["betting"]["moneyline"]["home"]["outcome"])
        self.assertEqual(json.loads(preview)["reason"], "no_live_odds")

    def test_scoreboard_cache_and_refresh(self):
        cache = server.upcoming.Scoreboard()
        with patch.object(server.upcoming, "monotonic", return_value=100) as timer, patch.object(
            server.upcoming, "urlopen", side_effect=[BytesIO(b'{"events":[]}'), OSError("offline")],
        ) as fetch:
            self.assertFalse(cache.read()[1])
            self.assertFalse(cache.read(refresh=True)[1])
            self.assertEqual(fetch.call_count, 1)
            timer.return_value = 131
            self.assertTrue(cache.read(refresh=True)[1])
            self.assertTrue(cache.read()[1])
            self.assertEqual(fetch.call_count, 2)

    def test_scoreboard_rollover(self):
        def event(state, season_type, week):
            return {"season": {"year": 2026, "type": season_type}, "week": {"number": week},
                    "status": {"type": {"state": state}}}

        def response(events):
            return BytesIO(json.dumps({"events": events}).encode())

        for current, target in [((2, 16), (2, 17)), ((2, 18), (3, 1)), ((3, 1), (3, 2))]:
            with self.subTest(current=current):
                games = [event("post", *current)]
                next_games = [event("pre", *target)]
                scoreboard = server.upcoming.Scoreboard()
                with patch.object(server.upcoming, "urlopen",
                                  side_effect=[response(games), response(next_games)]) as fetch, patch.object(
                    scoreboard, "with_closing_quotes", side_effect=lambda events: events
                ):
                    self.assertEqual(scoreboard.read()[0], next_games)
                self.assertEqual(fetch.call_args_list[0].args[0], server.upcoming.SCOREBOARD)
                self.assertEqual(parse_qs(urlsplit(fetch.call_args_list[1].args[0]).query),
                                 {"dates": ["2026"], "seasontype": [str(target[0])], "week": [str(target[1])]})

        finished = event("post", 2, 16)
        for games in [[], [finished, event("pre", 2, 16)], [finished, event("in", 2, 16)], [event("post", 3, 5)]]:
            with self.subTest(games=games), patch.object(server.upcoming, "urlopen") as fetch:
                self.assertEqual(server.upcoming.next_week_events(games), games)
                fetch.assert_not_called()

        for failure in [response([]), response([finished]), OSError("Unavailable")]:
            with self.subTest(failure=failure), patch.object(server.upcoming, "urlopen", side_effect=[failure]):
                self.assertEqual(server.upcoming.next_week_events([finished]), [finished])

    def test_upcoming_keeps_pregame_picks_and_recovers_missing_closing_odds(self):
        quote = {
            "moneyline": {"home": {"close": {"odds": "+150"}}, "away": {"close": {"odds": "-170"}}},
            "pointSpread": {"home": {"close": {"line": "+3.5", "odds": "-110"}},
                            "away": {"close": {"line": "-3.5", "odds": "-110"}}},
        }
        def event(game_id, state, detail, date, odds=None):
            return {"id": game_id, "date": date, "season": {"year": 2098, "type": 2},
                    "week": {"number": 16}, "status": {"type": {"state": state, "shortDetail": detail}},
                    "competitions": [{"neutralSite": False, "competitors": [
                        {"homeAway": "home", "team": {"abbreviation": "LAR"}},
                        {"homeAway": "away", "team": {"abbreviation": "BUF"}},
                    ], "odds": odds or []}]}

        historical = {"result": "final", "kickoff": "2098-12-20T18:00:00+00:00", "season": 2098,
                      "home_team": "LA", "away_team": "BUF", "home_chemistry": 8, "away_chemistry": 4,
                      "home_young_oline_snaps": [18, 200], "away_young_oline_snaps": [42, 200],
                      "home_line": {"size_and_injury": {"grade": 70}},
                      "away_line": {"size_and_injury": {"grade": 55}}}
        bundle = {"seasons": [{"season": 2098, "weeks": [{"week": 15, "games": [historical]}]}]}
        self.bundle.write_text(json.dumps(bundle), encoding="utf-8")
        first_start, later_start = "2098-12-27T18:00:00Z", "2098-12-27T21:00:00Z"
        events = [event("1", "pre", "Scheduled", first_start, [quote])]
        closing = deepcopy(quote)
        closing["moneyline"]["home"]["close"]["odds"] = "+140"
        def feed(url, **kwargs):
            if url == server.upcoming.SCOREBOARD:
                return BytesIO(json.dumps({"events": events}).encode())
            if url == server.upcoming.SCOREBOARD + "?dates=2098&seasontype=2&week=17":
                return BytesIO(b'{"events":[]}')
            if url.endswith("event=2"):
                return BytesIO(json.dumps({"pickcenter": [closing]}).encode())
            if url.endswith("event=3"):
                raise OSError("Missing summary")
            raise AssertionError(url)

        scoreboard = server.upcoming.Scoreboard()
        clock = Mock(wraps=datetime)
        clock.now.return_value = datetime(2098, 12, 27, 17, tzinfo=timezone.utc)
        with patch.object(server, "SCOREBOARD", scoreboard), patch.object(
            server.upcoming, "datetime", clock
        ), patch.object(server.upcoming, "urlopen", side_effect=feed) as fetch, patch.object(
            server.upcoming, "monotonic", return_value=100
        ) as timer:
            _, _, body = self.request("GET", "/api/upcoming")
            original = json.loads(body)["games"][0]
            self.assertEqual(original["game_status"], "pre")
            self.assertEqual(original["odds_source"], "scoreboard")
            clock.now.return_value = datetime(2098, 12, 27, 20, tzinfo=timezone.utc)
            after_kickoff = deepcopy(historical)
            after_kickoff["kickoff"] = datetime.fromisoformat(first_start.replace("Z", "+00:00")).isoformat()
            after_kickoff["home_line"]["size_and_injury"]["grade"] = 30
            bundle["seasons"][0]["weeks"].append({"week": 16, "games": [after_kickoff]})
            self.bundle.write_text(json.dumps(bundle), encoding="utf-8")
            events[:] = [event("1", "in", "Q3 4:12", first_start),
                         event("2", "post", "Final", first_start),
                         event("3", "post", "Final", first_start),
                         event("4", "pre", "Scheduled", later_start, [quote])]
            timer.return_value = 131
            status, _, body = self.request("GET", "/api/upcoming?refresh=1")
            games = json.loads(body)["games"]
            self.assertEqual(status, 200)
            self.assertEqual([g["game_status"] for g in games], ["in", "post", "post", "pre"])
            self.assertEqual([g["status_detail"] for g in games], ["Q3 4:12", "Final", "Final", "Scheduled"])
            self.assertEqual([g["odds_source"] for g in games], ["last_pregame", "espn_closing", None, "scoreboard"])
            for field in ("betting", "signals", "predictions"):
                self.assertEqual(games[0][field], original[field])
            self.assertEqual(games[1]["betting"]["moneyline"]["home"]["odds"], 140)
            self.assertIsNone(games[2]["betting"]["moneyline"]["home"]["odds"])
            self.assertEqual(fetch.call_count, 4)
            events[:] = [event("1", "post", "Final", first_start)]
            timer.return_value = 162
            _, _, body = self.request("GET", "/api/upcoming?refresh=1")
            final = json.loads(body)
            self.assertEqual(final["mode"], "live")
            self.assertEqual(final["games"][0]["game_status"], "post")
            self.assertEqual(final["games"][0]["betting"], original["betting"])

    @patch.object(server.subprocess, "run")
    def test_refresh_success_and_content_type(self, run):
        self.assertEqual(self.request("POST", "/api/refresh")[0], 415)
        content_type = {"Content-Type": "application/json"}
        self.assertEqual(self.request("POST", "/api/refresh", **content_type, **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        status, _, body = self.request("POST", "/api/refresh", **content_type)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "refreshed")
        run.assert_called_once()
        self.assertIn("--refresh", run.call_args.args[0])

    @patch.object(server.subprocess, "run", side_effect=subprocess.TimeoutExpired("backtest", 180))
    def test_refresh_failure_and_busy(self, run):
        content_type = {"Content-Type": "application/json"}
        with server.REFRESH_LOCK:
            self.assertEqual(self.request("POST", "/api/refresh", **content_type)[0], 409)
        self.assertEqual(self.request("POST", "/api/refresh", **content_type)[0], 500)
        run.assert_called_once()
        self.assertFalse(server.REFRESH_LOCK.locked())
