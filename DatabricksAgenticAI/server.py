#!/usr/bin/env python3
"""HTTP application for the Agentic Supply Chain conversational assistant."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from catalog_agent import CatalogAgent
from data_platform import DataPlatform


WEB_DIR = Path(__file__).parent / "web"
MAX_BODY_BYTES = 64_000


def create_handler(platform=None, environ=None):
    environ = os.environ if environ is None else environ
    platform = platform or DataPlatform(environ)
    agent = CatalogAgent(
        data_platform=platform,
        api_key=environ.get("OPENAI_API_KEY", ""),
        base_url=environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        model=environ.get("OPENAI_MODEL", "gpt-4o-mini"),
    )

    class Handler(BaseHTTPRequestHandler):
        def _json(self, status, data):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _static(self, filename, content_type):
            body = (WEB_DIR / filename).read_bytes()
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
                    "ai_configured": bool(agent.api_key),
                })
            if route == "/api/assets":
                try:
                    return self._json(200, {"assets": platform.discover_assets()})
                except RuntimeError as error:
                    return self._json(502, {"error": str(error)})
            return self._json(404, {"error": "Not found."})

        def do_POST(self):
            if urlparse(self.path).path != "/api/chat":
                return self._json(404, {"error": "Not found."})
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self._json(400, {"error": "Invalid request length."})
            if content_length <= 0 or content_length > MAX_BODY_BYTES:
                return self._json(413, {"error": "Request must be under 64 KB."})
            try:
                payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return self._json(400, {"error": "Request body must be valid JSON."})
            if not isinstance(payload, dict):
                return self._json(400, {"error": "Request body must be an object."})
            question = payload.get("question")
            if not isinstance(question, str) or not question.strip():
                return self._json(400, {"error": "Enter a question to get started."})
            if len(question) > 4000:
                return self._json(400, {"error": "Questions must be under 4,000 characters."})
            try:
                result = agent.run(question.strip(), payload.get("history"))
                return self._json(200, result)
            except ValueError as error:
                return self._json(400, {"error": str(error)})
            except RuntimeError as error:
                return self._json(502, {"error": str(error)})

        def log_message(self, format_string, *args):
            print(f"{self.address_string()} - {format_string % args}")

    return Handler


def main():
    platform = DataPlatform()
    server = ThreadingHTTPServer(
        (os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8000"))),
        create_handler(platform),
    )
    print(f"Agentic analytics UI available at http://{server.server_address[0]}:{server.server_address[1]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
