"""One check from the queued row to the result (PLAN M4 T1): extract, match, render, delete the
submitted PDF, then write ``check_results`` + the outbox event in one transaction.

The retriever and the storage are parameters, so tests can run a check in-process and prove the
corpus did not change (AGENTS.md §2.1). Nothing here logs or stores text of the submission:
``matches`` holds pages, numbers, similarities and labels only.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy.orm import Session

from plagcheck.config import Settings
from plagcheck.engine.models import CheckResult as EngineResult
from plagcheck.engine.models import ErrorCode, PlagcheckError
from plagcheck.engine.pipeline import PIPELINE_VERSION, check_document, index_pdf_with_layout
from plagcheck.engine.retrieval import CandidateRetriever
from plagcheck.report.highlight_pdf import write_highlight
from plagcheck.report.model import ReportData, build
from plagcheck.report.report_pdf import write_report
from plagcheck.service.api.schemas import API_VERSION
from plagcheck.service.db.models import Check, CheckResult, OutboxEvent
from plagcheck.service.ids import new_event_id
from plagcheck.service.storage import HIGHLIGHT, REPORT, Storage

log = structlog.get_logger(__name__)

Sessions = Callable[[], Session]
# report.pdf and highlight.pdf of a report; the submitted PDF; the result folder
Render = Callable[[ReportData, Path, Path, Settings], None]
DIGITS = 4  # ratios are rounded to 4 digits in the contract


def files_of(check_id: str) -> dict[str, str]:
    base = f"/v1/checks/{check_id}"
    return {"report": f"{base}/report.pdf", "highlight": f"{base}/highlight.pdf"}


def summary_of(result: EngineResult, report: ReportData) -> dict[str, Any]:
    """Summary of the contract (D11 fields included) plus ``passages`` (numbered in the
    report), ``pages_unreadable``, ``code_detection``. Numbers only."""
    st, doc = result.stats, result.document.stats
    eligible = st.eligible_words or 1
    return {
        "word_coverage": round(st.word_coverage, DIGITS),
        "sentence_ratio": round(st.sentence_ratio, DIGITS),
        "level": st.level.value,
        "matched_sources": len(st.sources),
        "documents_compared": result.corpus_size,
        "pages_without_text": doc.pages_without_text,
        "extractor": doc.extractor.value,
        "verbatim_coverage": round(st.verbatim_words / eligible, DIGITS),
        "near_verbatim_coverage": round(st.near_verbatim_words / eligible, DIGITS),
        "pages_unreadable": doc.pages_unreadable,
        "code_detection": doc.code_detection.value,
        "passages": len(report.passages),
    }


CONTRACT_SUMMARY = (
    "word_coverage",
    "sentence_ratio",
    "level",
    "matched_sources",
    "documents_compared",
    "pages_without_text",
    "extractor",
    "verbatim_coverage",
    "near_verbatim_coverage",
)


def matches_of(report: ReportData) -> dict[str, Any]:
    """``check_results.matches``: the report's source rows and numbered passages, without any
    text (PLAN M4-Q1). Refined for GET /result in T4."""
    return {
        "sources": [
            {
                "number": n,
                "source_id": s.source_id,
                "color": s.color,
                "words": s.words,
                "tenths": s.tenths,
                "passages": s.passages,
                "members": s.members,
            }
            for n, s in enumerate(report.sources, start=1)
        ],
        "passages": [
            {
                "number": p.number,
                "source_id": p.source_id,
                "color": p.color,
                "check_pages": list(p.check_pages),
                "source_pages": list(p.source_pages),
                "words": len(p.words),
                "similarity": round(p.sim, DIGITS),
                "label": p.label.value,
                "matches": [
                    {
                        "check_page": pair.check_page,
                        "source_page": pair.source_page,
                        "sim": round(pair.sim, DIGITS),
                        "label": pair.label.value,
                    }
                    for pair in p.pairs
                ],
            }
            for p in report.passages
        ],
    }


def render_files(report: ReportData, submitted: Path, out: Path, settings: Settings) -> None:
    """report.pdf (WeasyPrint: Docker image only) and highlight.pdf into ``out``."""
    write_report(report, out / REPORT)
    write_highlight(submitted, out / HIGHLIGHT, report.passages, settings.report)


def _set_status(sessions: Sessions, check_id: str, status: str) -> None:
    with sessions() as session, session.begin():
        row = session.get(Check, check_id)
        assert row is not None
        row.status = status


def _event(check: Check, type_: str, now: datetime, **fields: Any) -> OutboxEvent:
    event_id = new_event_id()
    payload = {
        "event_id": event_id,
        "type": type_,
        "created_at": now.isoformat().replace("+00:00", "Z"),
        "api_version": API_VERSION,
        "check_id": check.id,
        "request_id": check.request_id,
        **fields,
    }
    return OutboxEvent(
        id=event_id, client_id=check.client_id, type=type_, payload=payload, next_attempt_at=now
    )


def _fail(sessions: Sessions, check_id: str, code: ErrorCode, detail: dict[str, Any] | None) -> str:
    now = datetime.now(UTC)
    with sessions() as session, session.begin():
        row = session.get(Check, check_id)
        assert row is not None
        row.status, row.error_code, row.error_detail = "failed", code.value, detail
        row.finished_at = now
        event = _event(row, "check.failed", now, error_code=code.value, error_detail=detail)
        session.add(event)
        return event.id


def run_check(
    check_id: str,
    *,
    sessions: Sessions,
    retriever: CandidateRetriever,
    settings: Settings,
    storage: Storage,
    render: Render = render_files,
) -> str:
    """Run a queued check; return the id of the outbox event to deliver."""
    with sessions() as session:
        row = session.get(Check, check_id)
        if row is None or row.status != "queued":
            raise LookupError(f"no queued check {check_id}")
        exclude = frozenset(row.params.get("exclude_external_ids") or ())
        file_name = row.file_name or ""
    upload = storage.upload_path(check_id)
    timings: dict[str, float] = {}
    try:
        _set_status(sessions, check_id, "extracting")
        start = time.perf_counter()
        try:
            doc, layout = index_pdf_with_layout(upload, check_id, settings)
        except PlagcheckError as exc:
            log.info("check_rejected", check_id=check_id, error_code=exc.error_code.value)
            return _fail(sessions, check_id, exc.error_code, {"reason": exc.reason})
        timings["extract"] = time.perf_counter() - start

        _set_status(sessions, check_id, "matching")
        start = time.perf_counter()
        result = check_document(doc, retriever, settings, exclude)
        timings["match"] = time.perf_counter() - start

        _set_status(sessions, check_id, "rendering")
        start = time.perf_counter()
        now = datetime.now(UTC)
        report = build(
            result, layout, retriever.document, settings, file_name, now, PIPELINE_VERSION
        )
        out = storage.result_dir(check_id, now.date())
        out.mkdir(parents=True, exist_ok=True)
        render(report, upload, out, settings)
        timings["render"] = time.perf_counter() - start
    except Exception as exc:
        log.error("check_internal_error", check_id=check_id, error=type(exc).__name__)
        return _fail(sessions, check_id, ErrorCode.INTERNAL, None)
    finally:
        upload.unlink(missing_ok=True)  # the submitted PDF never outlives its check

    summary = summary_of(result, report)
    finished = datetime.now(UTC)
    expires = finished + settings.retention.result_ttl
    with sessions() as session, session.begin():
        row = session.get(Check, check_id)
        assert row is not None
        row.status, row.finished_at, row.expires_at = "done", finished, expires
        row.page_count = result.document.stats.pages
        row.pages_without_text = result.document.stats.pages_without_text
        row.extractor = result.document.stats.extractor.value
        row.corpus_size = result.corpus_size
        row.pipeline_version = PIPELINE_VERSION
        row.timings = {k: round(v, 3) for k, v in timings.items()}
        session.add(
            CheckResult(
                check_id=check_id,
                word_coverage=summary["word_coverage"],
                sentence_ratio=summary["sentence_ratio"],
                verbatim_coverage=summary["verbatim_coverage"],
                near_verbatim_coverage=summary["near_verbatim_coverage"],
                level=summary["level"],
                matched_sources=summary["matched_sources"],
                summary=summary,
                matches=matches_of(report),
                report_path=str(out / REPORT),
                highlight_path=str(out / HIGHLIGHT),
            )
        )
        event = _event(
            row,
            "check.completed",
            finished,
            summary={k: summary[k] for k in CONTRACT_SUMMARY},
            files=files_of(check_id),
            expires_at=expires.isoformat().replace("+00:00", "Z"),
        )
        session.add(event)
    log.info(
        "check_completed",
        check_id=check_id,
        word_coverage=summary["word_coverage"],
        passages=summary["passages"],
        seconds={k: round(v, 3) for k, v in timings.items()},
    )
    return event.id
