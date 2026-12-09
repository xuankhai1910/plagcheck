"""Worker start (PLAN M4-Q2): the corpus loads once; an empty one stops the worker outside dev."""

from __future__ import annotations

from pathlib import Path

import pytest
from structlog.testing import capture_logs

from plagcheck.config import Settings
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.service.corpus import EmptyCorpusError, startup_retriever
from plagcheck.service.worker import tasks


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
