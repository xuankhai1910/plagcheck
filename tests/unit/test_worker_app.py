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
