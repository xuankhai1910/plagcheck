"""Celery application (ARCHITECTURE.md §3.2): broker = ``Settings.infra.redis_url``.

Four queues: ``check`` (default) and ``ingest``, run by the compose service ``worker``;
``webhook`` and ``maintenance``, run by ``worker-io`` (PLAN M4 T6b). Child lifetime
(``worker.max_memory_per_child_kib``, ``worker.max_tasks_per_child``), the check time limit and
the beat schedules of the sweeper (PLAN M4 T5) and of the outbox poll (T6) come from
``Settings``; ``acks_late`` is T8.

Celery's memory check reads the child's peak RSS (``ru_maxrss``, KiB on Linux) after a task:
it counts the corpus index shared copy-on-write with the main process (findings/worker-ram.md).
"""

from __future__ import annotations

from celery import Celery
from kombu import Exchange, Queue

from plagcheck.config import Settings, get_settings

QUEUES = ("check", "ingest", "webhook", "maintenance")
TASK_ROUTES = {
    "plagcheck.check": {"queue": "check", "routing_key": "check"},
    "plagcheck.webhook": {"queue": "webhook", "routing_key": "webhook"},
    "plagcheck.sweep": {"queue": "maintenance", "routing_key": "maintenance"},
    "plagcheck.outbox": {"queue": "webhook", "routing_key": "webhook"},
}


def create_celery(settings: Settings) -> Celery:
    celery = Celery(
        "plagcheck", broker=settings.infra.redis_url, include=["plagcheck.service.worker.tasks"]
    )
    celery.conf.update(
        # One direct exchange per queue: without it kombu binds every queue to the default one.
        task_queues=[Queue(name, Exchange(name), routing_key=name) for name in QUEUES],
        task_default_queue=QUEUES[0],
        task_routes=TASK_ROUTES,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        task_serializer="json",
        accept_content=["json"],
        worker_hijack_root_logger=False,
        worker_redirect_stdouts_level="INFO",  # structlog lines are not warnings
        worker_max_memory_per_child=settings.worker.max_memory_per_child_kib,
        worker_max_tasks_per_child=settings.worker.max_tasks_per_child,
        beat_schedule={
            "sweep": {
                "task": "plagcheck.sweep",
                "schedule": settings.sweeper.interval.total_seconds(),
                # a sweep not picked up before the next one is useless
                "options": {"expires": settings.sweeper.interval.total_seconds()},
            },
            "outbox": {
                "task": "plagcheck.outbox",
                "schedule": settings.webhook.poll_interval.total_seconds(),
                "options": {"expires": settings.webhook.poll_interval.total_seconds()},
            },
        },
    )
    return celery


app = create_celery(get_settings())
