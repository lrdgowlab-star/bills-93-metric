import gzip
import json
import subprocess
import threading
import unittest
from datetime import datetime, timezone
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock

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
        from io import BytesIO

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
