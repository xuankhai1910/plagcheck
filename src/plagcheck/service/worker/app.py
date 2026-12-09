"""Celery application (ARCHITECTURE.md §3.2): broker = ``Settings.infra.redis_url``.

Four queues: ``check`` (default), ``ingest``, ``webhook``, ``maintenance``. Hardening (time
limits, ``acks_late``, ``max_tasks_per_child``) is PLAN M4 T8.
"""

from __future__ import annotations

from celery import Celery
from kombu import Exchange, Queue

from plagcheck.config import Settings, get_settings

QUEUES = ("check", "ingest", "webhook", "maintenance")
TASK_ROUTES = {
    "plagcheck.check": {"queue": "check", "routing_key": "check"},
    "plagcheck.webhook": {"queue": "webhook", "routing_key": "webhook"},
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
    )
    return celery


app = create_celery(get_settings())
