"""Fixtures of the in-process integration tests (make test-int)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from plagcheck.config import Settings
from tests.integration.test_migrations import alembic_config


@pytest.fixture
def own_database_url() -> Iterator[str]:
    """A database of its own on the integration postgres, migrated to head, dropped after.

    The stack's beat sweeps the shared database every 3 s and would race tests that backdate
    rows or count them."""
    base = make_url(Settings(_env_file=None).infra.database_url.get_secret_value())
    name = f"plagcheck_t_{uuid.uuid4().hex[:12]}"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = base.set(database=name).render_as_string(hide_password=False)
    try:
        command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
