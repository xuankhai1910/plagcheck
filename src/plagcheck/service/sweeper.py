"""The maintenance sweep (PLAN M4 T5), run by beat every ``sweeper.interval``:

1. a check still ``queued`` ``sweeper.requeue_after`` after it was created gets its job sent
   again (the enqueue after the commit failed, or Redis lost it), at most once per that period,
   and only while the ``check`` queue on Redis is empty: with jobs waiting, an old queued check
   is more likely behind them than lost, and resending every period would only grow the queue.
   Two jobs of one check are harmless: ``checks.claim`` lets one through (a job already
   reserved by a busy worker is not in the queue, so it can still get a twin);
2. a check ``extracting`` / ``matching`` / ``rendering`` for longer than the check time limit +
   ``sweeper.stuck_grace`` (from ``started_at``, the database clock; ``created_at`` for rows
   claimed before migration 0002) is failed INTERNAL with check.failed, its upload and result
   folder deleted: covers a worker container killed as a whole (the worker-lost handler lives
   in the same container);
3. an upload or result folder of no live check (no row; for an upload: the row is not queued /
   processing; for a result folder: not processing and not done-and-unexpired) that has not
   been modified for ``sweeper.orphan_after`` is deleted. Recent files are never touched: an
   upload being written has no row yet.

Rows are compared with the database's now(), files with their mtime. ``created_at`` and
``started_at`` are written by the database; ``expires_at`` (and ``finished_at``) still by the
worker's clock (PLAN T7 proposal: one clock). Logs carry ids and counts only.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import structlog
from sqlalchemy import func, select

from plagcheck.config import Settings
from plagcheck.service.checks import PROCESSING, Sessions, abort_check
from plagcheck.service.db.models import Check
from plagcheck.service.storage import LocalStorage

log = structlog.get_logger(__name__)

ACTIVE = ("queued", *PROCESSING)  # an upload of these is in use

Send = Callable[[str, str], None]  # (task name, id): enqueue a job
Gate = Callable[[str], bool]  # check id -> may it be requeued now (once per requeue_after)
Waiting = Callable[[], int]  # jobs waiting in the check queue on Redis (LLEN)


@dataclass
class SweepReport:
    requeued: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)  # aborted check ids
    events: list[str] = field(default_factory=list)  # check.failed events to deliver
    deleted_uploads: int = 0
    deleted_results: int = 0
    errors: list[str] = field(default_factory=list)  # steps that raised


def _newest_mtime(path: Path) -> float | None:
    """Newest mtime of a file, or of a folder and everything in it; None when it vanished
    while being read (a check finishing deletes its upload at any time)."""
    try:
        if path.is_file():
            return path.stat().st_mtime
        times = [path.stat().st_mtime]
        times += [p.stat().st_mtime for p in path.rglob("*")]
        return max(times)
    except FileNotFoundError:
        return None


def _older(path: Path, cutoff: float) -> bool:
    mtime = _newest_mtime(path)
    return mtime is not None and mtime < cutoff


@dataclass(frozen=True, slots=True)
class _Row:
    status: str
    expired: bool  # expires_at passed, by the database clock (False when not set)


def _rows(sessions: Sessions, ids: Iterable[str]) -> dict[str, _Row]:
    wanted = sorted(set(ids))
    if not wanted:
        return {}
    expired = func.coalesce(Check.expires_at <= func.now(), False)
    with sessions() as session:
        found = session.execute(
            select(Check.id, Check.status, expired).where(Check.id.in_(wanted))
        ).all()
        return {id_: _Row(status, bool(gone)) for id_, status, gone in found}


def requeue_lost(
    sessions: Sessions,
    settings: Settings,
    send: Send,
    gate: Gate,
    waiting: Waiting,
    report: SweepReport,
) -> None:
    """The queue is read before the gate: a skipped check keeps its chance for the next sweep."""
    with sessions() as session:
        ids = (
            session.execute(
                select(Check.id).where(
                    Check.status == "queued",
                    Check.created_at < func.now() - settings.sweeper.requeue_after,
                )
            )
            .scalars()
            .all()
        )
    if not ids:
        return
    backlog = waiting()
    if backlog:
        log.info("requeue_skipped", candidates=len(ids), waiting=backlog)
        return
    for check_id in ids:
        if gate(check_id):
            send("plagcheck.check", check_id)
            report.requeued.append(check_id)
            log.warning("check_requeued", check_id=check_id)


def fail_stuck(
    sessions: Sessions,
    storage: LocalStorage,
    settings: Settings,
    send: Send,
    report: SweepReport,
) -> None:
    """Each check.failed is sent right after its commit: a later step failing must not leave
    a failed check unannounced (the next sweep no longer sees it as stuck)."""
    limit = timedelta(seconds=settings.worker.check_time_limit_s) + settings.sweeper.stuck_grace
    with sessions() as session:
        ids = (
            session.execute(
                select(Check.id).where(
                    Check.status.in_(PROCESSING),
                    func.coalesce(Check.started_at, Check.created_at) < func.now() - limit,
                )
            )
            .scalars()
            .all()
        )
    for check_id in ids:
        event_id = abort_check(sessions, storage, check_id, "stuck")
        if event_id is not None:
            report.failed.append(check_id)
            report.events.append(event_id)
            send("plagcheck.webhook", event_id)


def delete_orphans(
    sessions: Sessions,
    storage: LocalStorage,
    settings: Settings,
    report: SweepReport,
    now: float | None = None,
) -> None:
    cutoff = (time.time() if now is None else now) - settings.sweeper.orphan_after.total_seconds()
    uploads = [(i, p) for i, p in storage.uploads() if _older(p, cutoff)]
    results = [(i, p) for i, p in storage.result_dirs() if _older(p, cutoff)]
    rows = _rows(sessions, [i for i, _ in uploads + results])
    for check_id, path in uploads:
        row = rows.get(check_id)
        if row is None or row.status not in ACTIVE:
            path.unlink(missing_ok=True)
            report.deleted_uploads += 1
    for check_id, path in results:
        row = rows.get(check_id)
        live = row is not None and (
            row.status in PROCESSING or (row.status == "done" and not row.expired)
        )
        if not live:
            shutil.rmtree(path, ignore_errors=True)
            report.deleted_results += 1
    for day in storage.day_dirs():
        try:
            if not any(day.iterdir()) and day.stat().st_mtime < cutoff:
                day.rmdir()
        except OSError:  # a check wrote into it meanwhile, or it is gone
            continue


def sweep(
    sessions: Sessions,
    storage: LocalStorage,
    settings: Settings,
    send: Send,
    gate: Gate,
    waiting: Waiting,
) -> SweepReport:
    """The three steps, each on its own: one failing (Redis down, a file system error) is
    logged and does not skip the others."""
    report = SweepReport()
    steps: tuple[tuple[str, Callable[[], None]], ...] = (
        ("fail_stuck", lambda: fail_stuck(sessions, storage, settings, send, report)),
        ("requeue_lost", lambda: requeue_lost(sessions, settings, send, gate, waiting, report)),
        ("delete_orphans", lambda: delete_orphans(sessions, storage, settings, report)),
    )
    for name, step in steps:
        try:
            step()
        except Exception as exc:
            report.errors.append(name)
            log.error("sweep_step_failed", step=name, error=type(exc).__name__)
    log.info(
        "sweep_done",
        requeued=len(report.requeued),
        failed=len(report.failed),
        deleted_uploads=report.deleted_uploads,
        deleted_results=report.deleted_results,
        errors=report.errors,
    )
    return report
