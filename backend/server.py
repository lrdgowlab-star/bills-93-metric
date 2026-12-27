"""Serve the Bills Metric dashboard and refresh the local backtest bundle."""

import gzip
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

if __package__:
    from . import upcoming
else:
    import upcoming


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
BUNDLE = ROOT / "data" / "backtest_results.json"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
REFRESH_LOCK = Lock()
SCOREBOARD = upcoming.Scoreboard()


class DashboardHandler(BaseHTTPRequestHandler):
    def respond(self, status, payload, content_type, compressible=False):
        encoding = None
        if compressible:
            for option in self.headers.get("Accept-Encoding", "").lower().split(","):
                name, _, quality = option.partition(";")
                if name.strip() != "gzip":
                    continue
                try:
                    accepted = not quality or 0 < float(quality.split("=")[-1]) <= 1
                except ValueError:
                    accepted = False
                if accepted:
                    payload = gzip.compress(payload, compresslevel=3, mtime=0)
                    encoding = "gzip"
                    break
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if compressible:
            self.send_header("Vary", "Accept-Encoding")
        if encoding:
            self.send_header("Content-Encoding", encoding)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def respond_json(self, status, data):
        self.respond(status, json.dumps(data).encode(), "application/json")

    def do_GET(self):
        path = self.path.partition("?")[0]
        if path == "/api/upcoming":
            try:
                bundle = json.loads(BUNDLE.read_bytes())
                if not isinstance(bundle.get("seasons"), list):
                    raise ValueError("Missing seasons")
            except (OSError, ValueError, AttributeError):
                self.respond_json(503, {"error": "No backtest bundle yet. Refresh the data to build it."})
                return
            events, unavailable, updated_at = SCOREBOARD.read(refresh=self.path.partition("?")[2] == "refresh=1")
            self.respond_json(200, upcoming.slate(bundle, events, unavailable, updated_at))
        elif path == "/api/data":
            try:
                data = BUNDLE.read_bytes()
            except FileNotFoundError:
                self.respond_json(503, {"error": "No backtest bundle yet. Refresh the data to build it."})
            else:
                self.respond(200, data, "application/json", compressible=True)
        elif path in STATIC:
            name, content_type = STATIC[path]
            try:
                data = (FRONTEND / name).read_bytes()
            except FileNotFoundError:
                self.send_error(404)
            else:
                self.respond(200, data, content_type)
        else:
            self.send_error(404)

    do_HEAD = do_GET

    def do_POST(self):
        if self.path.partition("?")[0] != "/api/refresh":
            self.send_error(404)
            return
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.respond_json(403, {"error": "Refresh must be requested from this app."})
            return
        if self.headers.get_content_type() != "application/json":
            self.respond_json(415, {"error": "Use Content-Type: application/json to refresh."})
            return
        if not REFRESH_LOCK.acquire(blocking=False):
            self.respond_json(409, {"error": "A refresh is already running."})
            return
        try:
            subprocess.run(
                [sys.executable, str(ROOT / "backend" / "fetch_and_backtest.py"), "--refresh"],
                cwd=ROOT, check=True, timeout=180,
            )
        except (OSError, subprocess.SubprocessError) as error:
            self.log_error("Backtest refresh failed: %s", error)
            self.respond_json(500, {"error": "Refresh failed. The last successful bundle is unchanged."})
        else:
            self.respond_json(200, {"status": "refreshed"})
        finally:
            REFRESH_LOCK.release()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    with ThreadingHTTPServer(("0.0.0.0", port), DashboardHandler) as server:
        print(f"Bills Metric: http://0.0.0.0:{port}", flush=True)
        server.serve_forever()
