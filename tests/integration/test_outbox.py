"""PLAN M4 T6 in process, against a database of its own (make test-int): one delivery attempt
(``outbox.attempt``) and the poll (``outbox.dispatch_due``), with a fake HTTP post.

Rows are backdated instead of waiting: the defaults of config.py (1m 5m 30m 2h 6h 24h) are the
schedule tested here; the stack test (test_webhook_retry.py) runs a short one for real.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from plagcheck.config import Settings
from plagcheck.service.db.models import OutboxEvent
from plagcheck.service.db.repositories import create_client
from plagcheck.service.db.session import make_sessionmaker
from plagcheck.service.ids import new_event_id
from plagcheck.service.outbox import Outcome, attempt, dispatch_due
from plagcheck.service.webhook import Delivery, body_bytes

pytestmark = pytest.mark.integration

SETTINGS = Settings(_env_file=None)
BACKOFF = SETTINGS.webhook.retry_backoff_s
BATCH = SETTINGS.webhook.poll_batch


def no_release(key: str) -> None:
    raise AssertionError(f"released {key}")


class SetNxGate:
    """The Redis gate in memory: a key goes through once until released."""

    def __init__(self) -> None:
        self.held: set[str] = set()

    def __call__(self, key: str) -> bool:
        if key in self.held:
            return False
        self.held.add(key)
        return True

    def release(self, key: str) -> None:
        self.held.discard(key)


class FakePost:
    """Answers from a script (True = 2xx), records what was posted."""

    def __init__(self, *answers: bool) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, bytes, int, float]] = []

    def __call__(self, url: str, secret: str, body: bytes, ts: int, timeout: float) -> Delivery:
        self.calls.append((url, body, ts, timeout))
        ok = self.answers.pop(0) if self.answers else False
        return Delivery(ok, None if ok else "HTTP 500")


@pytest.fixture
def sessions(own_database_url: str) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(own_database_url)
    try:
        yield make_sessionmaker(engine)
    finally:
        engine.dispose()


@pytest.fixture
def client_id(sessions: sessionmaker[Session]) -> int:
    with sessions.begin() as session:
        return create_client(session, f"ob-{uuid.uuid4().hex[:8]}", webhook_url="http://r/h").id


def add_event(
    sessions: sessionmaker[Session], client_id: int, *, due_in: timedelta = timedelta(0)
) -> str:
    event_id = new_event_id()
    payload = {"event_id": event_id, "type": "check.completed", "check_id": "chk_x"}
    with sessions.begin() as session:
        session.add(
            OutboxEvent(
                id=event_id,
                client_id=client_id,
                type="check.completed",
                payload=payload,
                next_attempt_at=func.now() + due_in,
            )
        )
    return event_id


def row(sessions: sessionmaker[Session], event_id: str) -> OutboxEvent:
    with sessions() as session:
        event = session.get(OutboxEvent, event_id)
        assert event is not None
        session.expunge(event)
        return event


def wait_left(sessions: sessionmaker[Session], event_id: str) -> float:
    """Seconds until the event is due, by the database clock."""
    with sessions() as session:
        due, now = session.execute(
            select(OutboxEvent.next_attempt_at, func.clock_timestamp()).where(
                OutboxEvent.id == event_id
            )
        ).one()
    return float((due - now).total_seconds())


def make_due(sessions: sessionmaker[Session], event_id: str) -> None:
    with sessions.begin() as session:
        session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .values(next_attempt_at=func.now() - timedelta(seconds=1))
        )


def test_two_failures_then_success_take_three_attempts_on_schedule(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    event_id = add_event(sessions, client_id)
    post = FakePost(False, False, True)

    assert attempt(sessions, event_id, SETTINGS, post) is Outcome.RETRY
    assert BACKOFF[0] - 2 < wait_left(sessions, event_id) <= BACKOFF[0]
    # Not due yet: no post, nothing counted.
    assert attempt(sessions, event_id, SETTINGS, post) is Outcome.SKIPPED
    assert len(post.calls) == 1 and row(sessions, event_id).attempts == 1

    make_due(sessions, event_id)
    assert attempt(sessions, event_id, SETTINGS, post) is Outcome.RETRY
    assert BACKOFF[1] - 2 < wait_left(sessions, event_id) <= BACKOFF[1]
    assert row(sessions, event_id).last_error == "HTTP 500"

    make_due(sessions, event_id)
    assert attempt(sessions, event_id, SETTINGS, post) is Outcome.DELIVERED
    event = row(sessions, event_id)
    assert (event.attempts, event.given_up_at) == (3, None)
    assert event.delivered_at is not None

    # Same event, same bytes every time; only the timestamp (and signature) may change.
    bodies = {body for _, body, _, _ in post.calls}
    assert bodies == {body_bytes(event.payload)}
    assert all(timeout == SETTINGS.webhook.timeout_s for *_, timeout in post.calls)
    make_due(sessions, event_id)
    assert attempt(sessions, event_id, SETTINGS, post) is Outcome.SKIPPED
    assert len(post.calls) == 3


def test_always_failing_receiver_is_given_up_after_the_last_step(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    event_id = add_event(sessions, client_id)
    post = FakePost()
    outcomes = []
    for _ in range(len(BACKOFF) + 1):
        outcomes.append(attempt(sessions, event_id, SETTINGS, post))
        make_due(sessions, event_id)
    assert outcomes == [Outcome.RETRY] * len(BACKOFF) + [Outcome.GIVEN_UP]
    event = row(sessions, event_id)
    assert event.attempts == len(BACKOFF) + 1 == 7
    assert event.given_up_at is not None and event.delivered_at is None
    assert attempt(sessions, event_id, SETTINGS, post) is Outcome.SKIPPED
    assert len(post.calls) == 7


def test_given_up_after_one_step_when_configured(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    short = Settings(_env_file=None, webhook={"retry_backoff_s": [1]})  # type: ignore[arg-type]
    event_id = add_event(sessions, client_id)
    post = FakePost()
    assert attempt(sessions, event_id, short, post) is Outcome.RETRY
    make_due(sessions, event_id)
    assert attempt(sessions, event_id, short, post) is Outcome.GIVEN_UP
    assert row(sessions, event_id).attempts == 2


def test_first_attempt_goes_even_when_written_with_a_clock_ahead(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    """next_attempt_at of a new event is the worker's clock: a worker ahead of the database
    must not hold back the first attempt."""
    event_id = add_event(sessions, client_id, due_in=timedelta(seconds=30))
    assert attempt(sessions, event_id, SETTINGS, FakePost(True)) is Outcome.DELIVERED


def test_two_jobs_of_one_event_post_once(sessions: sessionmaker[Session], client_id: int) -> None:
    event_id = add_event(sessions, client_id)
    inside, release = threading.Event(), threading.Event()
    calls = []

    def slow_post(url: str, secret: str, body: bytes, ts: int, timeout: float) -> Delivery:
        calls.append(body)
        inside.set()
        release.wait(10)
        return Delivery(True, None)

    first: list[Outcome] = []
    worker = threading.Thread(
        target=lambda: first.append(attempt(sessions, event_id, SETTINGS, slow_post))
    )
    worker.start()
    assert inside.wait(10)
    # The row is locked by the first job: the second one skips it at once, without waiting.
    assert attempt(sessions, event_id, SETTINGS, slow_post) is Outcome.SKIPPED
    release.set()
    worker.join(10)
    assert first == [Outcome.DELIVERED]
    assert len(calls) == 1
    assert attempt(sessions, event_id, SETTINGS, slow_post) is Outcome.SKIPPED


def test_an_attempt_that_dies_is_not_counted(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    """At least once: a worker dying mid-call rolls back; the event stays due."""
    event_id = add_event(sessions, client_id)

    def dying(url: str, secret: str, body: bytes, ts: int, timeout: float) -> Delivery:
        raise RuntimeError("worker lost")

    with pytest.raises(RuntimeError):
        attempt(sessions, event_id, SETTINGS, dying)
    event = row(sessions, event_id)
    assert (event.attempts, event.delivered_at, event.given_up_at) == (0, None, None)
    sent: list[str] = []
    assert dispatch_due(sessions, sent.append, lambda key: True, no_release, BATCH) == [event_id]
    assert attempt(sessions, event_id, SETTINGS, FakePost(True)) is Outcome.DELIVERED


def test_client_without_webhook_url_is_given_up_at_once(
    sessions: sessionmaker[Session],
) -> None:
    with sessions.begin() as session:
        bare = create_client(session, f"ob-{uuid.uuid4().hex[:8]}").id
    event_id = add_event(sessions, bare)
    post = FakePost(True)
    assert attempt(sessions, event_id, SETTINGS, post) is Outcome.GIVEN_UP
    event = row(sessions, event_id)
    assert (event.attempts, event.last_error) == (1, "NO_WEBHOOK_URL")
    assert post.calls == []


def test_poll_sends_due_pending_events_only_through_the_gate(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    due = add_event(sessions, client_id, due_in=-timedelta(seconds=5))
    later = add_event(sessions, client_id, due_in=timedelta(minutes=1))
    delivered = add_event(sessions, client_id, due_in=-timedelta(seconds=5))
    given_up = add_event(sessions, client_id, due_in=-timedelta(seconds=5))
    retried = add_event(sessions, client_id, due_in=-timedelta(seconds=9))
    with sessions.begin() as session:
        now = datetime.now(UTC)
        session.execute(
            update(OutboxEvent).where(OutboxEvent.id == delivered).values(delivered_at=now)
        )
        session.execute(
            update(OutboxEvent).where(OutboxEvent.id == given_up).values(given_up_at=now)
        )
        session.execute(update(OutboxEvent).where(OutboxEvent.id == retried).values(attempts=2))

    keys: list[str] = []
    sent: list[str] = []

    def gate(key: str) -> bool:
        keys.append(key)
        return key not in keys[:-1]  # once per key, like SET NX

    assert dispatch_due(sessions, sent.append, gate, no_release, BATCH) == [
        retried,
        due,
    ]  # oldest first
    assert keys == [f"{retried}:2", f"{due}:0"]
    assert later not in sent
    # Same attempts again: held back by the gate.
    assert dispatch_due(sessions, sent.append, gate, no_release, BATCH) == []
    assert sent == [retried, due]


def test_a_failed_send_does_not_stop_the_poll_and_is_sent_again_next_poll(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    first = add_event(sessions, client_id, due_in=-timedelta(seconds=9))
    second = add_event(sessions, client_id, due_in=-timedelta(seconds=6))
    third = add_event(sessions, client_id, due_in=-timedelta(seconds=3))
    gate = SetNxGate()
    sent: list[str] = []
    broken = {first}

    def send(event_id: str) -> None:
        if event_id in broken:
            broken.discard(event_id)
            raise ConnectionError("broker down")
        sent.append(event_id)

    assert dispatch_due(sessions, send, gate, gate.release, BATCH) == [second, third]
    assert gate.held == {f"{second}:0", f"{third}:0"}  # the failed attempt's key was released
    assert dispatch_due(sessions, send, gate, gate.release, BATCH) == [first]
    assert sent == [second, third, first]


def test_one_poll_reads_at_most_a_batch_oldest_first(
    sessions: sessionmaker[Session], client_id: int
) -> None:
    newest = add_event(sessions, client_id, due_in=-timedelta(seconds=3))
    oldest = add_event(sessions, client_id, due_in=-timedelta(seconds=9))
    middle = add_event(sessions, client_id, due_in=-timedelta(seconds=6))
    gate = SetNxGate()
    sent: list[str] = []
    assert dispatch_due(sessions, sent.append, gate, gate.release, 2) == [oldest, middle]
    for event_id in sent:  # their jobs ran: no longer due
        assert attempt(sessions, event_id, SETTINGS, FakePost(True)) is Outcome.DELIVERED
    assert dispatch_due(sessions, sent.append, gate, gate.release, 2) == [newest]
