"""Alembic 0001 on a throwaway database (PLAN M4 T0): upgrade, models in step, add-client, down.

Needs ``make up`` (postgres on localhost). The test creates its own database next to the dev
one and drops it afterwards: the dev database is never touched.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from typer.testing import CliRunner

from plagcheck.cli import app as cli
from plagcheck.config import Settings
from plagcheck.service.db.models import Base
from plagcheck.service.db.repositories import hash_api_key

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
M4_TABLES = {"api_clients", "checks", "check_results", "outbox_events"}


@pytest.fixture
def db_url() -> Iterator[str]:
    base = make_url(Settings(_env_file=None).infra.database_url.get_secret_value())
    name = f"plagcheck_test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield base.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def alembic_config(url: str) -> Config:
    config = Config(str(REPO / "alembic.ini"))
    config.attributes["url"] = url
    config.attributes["configure_logger"] = False
    return config


def printed(stdout: str) -> dict[str, str]:
    """``key: value`` lines of add-client (log lines, if any, are not of that form)."""
    keys = ("client_id", "api_key", "webhook_secret")
    pairs = (line.split(": ", 1) for line in stdout.splitlines() if line.startswith(keys))
    return {k: v for k, v in pairs}


def tables(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names()) - {"alembic_version"}


def test_upgrade_matches_models_then_downgrade(db_url: str) -> None:
    config = alembic_config(db_url)
    command.upgrade(config, "head")
    engine = create_engine(db_url)
    try:
        assert tables(engine) == M4_TABLES
        with engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
        assert diff == []
        # Unique per client, not over the table (M4-Q1).
        with engine.begin() as conn:
            for name in ("a", "b"):
                conn.execute(
                    text("INSERT INTO api_clients (name, key_hash) VALUES (:n, :h)"),
                    {"n": name, "h": hash_api_key(name)},
                )
            ids = conn.execute(text("SELECT id FROM api_clients ORDER BY name")).scalars().all()
            insert = text(
                "INSERT INTO checks (id, request_id, client_id, status, sha256, params_sha256,"
                " params) VALUES (:id, :r, :c, :s, :h, :h, '{}')"
            )
            row = {"r": "r1", "s": "queued", "h": "0" * 64}
            conn.execute(insert, {**row, "id": "chk_1", "c": ids[0]})
            conn.execute(insert, {**row, "id": "chk_2", "c": ids[1]})
        with (
            pytest.raises(IntegrityError, match="uq_checks_client_id_request_id"),
            engine.begin() as conn,
        ):
            conn.execute(insert, {**row, "id": "chk_3", "c": ids[0]})
        # compare_metadata does not compare CHECK constraints or index predicates: test them.
        with pytest.raises(IntegrityError, match="ck_checks_status"), engine.begin() as conn:
            conn.execute(insert, {**row, "id": "chk_4", "c": ids[0], "r": "r2", "s": "waiting"})
        with engine.connect() as conn:
            indexdef = conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_outbox_events_pending'")
            ).scalar_one()
        assert "(next_attempt_at)" in indexdef
        assert "WHERE ((delivered_at IS NULL) AND (given_up_at IS NULL))" in indexdef
        columns = {c["name"] for c in inspect(engine).get_columns("checks")}
        assert "started_at" in columns  # 0002
    finally:
        engine.dispose()
    command.downgrade(config, "0001")
    engine = create_engine(db_url)
    try:
        assert "started_at" not in {c["name"] for c in inspect(engine).get_columns("checks")}
    finally:
        engine.dispose()
    command.downgrade(config, "base")
    engine = create_engine(db_url)
    try:
        assert tables(engine) == set()
    finally:
        engine.dispose()


def test_add_client_stores_the_key_hash_only(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    command.upgrade(alembic_config(db_url), "head")
    monkeypatch.setenv("PLAGCHECK_INFRA__DATABASE_URL", db_url)
    monkeypatch.delenv("PLAGCHECK_API__API_KEY", raising=False)
    runner = CliRunner()
    result = runner.invoke(cli, ["add-client", "dotnet", "--webhook-url", "http://hook/x"])
    assert result.exit_code == 0, result.output
    lines = printed(result.stdout)
    assert set(lines) == {"client_id", "api_key", "webhook_secret"}
    engine = create_engine(db_url)
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT key_hash, webhook_url, webhook_secret FROM api_clients")
            ).one()
    finally:
        engine.dispose()
    assert row.key_hash == hash_api_key(lines["api_key"])
    assert lines["api_key"] not in row
    assert (row.webhook_url, row.webhook_secret) == ("http://hook/x", lines["webhook_secret"])
    # A given key is not echoed back; a second client of the same name is refused.
    again = runner.invoke(cli, ["add-client", "dotnet", "--api-key", "k"])
    assert again.exit_code == 2
    other = runner.invoke(cli, ["add-client", "dev", "--api-key", "k"])
    assert other.exit_code == 0
    assert set(printed(other.stdout)) == {"client_id"}
