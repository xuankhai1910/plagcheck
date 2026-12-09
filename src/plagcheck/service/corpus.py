"""The corpus until the Postgres store of M3 (PLAN M4-Q2, TẠM): every PDF of ``corpus.dir``
indexed into an ``InMemoryRetriever``, with the engine's index cache under the storage folder.

Document ids are file stems. For dev samples those may hold a student's name (AGENTS.md §2.6),
so logs carry counts only.
"""

from __future__ import annotations

import time
from pathlib import Path

import structlog

from plagcheck.config import Environment, Settings
from plagcheck.engine.models import IndexedDocument, PlagcheckError
from plagcheck.engine.pipeline import index_corpus_file
from plagcheck.engine.retrieval import InMemoryRetriever

log = structlog.get_logger(__name__)


def cache_dir(settings: Settings) -> Path:
    return settings.infra.storage_dir / "cache" / "index"


def load_retriever(settings: Settings) -> InMemoryRetriever:
    """Index (or read from the cache) every ``*.pdf`` of ``corpus.dir``; rejected files are
    left out and counted."""
    start = time.perf_counter()
    docs: list[IndexedDocument] = []
    rejected = 0
    for pdf in sorted(settings.corpus.dir.glob("*.pdf")):
        try:
            docs.append(index_corpus_file(pdf, pdf.stem, settings, cache_dir(settings)))
        except PlagcheckError:
            rejected += 1
    log.info(
        "corpus_loaded",
        documents=len(docs),
        rejected=rejected,
        seconds=round(time.perf_counter() - start, 3),
    )
    return InMemoryRetriever(docs, settings.retrieval)


class EmptyCorpusError(Exception):
    """No corpus document loaded outside dev: every check would come back ~0 %."""


def startup_retriever(settings: Settings) -> InMemoryRetriever:
    """``load_retriever`` for the worker's start: an empty corpus is an error outside
    ``infra.environment=dev`` (a mount that points nowhere gives false negatives), a warning in
    dev."""
    retriever = load_retriever(settings)
    if not retriever.doc_ids:
        if settings.infra.environment is not Environment.DEV:
            raise EmptyCorpusError("no corpus document loaded from corpus.dir")
        log.warning("corpus_empty", environment=settings.infra.environment.value)
    return retriever
