"""Webhook signature check written from the contract text only (D8), independent of
plagcheck.service.webhook: the way the .NET side is expected to verify."""

from __future__ import annotations

import hashlib
import hmac


def verify(secret: str, timestamp_header: str, signature_header: str, raw_body: bytes) -> bool:
    """X-Signature == "sha256=" + hex HMAC-SHA256(secret, X-Timestamp + "." + raw body)."""
    if not signature_header.startswith("sha256="):
        return False
    message = timestamp_header.encode("ascii") + b"." + raw_body
    expected = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.removeprefix("sha256="))
