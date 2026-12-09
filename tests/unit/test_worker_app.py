"""Celery application configuration (PLAN M4 T0; hardening is T8)."""

from __future__ import annotations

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
