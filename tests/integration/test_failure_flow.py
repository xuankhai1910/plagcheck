"""PLAN M4 T5, T6b on the integration stack (make test-int): api, worker, worker-io, beat,
postgres, redis and the webhook receiver of compose.int.yml.

- Error branch (D4): SCANNED_PDF, UNREADABLE_TEXT, CORRUPT_PDF -> ``failed`` + error_detail of
  the contract + a signed ``check.failed``; no text of the submission in error_detail or logs.
- A child killed with SIGKILL in the middle of a check (what the OOM killer sends) -> the check
  fails INTERNAL at once, its upload is deleted; it never stays processing.
- A check over its hard time limit (real Celery limit, not a raised exception) -> the pool kills
  the child, the check fails INTERNAL with reason time_limit, one check.failed, upload deleted.
- Children are replaced by memory (compose.int.yml sets a 1 KiB limit and no task-count limit).
- The sweeper, sent by beat every 3 s: a queued check without a job runs to the end; a check
  stuck in rendering fails INTERNAL with its files deleted; an orphan highlight.pdf is deleted,
  the folder of a done check and a recent orphan are kept.
- worker-io (T6b): webhooks and the sweep go on while two long checks hold the whole `check`
  pool; with `worker` stopped, a stuck check is still failed and announced.
"""

from __future__ import annotations

import base64
import json
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session

from plagcheck.service.checks import PROCESSING
from plagcheck.service.db.models import Check
from plagcheck.service.db.repositories import client_by_key
from plagcheck.service.idempotency import params_sha256
from plagcheck.service.ids import new_check_id
from tests.integration.test_check_flow import (
    API,
    INT_DIR,
    PROJECT,
    SUBMISSION,
    Client,
    client,
    docker,
    leaks,
    received,
    settings,
)
from tests.support.contract import errors
from tests.support.signature import verify

pytestmark = pytest.mark.integration

__all__ = ["client"]  # the fixture, shared with test_check_flow

FIXTURES = INT_DIR / "fixtures"
LONG = INT_DIR / "check" / "long.pdf"
STORAGE = "/var/lib/plagcheck"
DEADLINE_S = 60
APP = "plagcheck.service.worker.app"


@pytest.fixture(scope="module")
def db() -> Iterator[Engine]:
    engine = create_engine(settings().infra.database_url.get_secret_value())
    try:
        yield engine
    finally:
        engine.dispose()


def submit_file(key: str, path: Path, name: str = "bài.pdf") -> str:
    with path.open("rb") as f:
        response = httpx.post(
            f"{API}/v1/checks",
            headers={"X-API-Key": key},
            data={"request_id": f"t5-{uuid.uuid4().hex}"},
            files={"file": (name, f, "application/pdf")},
            timeout=30,
        )
    assert response.status_code == 202, response.text
    check_id: str = response.json()["check_id"]
    return check_id


def wait(what: str, probe: Callable[[], Any], deadline_s: float = DEADLINE_S) -> Any:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        found = probe()
        if found:
            return found
        time.sleep(0.3)
    pytest.fail(f"{what}: not within {deadline_s} s")


def event_for(client: Client, check_id: str) -> dict[str, Any] | None:
    """The webhook of ``check_id`` received by the receiver, signature verified."""
    for event in received(client.hook_path):
        raw = base64.b64decode(event["body"])
        payload: dict[str, Any] = json.loads(raw)
        if payload["check_id"] == check_id:
            headers = {k.lower(): v for k, v in event["headers"].items()}
            assert verify(client.secret, headers["x-timestamp"], headers["x-signature"], raw)
            return payload
    return None


def row(db: Engine, check_id: str) -> Check:
    with Session(db) as session:
        found = session.get(Check, check_id)
        assert found is not None
        return found


def exec_worker(*args: str, stdin: bytes | None = None, service: str = "worker") -> str:
    out = subprocess.run(
        ["docker", "compose", "-p", PROJECT, "exec", "-T", service, *args],
        input=stdin,
        capture_output=True,
        check=True,
    )
    return out.stdout.decode("utf-8", errors="replace")


def exists(path: str, service: str = "worker") -> bool:
    out = exec_worker("sh", "-c", f"test -e {path} && echo yes || echo no", service=service)
    return out.strip() == "yes"


def celery_json(method: str) -> Any:
    """The reply of `worker` alone to ``celery inspect <method>``: both workers answer a
    broadcast. The container's shell expands $HOSTNAME."""
    command = f"celery -A {APP} inspect {method} -d celery@$HOSTNAME -j -t 10"
    out = exec_worker("sh", "-c", command)
    replies: dict[str, Any] = json.loads(out[out.index("{") :])
    assert len(replies) == 1, f"expected the reply of one worker, got {sorted(replies)}"
    return next(iter(replies.values()))


# --- error branch (D4) ---------------------------------------------------------------------------


def corrupt_pdf(tmp_path: Path) -> Path:
    whole = SUBMISSION.read_bytes()
    path = tmp_path / "corrupt.pdf"
    path.write_bytes(whole[: len(whole) // 2])  # %PDF- header, no xref / trailer
    return path


@pytest.mark.parametrize(
    ("source", "code", "detail_keys", "reason"),
    [
        (
            "scanned",
            "SCANNED_PDF",
            {"reason", "pages", "scan_like_pages", "pages_without_text"},
            "image_pages",
        ),
        (
            "ascii_garbage",
            "UNREADABLE_TEXT",
            {"reason", "branch", "ratios"},
            "not_vietnamese_or_english",
        ),
        ("corrupt", "CORRUPT_PDF", None, None),
    ],
)
def test_worker_errors_fail_with_the_contract_detail(
    client: Client,
    db: Engine,
    tmp_path: Path,
    source: str,
    code: str,
    detail_keys: set[str] | None,
    reason: str | None,
) -> None:
    path = corrupt_pdf(tmp_path) if source == "corrupt" else FIXTURES / f"{source}.pdf"
    check_id = submit_file(client.key, path)
    payload = wait("check.failed", lambda: event_for(client, check_id))
    assert payload["type"] == "check.failed" and payload["error_code"] == code
    detail = payload["error_detail"]
    if detail_keys is None:
        assert detail is None
    else:
        assert set(detail) == detail_keys and detail["reason"] == reason
    failed = row(db, check_id)
    assert (failed.status, failed.error_code, failed.error_detail) == ("failed", code, detail)
    assert failed.finished_at is not None
    status = httpx.get(f"{API}/v1/checks/{check_id}", headers={"X-API-Key": client.key}).json()
    assert errors("Check", status) == []  # T4: error_detail as the contract's oneOf
    assert (status["error_code"], status["error_detail"]) == (code, detail)
    result = httpx.get(f"{API}/v1/checks/{check_id}/result", headers={"X-API-Key": client.key})
    assert (result.status_code, result.json()["error_code"]) == (409, "CHECK_FAILED")
    assert not exists(f"{STORAGE}/uploads/{check_id}.pdf")
    logs = docker("logs", "--no-color", "api", "worker", "worker-io")
    assert check_id in logs and leaks(logs) == [] and leaks(json.dumps(detail)) == []


# --- a child killed mid-check (OOM killer: SIGKILL) ----------------------------------------------


def running_pid(check_id: str) -> int | None:
    for task in celery_json("active"):
        if task["name"] == "plagcheck.check" and task["args"] == [check_id]:
            return int(task["worker_pid"])
    return None


def test_child_killed_mid_check_fails_internal_at_once(client: Client, db: Engine) -> None:
    check_id = submit_file(client.key, LONG)
    wait("processing", lambda: row(db, check_id).status in ("extracting", "matching"))
    pid = wait("worker pid", lambda: running_pid(check_id), 30)
    # rendering runs in the same child: any processing state is mid-check
    assert row(db, check_id).status in PROCESSING, "the check ended too soon"
    killed_at = time.monotonic()
    exec_worker("sh", "-c", f"kill -9 {pid}")  # SIGKILL, as the OOM killer sends

    payload = wait("check.failed", lambda: event_for(client, check_id), 30)
    assert payload["error_code"] == "INTERNAL" and payload["error_detail"] is None
    # by the worker-lost handler, not the sweeper (stuck threshold: 20 min)
    assert time.monotonic() - killed_at < 30
    failed = row(db, check_id)
    assert (failed.status, failed.error_code) == ("failed", "INTERNAL")
    assert not exists(f"{STORAGE}/uploads/{check_id}.pdf")
    assert "check_aborted" in docker("logs", "--no-color", "worker")
    # the pool replaced the child: the worker still answers and checks
    again = submit_file(client.key, SUBMISSION)
    done = wait("check.completed", lambda: event_for(client, again))
    assert done["type"] == "check.completed"


# --- the hard time limit ------------------------------------------------------------------------


def test_check_over_the_hard_time_limit_fails_internal(client: Client, db: Engine) -> None:
    """long.pdf takes ~80 s; its job carries a 3 s hard limit in the message (Celery's
    ``timelimit`` header wins over the task's worker.check_time_limit_s), so the stack keeps its
    configuration and no other test is affected. The pool kills the child (SIGKILL) and the
    main process gets task_failure with TimeLimitExceeded: findings/worker-ram.md section 6."""
    from plagcheck.service.worker.app import create_celery

    check_id = insert_row(db, client, "queued", age=timedelta(0), started_age=None)
    plant_upload(check_id, LONG)
    sent_at = time.monotonic()
    create_celery(settings()).send_task("plagcheck.check", args=[check_id], time_limit=3)

    payload = wait("check.failed", lambda: event_for(client, check_id), 30)
    assert payload["error_code"] == "INTERNAL" and payload["error_detail"] is None
    assert time.monotonic() - sent_at < 30  # by the handler, not the sweeper (20 min)
    failed = row(db, check_id)
    assert (failed.status, failed.error_code) == ("failed", "INTERNAL")
    assert failed.started_at is not None and failed.finished_at is not None
    # the pool's clock starts at accept, a little before claim sets started_at
    assert timedelta(seconds=2) < failed.finished_at - failed.started_at < timedelta(seconds=15)
    with Session(db) as session:
        events = session.execute(
            text("SELECT type FROM outbox_events WHERE payload->>'check_id' = :id"),
            {"id": check_id},
        ).scalars()
        assert list(events) == ["check.failed"]  # once, even if the pool also reports the kill
    assert not exists(f"{STORAGE}/uploads/{check_id}.pdf")
    assert exec_worker("sh", "-c", f"ls -d {STORAGE}/checks/*/{check_id} || true").strip() == ""
    logs = docker("logs", "--no-color", "worker")
    aborted = [line for line in logs.splitlines() if "check_aborted" in line and check_id in line]
    assert aborted and all("reason=time_limit" in line for line in aborted)
    assert "Hard time limit (3s) exceeded" in logs
    # the pool replaced the killed child
    again = submit_file(client.key, SUBMISSION)
    assert wait("check.completed", lambda: event_for(client, again))["type"] == "check.completed"


# --- children replaced by memory -----------------------------------------------------------------


def pool_pids() -> set[int]:
    return set(celery_json("stats")["pool"]["processes"])


def test_children_are_replaced_when_over_the_memory_limit(client: Client) -> None:
    stats = celery_json("stats")
    assert stats["pool"]["max-tasks-per-child"] == 1_000_000  # only memory can replace a child
    before = pool_pids()
    check_id = submit_file(client.key, SUBMISSION)
    wait("check.completed", lambda: event_for(client, check_id))
    after = wait("a replaced child", lambda: (p := pool_pids()) != before and p, 30)
    assert before - after  # a child that ran a task is gone


# --- the sweeper, sent by beat -------------------------------------------------------------------


def insert_row(
    db: Engine,
    client: Client,
    status: str,
    *,
    age: timedelta,
    started_age: timedelta | None,
    check_id: str | None = None,
) -> str:
    """Commit a check row. Its files go first: beat sweeps every 3 s, and a row committed before
    its upload can be swept (failed, files deleted) before the file lands."""
    check_id = check_id or new_check_id()
    with Session(db) as session, session.begin():
        found = client_by_key(session, client.key)
        assert found is not None
        session.add(
            Check(
                id=check_id,
                request_id=f"t5-{check_id}",
                client_id=found.id,
                status=status,
                sha256="0" * 64,
                params_sha256=params_sha256(),
                params={},
                file_name="bài.pdf",
            )
        )
        session.flush()
        session.execute(
            text(
                "UPDATE checks SET created_at = now() - :age,"
                " started_at = now() - CAST(:started AS interval) WHERE id = :id"
            ),
            {"age": age, "started": started_age, "id": check_id},
        )
    return check_id


def plant_upload(check_id: str, source: Path = SUBMISSION, service: str = "worker") -> None:
    command = f"cat > {STORAGE}/uploads/{check_id}.pdf"
    exec_worker("sh", "-c", command, stdin=source.read_bytes(), service=service)


def plant_result(check_id: str, day: str, *, old: bool, service: str = "worker") -> str:
    folder = f"{STORAGE}/checks/{day}/{check_id}"
    touch = f" && touch -d '2 hours ago' {folder}/highlight.pdf {folder}" if old else ""
    command = f"mkdir -p {folder} && printf %%PDF- > {folder}/highlight.pdf{touch}"
    exec_worker("sh", "-c", command, service=service)
    return folder


def plant_stuck(db: Engine, client: Client, service: str = "worker") -> tuple[str, str]:
    """A check stuck in rendering for 2 hours, with its upload and result folder; files are
    written through ``service``. Returns (check id, folder)."""
    check_id = new_check_id()
    plant_upload(check_id, service=service)
    folder = plant_result(check_id, "2026-01-02", old=False, service=service)
    insert_row(
        db,
        client,
        "rendering",
        age=timedelta(hours=3),
        started_age=timedelta(hours=2),
        check_id=check_id,
    )
    return check_id, folder


def test_sweeper_runs_a_queued_check_whose_job_was_lost(client: Client, db: Engine) -> None:
    check_id = new_check_id()
    plant_upload(check_id)
    insert_row(  # no job was ever sent
        db, client, "queued", age=timedelta(hours=1), started_age=None, check_id=check_id
    )
    payload = wait("check.completed", lambda: event_for(client, check_id))
    assert payload["type"] == "check.completed"
    assert row(db, check_id).status == "done"
    assert "check_requeued" in docker("logs", "--no-color", "worker-io")


def test_sweeper_fails_a_check_stuck_in_rendering(client: Client, db: Engine) -> None:
    check_id, folder = plant_stuck(db, client)
    payload = wait("check.failed", lambda: event_for(client, check_id))
    assert payload["error_code"] == "INTERNAL"
    failed = row(db, check_id)
    assert (failed.status, failed.error_code) == ("failed", "INTERNAL")
    assert not exists(f"{STORAGE}/uploads/{check_id}.pdf") and not exists(folder)


def test_sweeper_deletes_an_orphan_highlight_only(client: Client, db: Engine) -> None:
    done_id = submit_file(client.key, SUBMISSION)
    wait("check.completed", lambda: event_for(client, done_id))
    done_folder = exec_worker("sh", "-c", f"ls -d {STORAGE}/checks/*/{done_id}").strip()
    exec_worker("sh", "-c", f"touch -d '2 hours ago' {done_folder} {done_folder}/*")
    orphan = plant_result(new_check_id(), "2026-01-03", old=True)
    recent = plant_result(new_check_id(), "2026-01-03", old=False)

    wait("orphan deleted", lambda: not exists(f"{orphan}/highlight.pdf"), 30)
    time.sleep(4)  # one more sweep
    assert exists(f"{done_folder}/highlight.pdf") and exists(f"{done_folder}/report.pdf")
    assert exists(f"{recent}/highlight.pdf")
    exec_worker("rm", "-rf", recent)


# --- worker-io (T6b) -----------------------------------------------------------------------------

POOL = 2  # WORKER_CONCURRENCY of the stack: long checks that fill the `check` pool
HOLD_S = 45  # hard limit of those checks: the pool is never held longer, whatever happens
IO_DEADLINE_S = 20  # for worker-io to act; far below HOLD_S


def holding(check_ids: list[str]) -> set[str]:
    """Those of ``check_ids`` running in a child of `worker` now."""
    active = {task["args"][0] for task in celery_json("active") if task["args"]}
    return active & set(check_ids)


def clear_checks(db: Engine, check_ids: list[str]) -> None:
    """No job of ``check_ids`` left waiting, reserved or running, then no row nor file."""
    from plagcheck.service.worker.app import create_celery

    celery = create_celery(settings())

    def idle() -> bool:
        with celery.connection_for_write() as connection:
            connection.default_channel.queue_purge("check")
        for check_id in check_ids:
            if (pid := running_pid(check_id)) is not None:
                exec_worker("sh", "-c", f"kill -9 {pid} || true")
        if celery_json("active") or celery_json("reserved"):
            return False
        # a killed child's check is failed by the main process, a little after the kill
        with Session(db) as session:
            found = session.execute(select(Check.status).where(Check.id.in_(check_ids))).scalars()
            return all(status not in PROCESSING for status in found)

    try:
        wait("an idle check pool", idle, HOLD_S + 30)
    finally:
        with db.begin() as conn:
            ids = {"ids": check_ids}
            conn.execute(
                text("DELETE FROM outbox_events WHERE payload->>'check_id' = ANY(:ids)"), ids
            )
            conn.execute(text("DELETE FROM checks WHERE id = ANY(:ids)"), ids)
        for check_id in check_ids:
            exec_worker("rm", "-f", f"{STORAGE}/uploads/{check_id}.pdf")


def test_webhooks_and_sweep_go_on_while_long_checks_hold_the_pool(
    client: Client, db: Engine
) -> None:
    """Also PLAN T8's "own queue" criterion. Both effects need worker-io: the sweep fails the
    stuck check, and its webhook is delivered, while every child of `worker` is in a check."""
    from plagcheck.service.worker.app import create_celery

    assert celery_json("stats")["pool"]["max-concurrency"] == POOL
    long_ids = [new_check_id() for _ in range(POOL)]
    try:
        for check_id in long_ids:
            plant_upload(check_id, LONG)
            insert_row(db, client, "queued", age=timedelta(0), started_age=None, check_id=check_id)
            create_celery(settings()).send_task(
                "plagcheck.check", args=[check_id], time_limit=HOLD_S
            )
        wait("a full pool", lambda: holding(long_ids) == set(long_ids), 20)

        stuck, _ = plant_stuck(db, client)
        payload = wait("check.failed", lambda: event_for(client, stuck), IO_DEADLINE_S)
        assert (payload["type"], payload["error_code"]) == ("check.failed", "INTERNAL")
        assert row(db, stuck).status == "failed"
        # the pool was full all along: the same two checks are still running
        assert holding(long_ids) == set(long_ids)
    finally:
        clear_checks(db, long_ids)


def test_worker_io_fails_a_stuck_check_while_the_worker_is_down(client: Client, db: Engine) -> None:
    def state(field: str = "State") -> str:
        return docker("ps", "-a", "--format", f"{{{{.{field}}}}}", "worker").strip()

    docker("stop", "worker")
    try:
        assert state() == "exited"
        stuck, folder = plant_stuck(db, client, service="worker-io")
        payload = wait("check.failed", lambda: event_for(client, stuck), IO_DEADLINE_S)
        assert (payload["type"], payload["error_code"]) == ("check.failed", "INTERNAL")
        assert row(db, stuck).status == "failed"
        assert not exists(f"{STORAGE}/uploads/{stuck}.pdf", service="worker-io")
        assert not exists(folder, service="worker-io")
        assert state() == "exited"
    finally:
        # start, not up: up without the overlay would recreate the container
        docker("start", "worker")
        wait("a healthy worker", lambda: state("Health") == "healthy", 120)
    again = submit_file(client.key, SUBMISSION)
    assert wait("check.completed", lambda: event_for(client, again))["type"] == "check.completed"


def test_worker_io_does_not_load_the_corpus() -> None:
    logs = docker("logs", "--no-color", "worker-io")
    assert "corpus_not_needed" in logs and "corpus_loaded" not in logs
    assert "corpus_loaded" in docker("logs", "--no-color", "worker")
