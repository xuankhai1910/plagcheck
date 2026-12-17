"""Webhook outbox delivery (PLAN M4 T6, contract D7): timeout, retry schedule, give up after the
last step, at least once.

One attempt (``attempt``, task ``plagcheck.webhook``) locks the event row (``FOR UPDATE SKIP
LOCKED``) for the whole HTTP call, so two jobs of one event never post at once; it posts only a
pending event that is due (``next_attempt_at <= now()`` of the database) or not tried yet. The
first attempt's job is sent right after the commit that wrote the event; a failed attempt sets
``next_attempt_at`` = the database's clock at the end of the attempt + ``retry_backoff_s[n-1]``
(n = attempts so far), or ``given_up_at`` after the last step: 1 + len(retry_backoff_s) attempts
in all. The body is ``body_bytes(payload)`` every time (same ``event_id``, same bytes); only
``X-Timestamp`` and the signature change.

The poll (``dispatch_due``, task ``plagcheck.outbox``, beat every ``webhook.poll_interval``)
sends the job of each due event, at most once per attempt per ``webhook.redispatch_after``:
retries, and first attempts whose job was lost. Two jobs of one attempt are harmless. One poll
reads at most ``webhook.poll_batch`` due events, oldest ``next_attempt_at`` first; a send that
fails is logged, its gate key released (the next poll sends it again) and the loop goes on.

A worker dying mid-attempt rolls the transaction back: the attempt is not counted and the event
stays due (at least once). ``delivered_at`` / ``given_up_at`` keep the worker's clock, as before
T6 (PLAN T7 proposal: one clock). Logs carry ids, attempt numbers and error codes only.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import structlog
from sqlalchemy import DateTime, func, or_, select

from plagcheck.config import Settings
from plagcheck.service.checks import Sessions
from plagcheck.service.db.models import ApiClient, OutboxEvent
from plagcheck.service.webhook import Delivery, body_bytes, deliver

log = structlog.get_logger(__name__)

Post = Callable[[str, str, bytes, int, float], Delivery]  # url, secret, body, timestamp, timeout
Send = Callable[[str], None]  # event id -> enqueue its webhook job
Gate = Callable[[str], bool]  # "<event id>:<attempts>" -> may its job be sent now
Release = Callable[[str], None]  # forget a gate key: the next poll may send it again

PENDING = (OutboxEvent.delivered_at.is_(None), OutboxEvent.given_up_at.is_(None))


class Outcome(StrEnum):
    SKIPPED = "skipped"  # gone, delivered, given up, not due, or another job holds it
    DELIVERED = "delivered"
    RETRY = "retry"
    GIVEN_UP = "given_up"


def next_delay(attempts: int, backoff: Sequence[int]) -> int | None:
    """Seconds before the next attempt once ``attempts`` (>= 1) have failed; None: give up."""
    if attempts < 1:
        raise ValueError("attempts must be >= 1")
    return backoff[attempts - 1] if attempts <= len(backoff) else None


def attempt(
    sessions: Sessions,
    event_id: str,
    settings: Settings,
    post: Post = deliver,
    clock: Callable[[], float] = time.time,
) -> Outcome:
    with sessions() as session, session.begin():
        event = session.execute(
            select(OutboxEvent)
            .where(
                OutboxEvent.id == event_id,
                *PENDING,
                or_(OutboxEvent.attempts == 0, OutboxEvent.next_attempt_at <= func.now()),
            )
            .with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if event is None:
            return Outcome.SKIPPED
        event.attempts += 1
        client = session.get(ApiClient, event.client_id)
        if client is None or not client.webhook_url or not client.webhook_secret:
            event.given_up_at, event.last_error = datetime.now(UTC), "NO_WEBHOOK_URL"
            log.info(
                "webhook_given_up",
                event_id=event_id,
                attempt=event.attempts,
                error=event.last_error,
            )
            return Outcome.GIVEN_UP
        result = post(
            client.webhook_url,
            client.webhook_secret,
            body_bytes(event.payload),
            int(clock()),
            settings.webhook.timeout_s,
        )
        log.info(
            "webhook_attempt",
            event_id=event_id,
            attempt=event.attempts,
            ok=result.ok,
            error=result.error,
        )
        if result.ok:
            event.delivered_at = datetime.now(UTC)
            return Outcome.DELIVERED
        event.last_error = result.error
        delay = next_delay(event.attempts, settings.webhook.retry_backoff_s)
        if delay is None:
            event.given_up_at = datetime.now(UTC)
            log.warning(
                "webhook_given_up", event_id=event_id, attempt=event.attempts, error=result.error
            )
            return Outcome.GIVEN_UP
        # clock_timestamp(): the database's time now, after the call (now() is the transaction's
        # start); the poll compares with the same clock.
        event.next_attempt_at = func.clock_timestamp(type_=DateTime(timezone=True)) + timedelta(
            seconds=delay
        )
        return Outcome.RETRY


def dispatch_due(
    sessions: Sessions, send: Send, gate: Gate, release: Release, batch: int
) -> list[str]:
    """Send the job of the ``batch`` oldest due events, each when the gate lets its attempt
    through. A failed send does not stop the others: its key is released and it is logged."""
    with sessions() as session:
        due = session.execute(
            select(OutboxEvent.id, OutboxEvent.attempts)
            .where(*PENDING, OutboxEvent.next_attempt_at <= func.now())
            .order_by(OutboxEvent.next_attempt_at, OutboxEvent.id)
            .limit(batch)
        ).all()
    sent = []
    failed = 0
    for event_id, attempts in due:
        key = f"{event_id}:{attempts}"
        if not gate(key):
            continue
        try:
            send(event_id)
        except Exception as exc:
            failed += 1
            log.warning("outbox_send_failed", event_id=event_id, error=type(exc).__name__)
            try:
                release(key)
            except Exception as rexc:  # the key expires after redispatch_after
                log.warning("outbox_release_failed", event_id=event_id, error=type(rexc).__name__)
            continue
        sent.append(event_id)
    if sent or failed:
        log.info("outbox_dispatched", events=len(sent), failed=failed, due=len(due))
    return sent
