"""ULID ids of the contract: ``chk_<ULID>``, ``evt_<ULID>`` (26 Crockford base32 characters)."""

from __future__ import annotations

import secrets
import time

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ULID_LENGTH = 26


def new_ulid(now_ms: int | None = None) -> str:
    """48-bit millisecond time + 80 random bits, big-endian base32: sorts by creation time."""
    ms = int(time.time() * 1000) if now_ms is None else now_ms
    value = (ms << 80) | secrets.randbits(80)
    chars = []
    for _ in range(ULID_LENGTH):
        chars.append(CROCKFORD[value & 31])
        value >>= 5
    return "".join(reversed(chars))


def new_check_id() -> str:
    return f"chk_{new_ulid()}"


def new_event_id() -> str:
    return f"evt_{new_ulid()}"
