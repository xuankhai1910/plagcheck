"""Celery tasks: ``plagcheck.check`` (queue check) and ``plagcheck.webhook`` (queue webhook).

The corpus is indexed once in the worker's main process (``worker_init``), before the pool forks:
children share it copy-on-write and never race on the index cache. A child without it (solo
pool, tests) loads it on first use. Tasks return ids only (Celery logs return values).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import structlog
from celery import signals
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from plagcheck.config import get_settings
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.service.checks import run_check
from plagcheck.service.corpus import load_retriever, startup_retriever
from plagcheck.service.db.models import ApiClient, OutboxEvent
from plagcheck.service.db.session import make_engine, make_sessionmaker
from plagcheck.service.storage import LocalStorage
from plagcheck.service.webhook import body_bytes, deliver
from plagcheck.service.worker.app import app

log = structlog.get_logger(__name__)


class _Process:
    """Per-process state: the corpus (inherited from the parent) and the DB engine (made in
    the child, never shared across a fork)."""

    retriever: InMemoryRetriever | None = None
    engine: Engine | None = None
    sessions: sessionmaker[Session] | None = None


def retriever() -> InMemoryRetriever:
    if _Process.retriever is None:
        _Process.retriever = load_retriever(get_settings())
    return _Process.retriever


def sessions() -> sessionmaker[Session]:
    if _Process.sessions is None:
        _Process.engine = make_engine(get_settings())
        _Process.sessions = make_sessionmaker(_Process.engine)
    return _Process.sessions


@signals.worker_init.connect
def _load_corpus(**_: Any) -> None:
    """Celery's Signal.send catches and only logs an Exception of a receiver: SystemExit gets
    through, so a worker that cannot load its corpus stops (and fails its healthcheck) instead
    of letting each child load it lazily."""
    try:
        _Process.retriever = startup_retriever(get_settings())
    except Exception as exc:
        log.error("corpus_load_failed", error=type(exc).__name__)
        raise SystemExit(1) from exc


@app.task(name="plagcheck.check")
def check(check_id: str) -> str:
    settings = get_settings()
    event_id = run_check(
        check_id,
        sessions=sessions(),
        retriever=retriever(),
        settings=settings,
        storage=LocalStorage(settings),
    )
    # After the commit: an event whose enqueue fails stays pending in the outbox (T6 sweeps).
    app.send_task("plagcheck.webhook", args=[event_id])
    return event_id


@app.task(name="plagcheck.webhook")
def webhook(event_id: str) -> str:
    """Deliver an outbox event once (retries: PLAN M4 T6)."""
    settings = get_settings()
    with sessions()() as session, session.begin():
        event = session.get(OutboxEvent, event_id)
        if event is None or event.delivered_at is not None or event.given_up_at is not None:
            return event_id
        client = session.get(ApiClient, event.client_id)
        event.attempts += 1
        if client is None or not client.webhook_url or not client.webhook_secret:
            event.given_up_at, event.last_error = datetime.now(UTC), "NO_WEBHOOK_URL"
            return event_id
        result = deliver(
            client.webhook_url,
            client.webhook_secret,
            body_bytes(event.payload),
            int(time.time()),
            settings.webhook.timeout_s,
        )
        if result.ok:
            event.delivered_at = datetime.now(UTC)
        else:
            event.last_error = result.error
        log.info("webhook_attempt", event_id=event_id, ok=result.ok, error=result.error)
    return event_id
