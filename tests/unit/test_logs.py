"""PLAN M1 criterion 6: no document text in the logs of extraction, gate, zones, normalize,
segment (structlog events and standard logging, pdfminer included)."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import structlog
from structlog.testing import capture_logs
from typer.testing import CliRunner

from plagcheck.cli import app
from plagcheck.config import Settings
from plagcheck.engine.extract import poppler
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.models import ExtractionResult, Extractor, PlagcheckError, QualityReport
from plagcheck.engine.normalize import normalize
from plagcheck.engine.pipeline import check_document, index_pdf
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.engine.segment import segment
from plagcheck.engine.zones import label_zones

SETTINGS = Settings(_env_file=None)
_WORD = re.compile(r"[^\W\d_]{4,}")


def _fixture_words(pdf: Path) -> set[str]:
    """Words of four letters or more drawn on the fixture's pages."""
    truth = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    return {w for line in truth["lines"] for w in _WORD.findall(line["text"])}


def _pipeline(result: ExtractionResult) -> None:
    labels = label_zones(result, SETTINGS.zones)
    tokens, _ = normalize(result.lines, labels.zones)
    segment(tokens, result.lines, labels.zones)


def _strings(value: object) -> Iterator[str]:
    """Keys and string values of a log event; numbers, booleans and None carry no text."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list | tuple | set):
        for item in value:
            yield from _strings(item)
    elif value is not None and not isinstance(value, bool | int | float):
        yield str(value)


@contextmanager
def _all_logs(caplog: pytest.LogCaptureFixture) -> Iterator[list[str]]:
    """Everything logged inside the block, structlog and standard logging, as text."""
    collected: list[str] = []
    caplog.set_level(logging.DEBUG)
    with capture_logs() as events:
        yield collected
    collected.extend(_strings(events))
    collected.extend(f"{r.name} {r.getMessage()}" for r in caplog.records)


def _assert_no_words(logged: list[str], words: set[str]) -> None:
    dumped = "\n".join(logged)
    assert "quality_gate" in dumped  # the gate did log
    leaked = {w for w in words if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", dumped)}
    assert not leaked


def test_the_pipeline_logs_no_text(
    synthetic_pdfs: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    pdf = synthetic_pdfs["word_style"]
    with _all_logs(caplog) as logged:
        _pipeline(extract_checked(pdf, SETTINGS))
    _assert_no_words(logged, _fixture_words(pdf))


def test_the_check_path_logs_no_text(
    synthetic_pdfs: dict[str, Path], caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """M2: indexing, retrieval, alignment, scoring and the CLI log counts only."""
    pdf, check = synthetic_pdfs["word_style"], synthetic_pdfs["latex_style"]
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.pdf").write_bytes(pdf.read_bytes())
    args = ["check-local", str(check), "--corpus", str(corpus), "--no-cache"]
    args += ["--new-ids", str(tmp_path / "ids.tsv")]
    with _all_logs(caplog) as logged:
        retriever = InMemoryRetriever([index_pdf(pdf, "S01", SETTINGS)], SETTINGS.retrieval)
        result = check_document(index_pdf(check, "Q", SETTINGS), retriever, SETTINGS)
        assert CliRunner().invoke(app, args).exit_code == 0
    assert result.matches  # text was matched, and still not logged
    assert {"check_done", "check_local_done"} <= set(logged)
    _assert_no_words(logged, _fixture_words(pdf))


@pytest.mark.docker
@pytest.mark.parametrize("name", ["ascii_garbage", "legacy_tcvn3", "garbage_english"])
def test_rejected_documents_log_no_text(
    synthetic_pdfs: dict[str, Path], caplog: pytest.LogCaptureFixture, name: str
) -> None:
    """Both extractors run and the gate rejects: the failing path logs the most."""
    pdf = synthetic_pdfs[name]
    with _all_logs(caplog) as logged, pytest.raises(PlagcheckError):
        extract_checked(pdf, SETTINGS)
    _assert_no_words(logged, _fixture_words(pdf))


@pytest.mark.docker
def test_the_pdftotext_path_logs_no_text(
    synthetic_pdfs: dict[str, Path], caplog: pytest.LogCaptureFixture
) -> None:
    pdf = synthetic_pdfs["word_style"]
    with _all_logs(caplog) as logged:
        extract_checked(synthetic_pdfs["code_heavy"], SETTINGS)  # runs pdftotext, keeps plumber
        pages = poppler.extract(pdf, SETTINGS)
        assert pages is not None
        _pipeline(ExtractionResult(pages, QualityReport(len(pages), 0, 0), Extractor.PDFTOTEXT))
    words = _fixture_words(pdf) | _fixture_words(synthetic_pdfs["code_heavy"])
    _assert_no_words(logged, words)


def test_the_check_catches_a_leak(caplog: pytest.LogCaptureFixture) -> None:
    with _all_logs(caplog) as logged:
        structlog.get_logger().info("quality_gate", detail={"first": ["Trường"]})
        logging.getLogger("pdfminer").error("glyph %s", "khoá")
    with pytest.raises(AssertionError):
        _assert_no_words(logged, {"Trường"})
    with pytest.raises(AssertionError):
        _assert_no_words(logged, {"khoá"})
