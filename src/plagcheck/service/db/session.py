"""Database engine and sessions from ``Settings.infra.database_url``."""

from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from plagcheck.config import Settings


def make_engine(settings: Settings) -> Engine:
    """A pooled engine; ``pool_pre_ping`` survives a restarted postgres."""
    return create_engine(settings.infra.database_url.get_secret_value(), pool_pre_ping=True)


def make_sessionmaker(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
