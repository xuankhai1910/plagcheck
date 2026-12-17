"""PLAN M4 T6: the retry schedule of the webhook outbox (D7), from config."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from plagcheck.config import Settings
from plagcheck.service.outbox import next_delay
from plagcheck.service.worker.app import create_celery


def test_each_failed_attempt_waits_its_step_then_gives_up() -> None:
    backoff = Settings(_env_file=None).webhook.retry_backoff_s
    assert backoff == (60, 300, 1800, 7200, 21600, 86400)
    assert [next_delay(n, backoff) for n in range(1, len(backoff) + 2)] == [*backoff, None]


def test_one_step_means_two_attempts() -> None:
    assert next_delay(1, (5,)) == 5
    assert next_delay(2, (5,)) is None


def test_no_attempt_yet_has_no_delay() -> None:
    with pytest.raises(ValueError, match="attempts"):
        next_delay(0, (5,))


def test_backoff_and_poll_come_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLAGCHECK_WEBHOOK__RETRY_BACKOFF_S", "[2,4]")
    monkeypatch.setenv("PLAGCHECK_WEBHOOK__POLL_INTERVAL", "PT1S")
    monkeypatch.setenv("PLAGCHECK_WEBHOOK__REDISPATCH_AFTER", "PT7S")
    webhook = Settings(_env_file=None).webhook
    assert webhook.retry_backoff_s == (2, 4)
    assert webhook.poll_interval.total_seconds() == 1
    assert webhook.redispatch_after.total_seconds() == 7


@pytest.mark.parametrize("name", ["poll_interval", "redispatch_after"])
def test_outbox_periods_must_be_positive(name: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, webhook={name: "PT0S"})  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [0, -1])
def test_outbox_poll_batch_must_be_positive(value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, webhook={"poll_batch": value})  # type: ignore[arg-type]


def test_outbox_poll_batch_comes_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).webhook.poll_batch == 500
    monkeypatch.setenv("PLAGCHECK_WEBHOOK__POLL_BATCH", "7")
    assert Settings(_env_file=None).webhook.poll_batch == 7


def test_outbox_poll_is_scheduled_on_the_webhook_queue() -> None:
    settings = Settings(_env_file=None, webhook={"poll_interval": "PT20S"})  # type: ignore[arg-type]
    celery = create_celery(settings)
    poll = celery.conf.beat_schedule["outbox"]
    assert poll["task"] == "plagcheck.outbox"
    assert poll["schedule"] == 20
    assert poll["options"]["expires"] == 20  # a poll not picked up before the next is useless
    assert celery.conf.task_routes["plagcheck.outbox"]["queue"] == "webhook"
    assert celery.conf.task_routes["plagcheck.webhook"]["queue"] == "webhook"


def test_default_poll_is_well_under_the_first_step() -> None:
    webhook = Settings(_env_file=None).webhook
    assert webhook.poll_interval.total_seconds() < webhook.retry_backoff_s[0]
