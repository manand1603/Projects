#!/usr/bin/env python3
"""HTTP API and dashboard for Enterprise Data Governance."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from governance.orchestrator import Supervisor
from governance.monitoring import MonitoringService
from governance.platform import DataPlatform, PlatformError


ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
MAX_BODY = 64_000


def create_handler(platform=None, environ=None, monitor=None, supervisor=None):
    environ = os.environ if environ is None else environ
    platform = platform or DataPlatform(environ)
    supervisor = supervisor or Supervisor(platform, environ)
    if monitor is None:
        interval = int(environ.get("MONITOR_INTERVAL_SECONDS", "300"))
        monitor = MonitoringService(supervisor, interval)

    class Handler(BaseHTTPRequestHandler):
        def _json(self, status, value):
            body = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _static(self, filename, content_type):
            body = (WEB / filename).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            route = urlparse(self.path).path
            if route == "/":
                return self._static("index.html", "text/html; charset=utf-8")
            if route == "/app.css":
                return self._static("app.css", "text/css; charset=utf-8")
            if route == "/app.js":
                return self._static("app.js", "text/javascript; charset=utf-8")
            if route == "/api/status":
                return self._json(200, {
                    **platform.status(),
                    "ai_configured": bool(supervisor.api_key),
                    "monitor_interval_seconds": monitor.interval_seconds,
                })
            if route == "/api/dashboard":
                try:
                    return self._json(200, monitor.snapshot())
                except (PlatformError, RuntimeError, ValueError) as error:
                    return self._json(502, {"error": str(error)})
            return self._json(404, {"error": "Not found."})

        def do_POST(self):
            route = urlparse(self.path).path
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self._json(400, {"error": "Invalid request length."})
            if length <= 0 or length > MAX_BODY:
                return self._json(413, {"error": "Request must be under 64 KB."})
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return self._json(400, {"error": "Request body must be valid JSON."})
            if not isinstance(payload, dict):
                return self._json(400, {"error": "Request body must be an object."})
            try:
                if route == "/api/refresh":
                    return self._json(200, monitor.refresh())
                if route == "/api/investigate":
                    return self._json(200, supervisor.investigate(payload.get("question")))
                if route == "/api/approve":
                    return self._json(200, supervisor.approve(payload.get("recommendation_index")))
                return self._json(404, {"error": "Not found."})
            except ValueError as error:
                return self._json(400, {"error": str(error)})
            except (PlatformError, RuntimeError) as error:
                return self._json(502, {"error": str(error)})

        def log_message(self, format_string, *args):
            print(f"{self.address_string()} - {format_string % args}")

    return Handler


def main():
    platform = DataPlatform()
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    supervisor = Supervisor(platform)
    interval = int(os.environ.get("MONITOR_INTERVAL_SECONDS", "300"))
    monitor = MonitoringService(supervisor, interval)
    server = ThreadingHTTPServer(
        (host, port), create_handler(platform, monitor=monitor, supervisor=supervisor)
    )
    print(f"Enterprise Data Governance is available at http://{host}:{port}")
    monitor.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        monitor.stop()


if __name__ == "__main__":
    main()
