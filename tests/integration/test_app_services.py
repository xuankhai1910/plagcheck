"""`make up` runs the api and a worker (PLAN M4 T0). Needs `make up`."""

from __future__ import annotations

import json
import os
import urllib.request

import pytest

from plagcheck.config import Settings
from plagcheck.service.api.schemas import API_VERSION
from plagcheck.service.worker.app import create_celery

pytestmark = pytest.mark.integration


def test_api_health_answers() -> None:
    port = int(os.environ.get("API_PORT", 8000))
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/health", timeout=5) as response:
        assert response.status == 200
        body = json.loads(response.read())
    assert body == {"status": "ok", "api_version": API_VERSION, "pipeline_version": "m2.11"}


def test_worker_answers_ping() -> None:
    celery = create_celery(Settings(_env_file=None))
    replies = celery.control.ping(timeout=5)
    assert replies, "no Celery worker answered"
