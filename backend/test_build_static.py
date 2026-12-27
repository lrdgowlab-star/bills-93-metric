import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import build_static


class StaticBuildTests(unittest.TestCase):
    def test_copies_frontend_and_serializes_preview_when_scoreboard_is_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = root / "backtest.json"
            bundle.write_text(json.dumps({"seasons": [
                {"season": 2025, "weeks": [{"week": 18, "games": [{"result": "final"}]}]},
            ]}), encoding="utf-8")
            output = root / "_site"
            with patch.object(build_static.upcoming.Scoreboard, "read", return_value=([], True, None)):
                build_static.build_static(output, bundle)
            self.assertTrue((output / "index.html").is_file())
            self.assertTrue((output / "manifest.webmanifest").is_file())
            self.assertEqual((output / "data/backtest_results.json").read_bytes(), bundle.read_bytes())
            self.assertEqual(json.loads((output / "data/upcoming.json").read_bytes()), {
                "mode": "preview", "reason": "espn_unavailable", "season": 2025, "week": 18,
            })

    def test_missing_bundle_does_not_generate_site(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "_site"
            with self.assertRaises(FileNotFoundError):
                build_static.build_static(output, root / "missing.json")
            self.assertFalse(output.exists())
