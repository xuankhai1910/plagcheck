"""Worker start (PLAN M4-Q2): the corpus loads once; an empty one stops the worker outside dev.
PLAN M4 T6b: it loads if and only if the worker listens to a queue that needs it."""

from __future__ import annotations

from pathlib import Path

import pytest
from structlog.testing import capture_logs

from plagcheck.config import Settings
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.service.corpus import EmptyCorpusError, startup_retriever
from plagcheck.service.worker import tasks
from plagcheck.service.worker.app import create_celery


def make(tmp_path: Path, environment: str, monkeypatch: pytest.MonkeyPatch) -> Settings:
    (tmp_path / "corpus").mkdir()
    monkeypatch.setenv("PLAGCHECK_INFRA__ENVIRONMENT", environment)
    monkeypatch.setenv("PLAGCHECK_CORPUS__DIR", str(tmp_path / "corpus"))
    monkeypatch.setenv("PLAGCHECK_INFRA__STORAGE_DIR", str(tmp_path / "storage"))
    return Settings(_env_file=None)


def test_empty_corpus_is_a_warning_in_dev(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with capture_logs() as logs:
        retriever = startup_retriever(make(tmp_path, "dev", monkeypatch))
    assert retriever.doc_ids == ()
    assert any(e["event"] == "corpus_empty" for e in logs)


def test_empty_corpus_stops_production(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(EmptyCorpusError):
        startup_retriever(make(tmp_path, "production", monkeypatch))


def test_worker_init_exits_when_the_corpus_cannot_load(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_: Settings) -> InMemoryRetriever:
        raise EmptyCorpusError("x")

    monkeypatch.setattr(tasks, "startup_retriever", boom)
    monkeypatch.setattr(tasks._Process, "retriever", None)
    with pytest.raises(SystemExit):
        tasks._load_corpus()
    assert tasks._Process.retriever is None


@pytest.mark.parametrize(
    ("queues", "loads"),
    [
        (None, True),  # no -Q: every queue, check included
        (["check"], True),
        (["check", "ingest"], True),  # compose service `worker`
        (["webhook", "check"], True),
        (["ingest"], False),  # indexing a document takes no retriever
        (["webhook", "maintenance"], False),  # compose service `worker-io`
        (["maintenance"], False),
    ],
)
def test_the_corpus_loads_when_a_listened_queue_needs_it(
    monkeypatch: pytest.MonkeyPatch, queues: list[str] | None, loads: bool
) -> None:
    """A real WorkController (solo pool, never started): Celery applies -Q, then sends the real
    ``worker_init``, in its own order. No broker is contacted."""
    corpus = InMemoryRetriever([], Settings(_env_file=None).retrieval)
    calls: list[Settings] = []

    def startup(settings: Settings) -> InMemoryRetriever:
        calls.append(settings)
        return corpus

    monkeypatch.setattr(tasks, "startup_retriever", startup)
    monkeypatch.setattr(tasks._Process, "retriever", None)
    celery = create_celery(Settings(_env_file=None))  # its own app: -Q changes the app's queues
    celery.WorkController(app=celery, pool="solo", queues=queues)
    assert len(calls) == (1 if loads else 0)
    assert tasks._Process.retriever is (corpus if loads else None)


def test_the_corpus_loads_without_a_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    corpus = InMemoryRetriever([], Settings(_env_file=None).retrieval)
    monkeypatch.setattr(tasks, "startup_retriever", lambda _: corpus)
    monkeypatch.setattr(tasks._Process, "retriever", None)
    tasks._load_corpus(sender=None)
    assert tasks._Process.retriever is corpus


def test_a_worker_whose_queues_cannot_be_read_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    """Not a silent start without the corpus (Celery only logs a receiver's Exception)."""
    monkeypatch.setattr(tasks._Process, "retriever", None)
    with pytest.raises(SystemExit):
        tasks._load_corpus(sender=object())
