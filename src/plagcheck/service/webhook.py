"""Webhook signing and one delivery attempt (ARCHITECTURE.md §3.12, contract D7 / D8).

``X-Timestamp``: unix seconds; ``X-Signature``: ``sha256=`` + hex HMAC-SHA256(secret,
``X-Timestamp + "." + raw body``). Retries: ``outbox.py`` (PLAN M4 T6). Redirects are not followed:
the registered URL is the only destination (DECISIONS 2026-12-09).
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any

import httpx


def body_bytes(payload: dict[str, Any]) -> bytes:
    """The exact bytes sent (and signed)."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sign(secret: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(secret.encode("utf-8"), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"sha256={mac.hexdigest()}"


@dataclass(frozen=True, slots=True)
class Delivery:
    ok: bool
    error: str | None  # HTTP status or exception class; never the response body


def deliver(url: str, secret: str, body: bytes, timestamp: int, timeout_s: float) -> Delivery:
    headers = {
        "Content-Type": "application/json",
        "X-Timestamp": str(timestamp),
        "X-Signature": sign(secret, timestamp, body),
    }
    try:
        response = httpx.post(
            url, content=body, headers=headers, timeout=timeout_s, follow_redirects=False
        )
    except httpx.HTTPError as exc:
        return Delivery(False, type(exc).__name__)
    if 200 <= response.status_code < 300:
        return Delivery(True, None)
    return Delivery(False, f"HTTP {response.status_code}")
