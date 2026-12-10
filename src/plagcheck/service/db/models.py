"""SQLAlchemy models of the four M4 tables (ARCHITECTURE.md §7, PLAN M4-Q1).

The corpus tables (``sources``, ``documents``, ``document_sentences``, ``fingerprints``,
``hash_df``, ``sentence_df``) come with M3. A checked document never gets a row in any corpus
table (AGENTS.md §2.1): ``checks`` holds hashes and numbers of it, never its text.

Kept after RESULT_TTL: every column except ``checks.file_name``, the ``title`` / ``author_name``
keys of ``checks.params``, ``check_results.matches`` and the two result files (DECISIONS
2026-12-09). ``checks.params_sha256`` stays, so a replay after RESULT_TTL is still idempotent.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Check states of the contract (CheckStatus of docs/api/openapi-v0.json), in order.
CHECK_STATUSES = ("queued", "extracting", "matching", "rendering", "done", "failed")

# Deterministic constraint names, so migrations can drop what they create.
NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

SHA256_HEX = 64


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        dict[str, Any]: JSONB,
        datetime: DateTime(timezone=True),
    }


class ApiClient(Base):
    """A caller of the API (the .NET app is the first one)."""

    __tablename__ = "api_clients"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    key_hash: Mapped[str] = mapped_column(String(SHA256_HEX), unique=True)
    webhook_url: Mapped[str | None] = mapped_column(Text)
    # Readable on purpose: the service signs webhooks with it (DECISIONS 2026-12-09).
    webhook_secret: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Check(Base):
    """One submitted PDF and its lifecycle."""

    __tablename__ = "checks"
    __table_args__ = (
        UniqueConstraint("client_id", "request_id"),
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in CHECK_STATUSES) + ")", name="status"
        ),
        Index(None, "status"),
        Index(None, "expires_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # chk_<ULID>
    request_id: Mapped[str] = mapped_column(Text)
    client_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("api_clients.id"))
    status: Mapped[str] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    error_detail: Mapped[dict[str, Any] | None]
    file_name: Mapped[str | None] = mapped_column(Text)  # null after RESULT_TTL
    sha256: Mapped[str] = mapped_column(String(SHA256_HEX))
    params_sha256: Mapped[str] = mapped_column(String(SHA256_HEX))
    page_count: Mapped[int | None] = mapped_column(Integer)
    pages_without_text: Mapped[int | None] = mapped_column(Integer)
    extractor: Mapped[str | None] = mapped_column(Text)
    # title, author_name (both null after RESULT_TTL), sources, exclude_external_ids
    params: Mapped[dict[str, Any]]
    corpus_size: Mapped[int | None] = mapped_column(Integer)
    pipeline_version: Mapped[str | None] = mapped_column(Text)
    timings: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Database clock of the last claim queued -> extracting (migration 0002); NULL for rows
    # claimed before it (the sweeper then uses created_at).
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]


class CheckResult(Base):
    """Numbers of a finished check; ``matches`` and the files go at RESULT_TTL."""

    __tablename__ = "check_results"

    check_id: Mapped[str] = mapped_column(
        Text, ForeignKey("checks.id", ondelete="CASCADE"), primary_key=True
    )
    word_coverage: Mapped[float] = mapped_column(Float)
    sentence_ratio: Mapped[float] = mapped_column(Float)
    verbatim_coverage: Mapped[float] = mapped_column(Float)
    near_verbatim_coverage: Mapped[float] = mapped_column(Float)
    level: Mapped[str] = mapped_column(Text)
    matched_sources: Mapped[int] = mapped_column(Integer)
    summary: Mapped[dict[str, Any]]
    # Ids, token / sentence indexes, pages and sims only: never text (PLAN M4-Q1).
    matches: Mapped[dict[str, Any] | None]
    report_path: Mapped[str | None] = mapped_column(Text)
    highlight_path: Mapped[str | None] = mapped_column(Text)


class OutboxEvent(Base):
    """A webhook event, written in the transaction that finishes the check (at-least-once)."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_pending",
            "next_attempt_at",
            postgresql_where=text("delivered_at IS NULL AND given_up_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # evt_<ULID>
    client_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("api_clients.id"))
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]]
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    delivered_at: Mapped[datetime | None]
    given_up_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)  # error code / HTTP status, no body
