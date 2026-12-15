"""PLAN M4 T5 in process, against the integration database (make test-int), storage in tmp:

- ``claim``: started_at from the database clock, set again on every claim; of two concurrent
  claims exactly one wins;
- the sweeper: stuck checks failed INTERNAL from started_at, or created_at for rows claimed
  before migration 0002 (started_at NULL); lost queued jobs requeued once per period, and only
  while the check queue on Redis is empty; orphan
  uploads / result folders deleted, live and recent ones kept;
- a run whose check was failed meanwhile writes no result.

Rows are backdated instead of shortening thresholds: the defaults of config.py are the ones
tested.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from plagcheck.config import Settings
from plagcheck.service import sweeper
from plagcheck.service.checks import Claimed, abort_check, claim, run_check
from plagcheck.service.db.models import Check, CheckResult, OutboxEvent
from plagcheck.service.db.repositories import create_client
from plagcheck.service.db.session import make_sessionmaker
from plagcheck.service.idempotency import params_sha256
from plagcheck.service.ids import new_check_id
from plagcheck.service.storage import HIGHLIGHT, REPORT, LocalStorage
from plagcheck.service.sweeper import SweepReport, delete_orphans, fail_stuck, requeue_lost
from tests.integration.test_migrations import alembic_config

pytestmark = pytest.mark.integration

INT_DIR = Path(os.environ.get("INT_DIR", "storage/int"))
HOUR = timedelta(hours=1)


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Settings, LocalStorage]]:
    if not (INT_DIR / "check" / "check.pdf").is_file():
        pytest.skip("run through make test-int (it generates storage/int)")
    monkeypatch.setenv("PLAGCHECK_INFRA__STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("PLAGCHECK_CORPUS__DIR", str(INT_DIR / "corpus"))
    settings = Settings(_env_file=None)
    yield settings, LocalStorage(settings)


@pytest.fixture
def sessions(env: tuple[Settings, LocalStorage]) -> Iterator[sessionmaker[Session]]:
    """A database of its own (migrated to head): the stack's beat sweeps the shared one every
    3 s and would race these tests for their backdated rows."""
    base = make_url(env[0].infra.database_url.get_secret_value())
    name = f"plagcheck_sweep_{uuid.uuid4().hex[:12]}"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = base.set(database=name).render_as_string(hide_password=False)
    command.upgrade(alembic_config(url), "head")
    engine = create_engine(url)
    try:
        yield make_sessionmaker(engine)
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def client_id(sessions: sessionmaker[Session]) -> int:
    with sessions.begin() as session:
        return create_client(session, f"sw-{uuid.uuid4().hex[:8]}").id


def add_check(
    sessions: sessionmaker[Session],
    client_id: int,
    status: str,
    *,
    age: timedelta = timedelta(0),
    started_age: timedelta | None = None,
    expires_in: timedelta | None = None,
) -> str:
    """A row created ``age`` ago (database clock), started ``started_age`` ago (None: NULL)."""
    check_id = new_check_id()
    with sessions.begin() as session:
        session.add(
            Check(
                id=check_id,
                request_id=f"sw-{check_id}",
                client_id=client_id,
                status=status,
                sha256="0" * 64,
                params_sha256=params_sha256(),
                params={},
            )
        )
        session.flush()
        session.execute(
            text(
                "UPDATE checks SET created_at = now() - :age,"
                " started_at = now() - CAST(:started AS interval),"
                " expires_at = now() + CAST(:expires AS interval) WHERE id = :id"
            ),
            {
                "age": age,
                "started": started_age,
                "expires": expires_in,
                "id": check_id,
            },
        )
    return check_id


def row(sessions: sessionmaker[Session], check_id: str) -> Check:
    with sessions() as session:
        found = session.get(Check, check_id)
        assert found is not None
        return found


def events_of(sessions: sessionmaker[Session], check_id: str) -> list[OutboxEvent]:
    with sessions() as session:
        return list(
            session.scalars(
                select(OutboxEvent).where(OutboxEvent.payload["check_id"].astext == check_id)
            )
        )


def plant(storage: LocalStorage, check_id: str, *, old: bool) -> tuple[Path, Path]:
    """An upload and a result folder with highlight.pdf; mtimes 2 h ago when ``old``."""
    upload = storage.upload_path(check_id)
    upload.parent.mkdir(parents=True, exist_ok=True)
    upload.write_bytes(b"%PDF-")
    folder = storage.result_dir(check_id, date(2026, 1, 1))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / HIGHLIGHT).write_bytes(b"%PDF-")
    if old:
        past = time.time() - 2 * 3600
        for path in (upload, folder / HIGHLIGHT, folder):
            os.utime(path, (past, past))
    return upload, folder


# --- claim ------------------------------------------------------------------------------------


def test_claim_sets_started_at_from_the_database_clock_each_time(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    check_id = add_check(sessions, client_id, "queued", started_age=timedelta(days=3))
    assert claim(sessions, check_id) == Claimed(params={}, file_name="")
    with sessions() as session:
        lag = session.execute(
            text("SELECT now() - started_at FROM checks WHERE id = :id"), {"id": check_id}
        ).scalar_one()
    assert timedelta(0) <= lag < timedelta(seconds=30)  # set afresh, by the database
    assert row(sessions, check_id).status == "extracting"
    assert claim(sessions, check_id) is None  # not queued any more


def test_two_concurrent_claims_give_one_winner(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    def race(check_id: str) -> list[bool]:
        barrier = threading.Barrier(2)
        won: list[bool] = []

        def go() -> None:
            barrier.wait()
            won.append(claim(sessions, check_id) is not None)

        threads = [threading.Thread(target=go) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return won

    for _ in range(5):
        assert sorted(race(add_check(sessions, client_id, "queued"))) == [False, True]


# --- stuck checks -----------------------------------------------------------------------------


def test_stuck_checks_fail_internal_with_their_files(
    env: tuple[Settings, LocalStorage], sessions: sessionmaker[Session], client_id: int
) -> None:
    settings, storage = env
    stuck = add_check(sessions, client_id, "rendering", age=3 * HOUR, started_age=2 * HOUR)
    # claimed before migration 0002: started_at NULL, created_at stands in
    legacy = add_check(sessions, client_id, "extracting", age=2 * HOUR)
    legacy_recent = add_check(sessions, client_id, "extracting", age=timedelta(minutes=1))
    # queued for hours, then claimed a minute ago: not stuck
    requeued = add_check(
        sessions, client_id, "matching", age=5 * HOUR, started_age=timedelta(minutes=1)
    )
    files = {cid: plant(storage, cid, old=False) for cid in (stuck, legacy, requeued)}

    report = SweepReport()
    sent: list[tuple[str, str]] = []
    fail_stuck(sessions, storage, settings, lambda n, i: sent.append((n, i)), report)

    assert set(report.failed) == {stuck, legacy}
    for cid in (stuck, legacy):
        failed = row(sessions, cid)
        assert (failed.status, failed.error_code, failed.error_detail) == (
            "failed",
            "INTERNAL",
            None,
        )
        (event,) = events_of(sessions, cid)
        assert event.type == "check.failed" and event.id in report.events
        assert ("plagcheck.webhook", event.id) in sent
        assert event.payload["error_code"] == "INTERNAL"
        upload, folder = files[cid]
        assert not upload.exists() and not folder.exists()
    assert row(sessions, legacy_recent).status == "extracting"
    assert row(sessions, requeued).status == "matching"
    assert all(p.exists() for p in files[requeued])
    # a second sweep changes nothing (no second event)
    again = SweepReport()
    fail_stuck(sessions, storage, settings, lambda n, i: None, again)
    assert stuck not in again.failed and len(events_of(sessions, stuck)) == 1


# --- lost jobs ----------------------------------------------------------------------------------


def test_lost_queued_job_is_requeued_once_per_period(
    env: tuple[Settings, LocalStorage], sessions: sessionmaker[Session], client_id: int
) -> None:
    settings = env[0]
    lost = add_check(sessions, client_id, "queued", age=HOUR)
    fresh = add_check(sessions, client_id, "queued", age=timedelta(minutes=1))
    sent: list[tuple[str, str]] = []
    seen: set[str] = set()

    def gate(check_id: str) -> bool:  # stands in for Redis SET NX EX
        first = check_id not in seen
        seen.add(check_id)
        return first

    for _ in range(2):
        requeue_lost(
            sessions, settings, lambda n, i: sent.append((n, i)), gate, lambda: 0, SweepReport()
        )
    mine = [s for s in sent if s[1] in (lost, fresh)]
    assert mine == [("plagcheck.check", lost)]


def test_queued_check_behind_a_backlog_is_not_requeued(
    env: tuple[Settings, LocalStorage], sessions: sessionmaker[Session], client_id: int
) -> None:
    """A queue longer than requeue_after is not a lost job: resending every period would only
    grow it. The gate is not consulted, so the check keeps its turn once the queue drains."""
    settings = env[0]
    old = add_check(sessions, client_id, "queued", age=HOUR)
    sent: list[tuple[str, str]] = []
    asked: list[str] = []

    def gate(check_id: str) -> bool:
        asked.append(check_id)
        return True

    report = SweepReport()
    requeue_lost(sessions, settings, lambda n, i: sent.append((n, i)), gate, lambda: 5, report)
    assert sent == [] and asked == [] and report.requeued == []
    # drained: requeued on the next sweep
    requeue_lost(sessions, settings, lambda n, i: sent.append((n, i)), gate, lambda: 0, report)
    assert sent == [("plagcheck.check", old)] and report.requeued == [old]


def test_waiting_counts_jobs_in_the_check_queue_on_redis(
    env: tuple[Settings, LocalStorage],
) -> None:
    """The real key: kombu's Redis transport keeps the check queue as a list named "check".
    Database 15 of the stack's Redis, so the worker never sees these jobs."""
    import redis

    from plagcheck.service.worker.app import create_celery
    from plagcheck.service.worker.tasks import _Gate

    url = env[0].infra.redis_url.rsplit("/", 1)[0] + "/15"
    redis.Redis.from_url(url).flushdb()
    probe = env[0].model_copy(update={"infra": env[0].infra.model_copy(update={"redis_url": url})})
    gate = _Gate(url, 60)
    try:
        assert gate.waiting() == 0
        celery = create_celery(probe)
        for i in range(3):
            celery.send_task("plagcheck.check", args=[f"chk_probe{i}"])
        celery.send_task("plagcheck.webhook", args=["evt_probe"])  # another queue: not counted
        assert gate.waiting() == 3
    finally:
        gate.client.flushdb()
        gate.client.close()


# --- orphans ------------------------------------------------------------------------------------


def test_orphans_are_deleted_live_and_recent_files_kept(
    env: tuple[Settings, LocalStorage], sessions: sessionmaker[Session], client_id: int
) -> None:
    settings, storage = env
    done = add_check(sessions, client_id, "done", expires_in=timedelta(days=7))
    expired = add_check(sessions, client_id, "done", expires_in=-HOUR)
    failed = add_check(sessions, client_id, "failed")
    queued = add_check(sessions, client_id, "queued")
    no_row = new_check_id()
    recent_no_row = new_check_id()
    planted = {
        cid: plant(storage, cid, old=True) for cid in (done, expired, failed, queued, no_row)
    }
    recent = plant(storage, recent_no_row, old=False)
    part = storage.upload_path(new_check_id()).with_suffix(".part")  # upload being written
    part.write_bytes(b"%PDF-")

    report = SweepReport()
    delete_orphans(sessions, storage, settings, report)

    # orphan highlight.pdf (no row), and folders of failed / expired checks: deleted
    for cid in (no_row, expired, failed):
        assert not planted[cid][1].exists(), cid
    # uploads of no row / done / expired / failed rows: deleted; of a queued row: kept
    for cid in (no_row, done, expired, failed):
        assert not planted[cid][0].exists(), cid
    assert planted[queued][0].exists()
    # result folder of a done, unexpired check: kept
    assert (planted[done][1] / HIGHLIGHT).exists()
    # newer than orphan_after: untouched, row or not
    assert all(p.exists() for p in recent) and part.exists()
    assert report.deleted_results >= 3 and report.deleted_uploads >= 4


def test_orphan_expiry_follows_the_database_clock(
    env: tuple[Settings, LocalStorage],
    sessions: sessionmaker[Session],
    client_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """expires_at is written by the database: comparing it with the app's clock deletes the
    results of an unexpired check when the app host's clock runs ahead."""
    settings, storage = env
    done = add_check(sessions, client_id, "done", expires_in=HOUR)
    _, folder = plant(storage, done, old=True)

    class AheadClock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> AheadClock:
            return cls.fromtimestamp(time.time() + 86400, tz)

    monkeypatch.setattr(sweeper, "datetime", AheadClock, raising=False)
    delete_orphans(sessions, storage, settings, SweepReport())
    assert (folder / HIGHLIGHT).exists()


def test_orphans_follow_orphan_after(
    env: tuple[Settings, LocalStorage], sessions: sessionmaker[Session]
) -> None:
    settings, storage = env
    upload, folder = plant(storage, new_check_id(), old=True)  # modified 2 h ago
    assert settings.sweeper.orphan_after == HOUR
    # seen from 1.5 h ago, they were 0.5 h old: kept
    delete_orphans(sessions, storage, settings, SweepReport(), now=time.time() - 1.5 * 3600)
    assert upload.exists() and folder.exists()
    delete_orphans(sessions, storage, settings, SweepReport())
    assert not upload.exists() and not folder.exists()


# --- a run overtaken by the sweeper -------------------------------------------------------------


def test_run_failed_meanwhile_writes_no_result(
    env: tuple[Settings, LocalStorage], sessions: sessionmaker[Session], client_id: int
) -> None:
    from plagcheck.service.corpus import load_retriever

    settings, storage = env
    check_id = add_check(sessions, client_id, "queued")
    upload = storage.upload_path(check_id)
    upload.parent.mkdir(parents=True, exist_ok=True)
    upload.write_bytes((INT_DIR / "check" / "check.pdf").read_bytes())

    def render_then_lose(report: object, submitted: Path, out: Path, _: Settings) -> None:
        (out / REPORT).write_bytes(b"%PDF-")
        (out / HIGHLIGHT).write_bytes(b"%PDF-")
        abort_check(sessions, storage, check_id, "stuck")  # the sweeper wins the race

    event = run_check(
        check_id,
        sessions=sessions,
        retriever=load_retriever(settings),
        settings=settings,
        storage=storage,
        render=render_then_lose,
    )
    assert event is None
    assert row(sessions, check_id).status == "failed"
    with sessions() as session:
        assert session.get(CheckResult, check_id) is None
    assert [e.type for e in events_of(sessions, check_id)] == ["check.failed"]
    assert not upload.exists()
    assert not any(cid == check_id for cid, _ in storage.result_dirs())


# --- one failing step does not hide the others ---------------------------------------------------


def test_stuck_webhook_is_sent_even_when_a_later_step_fails(
    env: tuple[Settings, LocalStorage],
    sessions: sessionmaker[Session],
    client_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: webhooks of aborted checks used to be sent after every step, so a failing
    orphan scan (or Redis down in the requeue) left a failed check unannounced for good."""
    settings, storage = env
    stuck = add_check(sessions, client_id, "rendering", age=3 * HOUR, started_age=2 * HOUR)
    orphan_upload, _ = plant(storage, new_check_id(), old=True)

    def broken_gate(_: str) -> bool:
        raise ConnectionError("redis down")

    def broken_orphans(*_: object, **__: object) -> None:
        raise OSError("disk")

    monkeypatch.setattr(sweeper, "delete_orphans", broken_orphans)
    add_check(sessions, client_id, "queued", age=HOUR)  # gives requeue_lost work to fail on
    sent: list[tuple[str, str]] = []
    report = sweeper.sweep(
        sessions, storage, settings, lambda n, i: sent.append((n, i)), broken_gate, lambda: 0
    )

    (event,) = events_of(sessions, stuck)
    assert ("plagcheck.webhook", event.id) in sent
    assert report.errors == ["requeue_lost", "delete_orphans"]
    assert orphan_upload.exists()  # the broken step really did not run


def test_orphan_scan_survives_a_file_vanishing_mid_scan(
    env: tuple[Settings, LocalStorage],
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A check finishing deletes its upload at any moment, between listing and stat."""
    settings, storage = env
    orphan_upload, orphan_folder = plant(storage, new_check_id(), old=True)
    vanished = storage.upload_path(new_check_id())  # listed, gone before stat
    real_uploads = storage.uploads

    def uploads() -> Iterator[tuple[str, Path]]:
        yield vanished.stem, vanished
        yield from real_uploads()

    monkeypatch.setattr(storage, "uploads", uploads)
    delete_orphans(sessions, storage, settings, SweepReport())
    assert not orphan_upload.exists() and not orphan_folder.exists()


# --- an unexpected error inside the check ---------------------------------------------------


def test_unexpected_error_fails_internal_and_cleans_up(
    env: tuple[Settings, LocalStorage], sessions: sessionmaker[Session], client_id: int
) -> None:
    from plagcheck.service.corpus import load_retriever

    settings, storage = env
    check_id = add_check(sessions, client_id, "queued")
    upload = storage.upload_path(check_id)
    upload.parent.mkdir(parents=True, exist_ok=True)
    upload.write_bytes((INT_DIR / "check" / "check.pdf").read_bytes())

    def render_fails(report: object, submitted: Path, out: Path, _: Settings) -> None:
        (out / REPORT).write_bytes(b"%PDF-")
        raise RuntimeError("renderer crashed")

    event = run_check(
        check_id,
        sessions=sessions,
        retriever=load_retriever(settings),
        settings=settings,
        storage=storage,
        render=render_fails,
    )
    failed = row(sessions, check_id)
    assert (failed.status, failed.error_code, failed.error_detail) == ("failed", "INTERNAL", None)
    (only,) = events_of(sessions, check_id)
    assert only.id == event and only.payload["error_code"] == "INTERNAL"
    assert not upload.exists()
    assert not any(cid == check_id for cid, _ in storage.result_dirs())
