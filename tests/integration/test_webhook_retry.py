"""PLAN M4 T6 on the integration stack (make test-int): webhook retries for real, with the short
schedule of compose.int.yml (retries after 2 s then 3 s, outbox poll every 1 s, timeout 2 s)
and the receiver's failure modes (receiver.py).

- the receiver answers 500 twice, then 200: it gets the event three times, same bytes and
  event_id, each signed; attempts = 3; each gap is at least its step and late by at most a poll;
- the receiver always fails: given_up_at is set after 1 + len(steps) attempts, then nothing;
- the receiver answers slower than the timeout: the attempt fails and is retried;
- an event whose job was never sent is delivered by the poll.

Gaps are measured on the receiver's clock; the schedule runs on the database's (same host).
"""

from __future__ import annotations

import base64
import json
import time
import uuid
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from plagcheck.service.db.models import OutboxEvent
from plagcheck.service.db.repositories import create_client
from plagcheck.service.db.session import make_sessionmaker
from plagcheck.service.ids import new_event_id
from tests.integration.test_check_flow import RECEIVER, SUBMISSION, settings, submit
from tests.support.signature import verify

pytestmark = pytest.mark.integration

COMPOSE_INT = Path(__file__).with_name("compose.int.yml")
STEPS = (2.0, 3.0)  # PLAGCHECK_WEBHOOK__RETRY_BACKOFF_S of compose.int.yml
POLL_S = 1.0  # PLAGCHECK_WEBHOOK__POLL_INTERVAL
TIMEOUT_S = 2.0  # PLAGCHECK_WEBHOOK__TIMEOUT_S
LATE_S = POLL_S + 2.0  # a poll, plus queueing and the attempt itself
DEADLINE_S = 90


@pytest.fixture(scope="module")
def db() -> Iterator[Engine]:
    if not SUBMISSION.is_file():
        pytest.skip("run through make test-int (it generates storage/int)")
    engine = create_engine(settings().infra.database_url.get_secret_value())
    try:
        yield engine
    finally:
        engine.dispose()


def test_the_short_schedule_is_the_one_of_the_stack() -> None:
    text = COMPOSE_INT.read_text(encoding="utf-8")
    assert 'PLAGCHECK_WEBHOOK__RETRY_BACKOFF_S: "[2,3]"' in text
    assert text.count("PLAGCHECK_WEBHOOK__POLL_INTERVAL: PT1S") == 2  # worker-io and beat
    assert 'PLAGCHECK_WEBHOOK__TIMEOUT_S: "2"' in text


def new_client(db: Engine, mode: str) -> tuple[int, str, str, str]:
    """(client id, API key, webhook secret, receiver path) of a client whose receiver answers
    ``mode``."""
    name = f"wr-{uuid.uuid4().hex[:8]}"
    path = f"/hook/{mode}/{name}"
    with make_sessionmaker(db).begin() as session:
        client = create_client(session, name, webhook_url=f"http://receiver:8080{path}")
        assert client.webhook_secret is not None
        return client.id, client.api_key, client.webhook_secret, path


def requests_to(path: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = httpx.get(f"{RECEIVER}/events", timeout=5).json()
    return [e for e in events if e["path"] == path]


def wait_for(path: str, count: int) -> list[dict[str, Any]]:
    deadline = time.monotonic() + DEADLINE_S
    while time.monotonic() < deadline:
        got = requests_to(path)
        if len(got) >= count:
            return got
        time.sleep(0.3)
    pytest.fail(f"{len(requests_to(path))} of {count} requests within {DEADLINE_S} s")


def outbox_row(db: Engine, event_id: str) -> OutboxEvent:
    with Session(db) as session:
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        session.expunge(event)
        return event


def wait_settled(db: Engine, event_id: str) -> OutboxEvent:
    deadline = time.monotonic() + DEADLINE_S
    while time.monotonic() < deadline:
        event = outbox_row(db, event_id)
        if event.delivered_at is not None or event.given_up_at is not None:
            return event
        time.sleep(0.3)
    pytest.fail(f"event not delivered nor given up within {DEADLINE_S} s")


def insert_event(db: Engine, client_id: int) -> str:
    """An outbox event written without sending its job: only the poll can deliver it."""
    event_id = new_event_id()
    payload = {"event_id": event_id, "type": "check.failed", "check_id": f"chk_{event_id[4:]}"}
    with make_sessionmaker(db).begin() as session:
        session.add(
            OutboxEvent(id=event_id, client_id=client_id, type="check.failed", payload=payload)
        )
    return event_id


def same_event(requests: list[dict[str, Any]], secret: str) -> str:
    """The one event_id of ``requests``: same raw bytes each time, each signature valid."""
    bodies = {base64.b64decode(r["body"]) for r in requests}
    assert len(bodies) == 1
    for r in requests:
        headers = {k.lower(): v for k, v in r["headers"].items()}
        assert verify(secret, headers["x-timestamp"], headers["x-signature"], next(iter(bodies)))
    event_id: str = json.loads(bodies.pop())["event_id"]
    return event_id


def gaps(requests: list[dict[str, Any]]) -> list[float]:
    times = [float(r["time"]) for r in requests]
    return [b - a for a, b in pairwise(times)]


def test_receiver_failing_twice_gets_the_event_on_the_third_attempt(db: Engine) -> None:
    """End to end: a real check, its check.completed refused twice."""
    _, key, secret, path = new_client(db, "fail-2")
    response = submit(key, f"req-{uuid.uuid4().hex}")
    assert response.status_code == 202, response.text

    requests = wait_for(path, 3)
    assert [r["status"] for r in requests] == [500, 500, 200]
    event_id = same_event(requests, secret)
    assert (
        json.loads(base64.b64decode(requests[0]["body"]))["check_id"] == response.json()["check_id"]
    )
    for gap, step in zip(gaps(requests), STEPS, strict=True):
        assert step <= gap <= step + LATE_S, (gaps(requests), STEPS)

    event = wait_settled(db, event_id)
    assert (event.attempts, event.given_up_at, event.last_error) == (3, None, "HTTP 500")
    assert event.delivered_at is not None
    time.sleep(max(STEPS) + LATE_S)
    assert len(requests_to(path)) == 3  # delivered: never sent again


def test_receiver_always_failing_is_given_up(db: Engine) -> None:
    client_id, _, secret, path = new_client(db, "fail-always")
    event_id = insert_event(db, client_id)

    event = wait_settled(db, event_id)
    assert event.given_up_at is not None and event.delivered_at is None
    assert (event.attempts, event.last_error) == (1 + len(STEPS), "HTTP 500")
    requests = requests_to(path)
    assert [r["status"] for r in requests] == [500] * (1 + len(STEPS))
    assert same_event(requests, secret) == event_id
    for gap, step in zip(gaps(requests), STEPS, strict=True):
        assert step <= gap <= step + LATE_S, (gaps(requests), STEPS)
    time.sleep(max(STEPS) + LATE_S)
    assert len(requests_to(path)) == 1 + len(STEPS)  # given up: never sent again


def test_receiver_slower_than_the_timeout_is_retried(db: Engine) -> None:
    client_id, _, secret, path = new_client(db, "slow-1")
    event_id = insert_event(db, client_id)

    event = wait_settled(db, event_id)
    assert event.delivered_at is not None
    assert (event.attempts, event.last_error) == (2, "ReadTimeout")
    requests = requests_to(path)
    assert len(requests) == 2
    assert same_event(requests, secret) == event_id
    # The first attempt gave up after the timeout; the step counts from then.
    (gap,) = gaps(requests)
    assert TIMEOUT_S + STEPS[0] <= gap <= TIMEOUT_S + STEPS[0] + LATE_S, gap
