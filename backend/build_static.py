"""Build the GitHub Pages site from the backtest and current ESPN scoreboard."""

import json
from pathlib import Path
from shutil import copy2, copytree

if __package__:
    from . import upcoming
else:
    import upcoming


ROOT = Path(__file__).resolve().parents[1]


def build_static(output=ROOT / "_site", bundle_path=ROOT / "data" / "backtest_results.json"):
    bundle = json.loads(bundle_path.read_bytes())
    snapshot = upcoming.slate(bundle, *upcoming.Scoreboard().read())
    copytree(ROOT / "frontend", output, dirs_exist_ok=True)
    data = output / "data"
    data.mkdir(exist_ok=True)
    copy2(bundle_path, data / "backtest_results.json")
    (data / "upcoming.json").write_text(json.dumps(snapshot, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build_static()
    print(f"Wrote {ROOT / '_site'}")
