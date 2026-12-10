"""Celery application configuration (PLAN M4 T0; hardening is T8)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from plagcheck.config import Settings
from plagcheck.service.worker.app import QUEUES, create_celery


def test_four_queues_check_by_default() -> None:
    celery = create_celery(Settings(_env_file=None))
    assert QUEUES == ("check", "ingest", "webhook", "maintenance")
    assert [q.name for q in celery.conf.task_queues] == list(QUEUES)
    for q in celery.conf.task_queues:  # a webhook task must not land on the check queue
        assert (q.exchange.name, q.routing_key) == (q.name, q.name)
    assert celery.conf.task_default_queue == "check"
    assert celery.conf.worker_prefetch_multiplier == 1
    assert celery.conf.broker_url == Settings(_env_file=None).infra.redis_url


def test_tasks_are_routed_to_their_queue() -> None:
    celery = create_celery(Settings(_env_file=None))
    assert celery.conf.task_routes["plagcheck.check"]["queue"] == "check"
    assert celery.conf.task_routes["plagcheck.webhook"]["queue"] == "webhook"
    assert celery.conf.worker_redirect_stdouts_level == "INFO"


def test_child_lifetime_and_beat_come_from_settings() -> None:
    settings = Settings(
        _env_file=None,
        worker={"max_memory_per_child_kib": 123, "max_tasks_per_child": 7},  # type: ignore[arg-type]
        sweeper={"interval": "PT30S"},  # type: ignore[arg-type]
    )
    celery = create_celery(settings)
    assert celery.conf.worker_max_memory_per_child == 123
    assert celery.conf.worker_max_tasks_per_child == 7
    sweep = celery.conf.beat_schedule["sweep"]
    assert sweep["task"] == "plagcheck.sweep"
    assert sweep["schedule"] == 30
    assert celery.conf.task_routes["plagcheck.sweep"]["queue"] == "maintenance"


def test_defaults_replace_children_by_memory_first() -> None:
    worker = Settings(_env_file=None).worker
    assert worker.max_memory_per_child_kib == 1024 * 1024  # KiB, as Celery reads it
    assert worker.max_tasks_per_child is not None


def test_check_task_has_the_hard_time_limit() -> None:
    from plagcheck.service.worker.tasks import check

    assert check.time_limit == Settings(_env_file=None).worker.check_time_limit_s


def test_sweeper_periods_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, sweeper={"orphan_after": "PT0S"})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("exception", "reason"),
    [
        ("time_limit", "time_limit"),
        ("worker_lost", "worker_lost"),
        ("other", None),
    ],
)
def test_check_lost_handler_reacts_to_a_dead_child_only(
    monkeypatch: pytest.MonkeyPatch, exception: str, reason: str | None
) -> None:
    """task_failure in the main process: a hard time limit or a killed child fail the check
    (reason logged); any other exception was handled inside run_check already."""
    from celery.exceptions import TimeLimitExceeded, WorkerLostError

    from plagcheck.service.worker import tasks

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(tasks, "check_lost", lambda cid, why: calls.append((cid, why)))
    exc = {
        "time_limit": TimeLimitExceeded(900),
        "worker_lost": WorkerLostError("signal 9"),
        "other": ValueError("x"),
    }[exception]
    tasks._check_lost(exception=exc, args=("chk_1",))
    assert calls == ([] if reason is None else [("chk_1", reason)])
