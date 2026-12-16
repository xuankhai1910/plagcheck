"""Webhook receiver of the integration stack (stdlib only, runs in a plain python image).

POST any path: keeps the raw body (base64), headers, the status answered and the time received
(unix seconds, float). GET /events: every request received, as JSON. The test verifies
signatures itself, on the raw bytes.

The answer is 200, unless a segment of the path asks otherwise (PLAN M4 T6), counted per path:
``fail-<n>``: 500 to the first n requests; ``fail-always``: always 500; ``slow-<n>``: the first n
requests wait SLOW_S seconds (longer than the stack's webhook timeout) before their 200.
"""

import base64
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EVENTS: list[dict[str, object]] = []
COUNTS: dict[str, int] = {}
LOCK = threading.Lock()
MODE = re.compile(r"^(fail|slow)-(\d+|always)$")
SLOW_S = 5.0


def answer(path: str, seen: int) -> tuple[int, float]:
    """(status, delay) of the ``seen``-th request (1-based) to ``path``."""
    for segment in path.split("/"):
        found = MODE.match(segment)
        if found is None:
            continue
        kind, count = found.groups()
        hit = count == "always" or seen <= int(count)
        if kind == "fail":
            return (500, 0.0) if hit else (200, 0.0)
        return (200, SLOW_S) if hit else (200, 0.0)
    return 200, 0.0


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        received = time.time()
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        with LOCK:
            COUNTS[self.path] = COUNTS.get(self.path, 0) + 1
            status, delay = answer(self.path, COUNTS[self.path])
            EVENTS.append(
                {
                    "path": self.path,
                    "headers": dict(self.headers.items()),
                    "body": base64.b64encode(body).decode("ascii"),
                    "status": status,
                    "time": received,
                }
            )
        time.sleep(delay)
        try:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
        except OSError:  # the sender timed out and closed the connection
            pass

    def do_GET(self) -> None:
        with LOCK:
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
