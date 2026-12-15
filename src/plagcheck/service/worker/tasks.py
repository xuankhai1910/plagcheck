"""Celery tasks: ``plagcheck.check`` (queue check), ``plagcheck.webhook`` (queue webhook) and
``plagcheck.sweep`` (queue maintenance, sent by beat).

The corpus is indexed once in the worker's main process (``worker_init``), before the pool forks:
children share it copy-on-write and never race on the index cache. A child without it (solo
pool, tests) loads it on first use. Tasks return ids only (Celery logs return values).

A child killed in the middle of a check (OOM killer, ``kill -9``, hard time limit) never runs
the check's own cleanup: the main process gets ``task_failure`` with ``WorkerLostError`` /
``TimeLimitExceeded`` and fails the check INTERNAL there (``abort_check``), with a throwaway
engine so no pooled connection is inherited by the children it forks later. If the whole
container dies, the sweeper does it (``sweeper.py``).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import redis
import structlog
from celery import signals
from celery.exceptions import TimeLimitExceeded, WorkerLostError
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from plagcheck.config import get_settings
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.service.checks import abort_check, run_check
from plagcheck.service.corpus import load_retriever, startup_retriever
from plagcheck.service.db.models import ApiClient, OutboxEvent
from plagcheck.service.db.session import make_engine, make_sessionmaker
from plagcheck.service.storage import LocalStorage
from plagcheck.service.sweeper import sweep as run_sweep
from plagcheck.service.webhook import body_bytes, deliver
from plagcheck.service.worker.app import TASK_ROUTES, app

log = structlog.get_logger(__name__)

CHECK_QUEUE = TASK_ROUTES["plagcheck.check"]["queue"]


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


@signals.worker_process_init.connect
def _fresh_engine(**_: Any) -> None:
    """A child never uses an engine of its parent (pooled sockets do not survive a fork)."""
    _Process.engine, _Process.sessions = None, None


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


@app.task(name="plagcheck.check", time_limit=get_settings().worker.check_time_limit_s)
def check(check_id: str) -> str | None:
    settings = get_settings()
    event_id = run_check(
        check_id,
        sessions=sessions(),
        retriever=retriever(),
        settings=settings,
        storage=LocalStorage(settings),
    )
    # After the commit: an event whose enqueue fails stays pending in the outbox (T6 sweeps).
    if event_id is not None:
        app.send_task("plagcheck.webhook", args=[event_id])
    return event_id


def check_lost(check_id: str, reason: str) -> str | None:
    """Fail a check whose child died; runs in the main process (throwaway engine)."""
    settings = get_settings()
    engine = create_engine(settings.infra.database_url.get_secret_value(), poolclass=NullPool)
    try:
        event_id = abort_check(make_sessionmaker(engine), LocalStorage(settings), check_id, reason)
    finally:
        engine.dispose()
    if event_id is not None:
        app.send_task("plagcheck.webhook", args=[event_id])
    return event_id


@signals.task_failure.connect(sender=check)
def _check_lost(
    exception: BaseException | None = None, args: tuple[Any, ...] | None = None, **_: Any
) -> None:
    """WorkerLostError (child killed: OOM, signal) and TimeLimitExceeded (hard limit) only:
    any other exception was already handled inside run_check."""
    if not isinstance(exception, WorkerLostError | TimeLimitExceeded) or not args:
        return
    reason = "time_limit" if isinstance(exception, TimeLimitExceeded) else "worker_lost"
    try:
        check_lost(str(args[0]), reason)
    except Exception as exc:  # the sweeper fails it later
        log.error("check_lost_not_recorded", check_id=args[0], error=type(exc).__name__)


class _Gate:
    """Requeue a check at most once per ``sweeper.requeue_after`` (Redis SET NX EX), and only
    when no job waits in the check queue (``waiting``)."""

    def __init__(self, url: str, seconds: int) -> None:
        self.client = redis.Redis.from_url(url)
        self.seconds = seconds

    def __call__(self, check_id: str) -> bool:
        key = f"plagcheck:requeued:{check_id}"
        return bool(self.client.set(key, b"1", nx=True, ex=self.seconds))

    def waiting(self) -> int:
        """Jobs waiting in the check queue: kombu's Redis transport keeps a queue as a list
        named after it (messages without priority; this service sends none). Jobs reserved
        by a worker are not counted."""
        return int(self.client.llen(CHECK_QUEUE))


@app.task(name="plagcheck.sweep")
def sweep() -> dict[str, int]:
    settings = get_settings()
    gate = _Gate(
        settings.infra.redis_url, max(1, int(settings.sweeper.requeue_after.total_seconds()))
    )
    try:
        report = run_sweep(
            sessions(),
            LocalStorage(settings),
            settings,
            lambda name, id_: app.send_task(name, args=[id_]),
            gate,
            gate.waiting,
        )
    finally:
        gate.client.close()
    return {
        "requeued": len(report.requeued),
        "failed": len(report.failed),
        "deleted_uploads": report.deleted_uploads,
        "deleted_results": report.deleted_results,
    }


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
