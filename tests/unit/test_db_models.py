"""Schema of the M4 tables as decided in PLAN M4-Q1 (checked on the SQLAlchemy metadata)."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import CheckConstraint, Index, UniqueConstraint

from plagcheck.service.db.models import CHECK_STATUSES, Base
from plagcheck.service.db.repositories import hash_api_key

SPEC = Path(__file__).parents[2] / "docs" / "api" / "openapi-v0.json"
TABLES = Base.metadata.tables


def test_only_the_m4_tables_exist() -> None:
    # Corpus tables (documents, fingerprints, hash_df, sentence_df...) come with M3.
    assert set(TABLES) == {"api_clients", "checks", "check_results", "outbox_events"}


def test_request_id_is_unique_per_client_only() -> None:
    checks = TABLES["checks"]
    uniques = {
        tuple(c.name for c in u.columns)
        for u in checks.constraints
        if isinstance(u, UniqueConstraint)
    }
    assert uniques == {("client_id", "request_id")}
    assert not checks.c.request_id.unique


def test_idempotency_hashes_survive_ttl() -> None:
    checks = TABLES["checks"]
    assert not checks.c.sha256.nullable
    assert not checks.c.params_sha256.nullable
    # Personal fields are nulled at RESULT_TTL (DECISIONS 2026-12-09).
    assert checks.c.file_name.nullable
    assert TABLES["check_results"].c.matches.nullable


def test_status_check_constraint_lists_the_contract_states() -> None:
    contract = json.loads(SPEC.read_text(encoding="utf-8"))
    assert list(CHECK_STATUSES) == contract["components"]["schemas"]["CheckStatus"]["enum"]
    checks = TABLES["checks"]
    (ck,) = [c for c in checks.constraints if isinstance(c, CheckConstraint)]
    for status in CHECK_STATUSES:
        assert f"'{status}'" in str(ck.sqltext)
    assert str(checks.c.status.type) == "TEXT"


def _indexes(table: str) -> dict[str, Index]:
    return {str(i.name): i for i in TABLES[table].indexes}


def test_indexes() -> None:
    checks = _indexes("checks")
    assert {tuple(c.name for c in i.columns) for i in checks.values()} == {
        ("status",),
        ("expires_at",),
    }
    pending = _indexes("outbox_events")["ix_outbox_events_pending"]
    assert [c.name for c in pending.columns] == ["next_attempt_at"]
    where = str(pending.dialect_options["postgresql"]["where"])
    assert where == "delivered_at IS NULL AND given_up_at IS NULL"


def test_webhook_secret_is_stored_readable_and_key_hashed() -> None:
    clients = TABLES["api_clients"]
    assert "webhook_secret" in clients.c
    assert "api_key" not in clients.c
    assert hash_api_key("k") == "8254c329a92850f6d539dd376f4816ee2764517da5e0235514af433164480d7a"
    assert len(hash_api_key("k")) == clients.c.key_hash.type.length  # type: ignore[attr-defined]
