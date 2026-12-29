#!/usr/bin/env python3
"""Serve the local shipment dashboard and its small JSON API."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import urllib.error

import agent


WEB_DIR = Path(__file__).parent / "web"
MAX_REQUEST_BYTES = 16_384


class DashboardHandler(BaseHTTPRequestHandler):
    def _send(self, status, body, content_type):
        body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status, result):
        self._send(status, json.dumps(result), "application/json; charset=utf-8")

    def do_GET(self):
        if self.path == "/api/shipments":
            shipments = agent.load_shipments()
            for shipment in shipments:
                shipment["risk"] = agent.assess_shipment_risk(shipment)["risk"]
            return self._send_json(200, {"shipments": shipments})

        pages = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
        }
        page = pages.get(self.path)
        if page is None:
            return self._send_json(404, {"error": "Not found."})
        filename, content_type = page
        self._send(200, (WEB_DIR / filename).read_text(encoding="utf-8"), content_type)

    def do_POST(self):
        if self.path != "/api/chat":
            return self._send_json(404, {"error": "Not found."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._send_json(400, {"error": "Invalid request length."})
        if length < 1 or length > MAX_REQUEST_BYTES:
            return self._send_json(413, {"error": "Message must be under 16 KB."})
        try:
            payload = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return self._send_json(400, {"error": "Request must contain valid JSON."})
        goal = payload.get("goal") if isinstance(payload, dict) else None
        if not isinstance(goal, str) or not goal.strip():
            return self._send_json(400, {"error": "Enter a question for the assistant."})
        if len(goal) > 2_000:
            return self._send_json(400, {"error": "Keep your question under 2,000 characters."})
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            return self._send_json(503, {"error": "Set OPENAI_API_KEY before asking the assistant."})
        assistant = agent.ShipmentAgent(
            api_key=api_key,
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
        )
        try:
            answer = assistant.run(goal.strip())
        except (urllib.error.URLError, TimeoutError, ValueError, RuntimeError) as error:
            self.log_error("Assistant request failed: %s", error)
            return self._send_json(502, {"error": "The assistant could not complete that request. Check the API settings and try again."})
        self._send_json(200, {"answer": answer})

    def log_message(self, format_string, *args):
        super().log_message(format_string, *args)


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 8000), DashboardHandler)
    print("Shipment assistant is running at http://127.0.0.1:8000")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping shipment assistant.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
