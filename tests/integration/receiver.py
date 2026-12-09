"""Webhook receiver of the integration stack (stdlib only, runs in a plain python image).

POST any path: answers 200 and keeps the raw body (base64) and headers. GET /events: every
request received, as JSON. The test verifies signatures itself, on the raw bytes.
"""

import base64
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EVENTS: list[dict[str, object]] = []


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        EVENTS.append(
            {
                "path": self.path,
                "headers": dict(self.headers.items()),
                "body": base64.b64encode(body).decode("ascii"),
            }
        )
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        data = json.dumps(EVENTS).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
