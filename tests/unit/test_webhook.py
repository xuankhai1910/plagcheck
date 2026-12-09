"""Webhook signature (D8), the shared test vector and ids of the contract."""

from __future__ import annotations

import json
import re
from pathlib import Path

from plagcheck.service.ids import new_check_id, new_event_id, new_ulid
from plagcheck.service.webhook import body_bytes, sign
from tests.support.signature import verify

VECTOR = json.loads(
    (Path(__file__).parents[2] / "docs" / "api" / "webhook-test-vector.json").read_text("utf-8")
)
CHECK_ID = re.compile(r"^chk_[0-9A-HJKMNP-TV-Z]{26}$")


def test_vector_is_what_the_service_signs() -> None:
    body = VECTOR["body"].encode("utf-8")
    assert sign(VECTOR["secret"], int(VECTOR["timestamp"]), body) == VECTOR["signature"]


def test_independent_verifier_accepts_the_vector_and_rejects_changes() -> None:
    body = VECTOR["body"].encode("utf-8")
    secret, ts, sig = VECTOR["secret"], VECTOR["timestamp"], VECTOR["signature"]
    assert verify(secret, ts, sig, body)
    assert not verify(secret, ts, sig, body.replace(b"0.124", b"0.125"))
    assert not verify(secret, str(int(ts) + 1), sig, body)
    assert not verify(secret + "x", ts, sig, body)
    assert not verify(secret, ts, sig.removeprefix("sha256="), body)


def test_service_signature_verifies_on_utf8_bodies() -> None:
    body = body_bytes({"request_id": "đồ-án-ồ", "n": 1})
    assert "đồ-án-ồ".encode() in body  # raw UTF-8, not \u-escaped
    assert verify("s", "1700000000", sign("s", 1700000000, body), body)


def test_ids_follow_the_contract_pattern_and_sort_by_time() -> None:
    assert CHECK_ID.match(new_check_id())
    assert re.match(r"^evt_[0-9A-HJKMNP-TV-Z]{26}$", new_event_id())
    assert new_ulid(1_000) < new_ulid(2_000)
    assert new_ulid(0).startswith("0000000000")
