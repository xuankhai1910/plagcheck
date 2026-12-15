"""One check from the queued row to the result (PLAN M4 T1): extract, match, render, delete the
submitted PDF, then write ``check_results`` + the outbox event in one transaction.

The retriever and the storage are parameters, so tests can run a check in-process and prove the
corpus did not change (AGENTS.md §2.1). Nothing here logs or stores text of the submission:
``matches`` holds pages, numbers, similarities and labels only.
"""

from __future__ import annotations

import shutil
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from plagcheck.config import Settings
from plagcheck.engine.models import CheckResult as EngineResult
from plagcheck.engine.models import PlagcheckError
from plagcheck.engine.pipeline import PIPELINE_VERSION, check_document, index_pdf_with_layout
from plagcheck.engine.retrieval import CandidateRetriever
from plagcheck.report.highlight_pdf import write_highlight
from plagcheck.report.model import TENTHS, ReportData, build, largest_remainder
from plagcheck.report.report_pdf import write_report
from plagcheck.service.api.schemas import (
    API_VERSION,
    CONTRACT_SUMMARY,
    RESULT_FORMAT,
    files_of,
)
from plagcheck.service.db.models import Check, CheckResult, OutboxEvent
from plagcheck.service.failures import INTERNAL, Failure, failure_of
from plagcheck.service.ids import new_event_id
from plagcheck.service.storage import HIGHLIGHT, REPORT, Storage

log = structlog.get_logger(__name__)

Sessions = Callable[[], Session]
# report.pdf and highlight.pdf of a report; the submitted PDF; the result folder
Render = Callable[[ReportData, Path, Path, Settings], None]
DIGITS = 4  # ratios are rounded to 4 digits in the contract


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


def result_of(result: EngineResult, report: ReportData, settings: Settings) -> dict[str, Any]:
    """``check_results.matches``: the body of GET /result without ``check_id`` / ``summary``
    (PLAN M4 T4, contract ``CheckResult``). Numbers, ids, colors and labels only, never text.

    Sources: one entry per source, in the order of the report's source table (words desc, then
    id). The first ``len(palette)`` are its rows 1..n with their own share; the others are the
    report's 'Nguồn khác' row: number n + 1, its gray, ``grouped_as_other``, and the row's
    share split among them by largest remainder, so the named rows equal report.pdf and the sum
    of ``coverage`` equals the report's total. Passages: ``[n]`` of the report, the pages where
    they are highlighted, and the counted (highlighted) words."""
    st = result.stats
    named = min(len(st.sources), len(settings.report.palette))
    per_source = Counter(p.source_id for p in report.passages)
    sources: list[dict[str, Any]] = [
        {
            "number": n,
            "source_ref": share.source_id,
            "color": view.color,
            "grouped_as_other": False,
            "coverage": view.tenths / TENTHS,
            "words": share.words,
            "sentences": share.sentences,
            "passages": view.passages,
        }
        for n, (share, view) in enumerate(
            zip(st.sources[:named], report.sources[:named], strict=True), start=1
        )
    ]
    grouped = st.sources[named:]
    if grouped:
        other = report.sources[named]
        tenths = largest_remainder([s.words for s in grouped], st.eligible_words, other.tenths)
        sources += [
            {
                "number": named + 1,
                "source_ref": share.source_id,
                "color": other.color,
                "grouped_as_other": True,
                "coverage": t / TENTHS,
                "words": share.words,
                "sentences": share.sentences,
                "passages": per_source[share.source_id],
            }
            for share, t in zip(grouped, tenths, strict=True)
        ]
    passages = [
        {
            "number": p.number,
            "source_ref": p.source_id,
            "color": p.color,
            "check_pages": sorted({w.page for w in p.words}),
            "words": sum(span.hit for pair in p.pairs for span in pair.check),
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
    ]
    return {
        "format": RESULT_FORMAT,
        "excluded_words": dict(sorted(st.excluded.items())),
        "sources": sources,
        "passages": passages,
    }


def render_files(report: ReportData, submitted: Path, out: Path, settings: Settings) -> None:
    """report.pdf (WeasyPrint: Docker image only) and highlight.pdf into ``out``."""
    write_report(report, out / REPORT)
    write_highlight(submitted, out / HIGHLIGHT, report.passages, settings.report)


PROCESSING = ("extracting", "matching", "rendering")


class Abandoned(Exception):  # noqa: N818 - a signal, not an error
    """The row left the state this run expected (the sweeper or the worker-lost handler failed
    it meanwhile): stop without writing a result."""


@dataclass(frozen=True, slots=True)
class Claimed:
    params: dict[str, Any]
    file_name: str


def claim(sessions: Sessions, check_id: str) -> Claimed | None:
    """queued -> extracting, ``started_at`` = the database's now(), in one conditional UPDATE:
    of two jobs of the same check (a requeue, a duplicate delivery) exactly one gets it. Every
    claim sets ``started_at`` afresh. None: not queued (any more), nothing to do."""
    with sessions() as session, session.begin():
        row = session.execute(
            update(Check)
            .where(Check.id == check_id, Check.status == "queued")
            .values(status="extracting", started_at=func.now())
            .returning(Check.params, Check.file_name)
        ).one_or_none()
    if row is None:
        return None
    return Claimed(params=row.params or {}, file_name=row.file_name or "")


def _advance(sessions: Sessions, check_id: str, before: str, after: str) -> None:
    with sessions() as session, session.begin():
        moved = session.execute(
            update(Check)
            .where(Check.id == check_id, Check.status == before)
            .values(status=after)
            .returning(Check.id)
        ).one_or_none()
    if moved is None:
        raise Abandoned(check_id)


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


def fail_check(
    sessions: Sessions,
    check_id: str,
    failure: Failure,
    *,
    expected: tuple[str, ...] = PROCESSING,
) -> str | None:
    """``failed`` + the check.failed outbox event, only from an ``expected`` state (a check
    already done or failed is left alone). Returns the event id, None when nothing changed."""
    now = datetime.now(UTC)
    with sessions() as session, session.begin():
        row = session.execute(
            select(Check).where(Check.id == check_id).with_for_update()
        ).scalar_one_or_none()
        if row is None or row.status not in expected:
            return None
        row.status, row.error_code = "failed", failure.error_code
        row.error_detail = failure.error_detail
        row.finished_at = now
        event = _event(
            row,
            "check.failed",
            now,
            error_code=failure.error_code,
            error_detail=failure.error_detail,
        )
        session.add(event)
        return event.id


def abort_check(sessions: Sessions, storage: Storage, check_id: str, reason: str) -> str | None:
    """A check whose task died (worker lost, time limit) or got stuck: INTERNAL from any
    processing state, and its upload and result folder deleted (the task's own cleanup never
    ran). Shared by the worker-lost handler and the sweeper."""
    event_id = fail_check(sessions, check_id, Failure(INTERNAL, None))
    if event_id is not None:
        storage.discard(check_id)
        log.warning("check_aborted", check_id=check_id, reason=reason)
    return event_id


def run_check(
    check_id: str,
    *,
    sessions: Sessions,
    retriever: CandidateRetriever,
    settings: Settings,
    storage: Storage,
    render: Render = render_files,
) -> str | None:
    """Run a queued check; return the id of the outbox event to deliver, or None when the
    check was not queued (a duplicate job) or was failed by someone else meanwhile."""
    claimed = claim(sessions, check_id)
    if claimed is None:
        log.info("check_not_queued", check_id=check_id)
        return None
    exclude = frozenset(claimed.params.get("exclude_external_ids") or ())
    upload = storage.upload_path(check_id)
    out: Path | None = None
    timings: dict[str, float] = {}
    if not upload.is_file():  # the engine would call a missing file a parse error
        log.error("check_upload_missing", check_id=check_id)
        return fail_check(sessions, check_id, Failure(INTERNAL, None))
    try:
        start = time.perf_counter()
        try:
            doc, layout = index_pdf_with_layout(upload, check_id, settings)
        except PlagcheckError as exc:
            failure = failure_of(exc, settings.limits)
            log.info("check_rejected", check_id=check_id, error_code=failure.error_code)
            return fail_check(sessions, check_id, failure)
        timings["extract"] = time.perf_counter() - start

        _advance(sessions, check_id, "extracting", "matching")
        start = time.perf_counter()
        result = check_document(doc, retriever, settings, exclude)
        timings["match"] = time.perf_counter() - start

        _advance(sessions, check_id, "matching", "rendering")
        start = time.perf_counter()
        now = datetime.now(UTC)
        report = build(
            result, layout, retriever.document, settings, claimed.file_name, now, PIPELINE_VERSION
        )
        out = storage.result_dir(check_id, now.date())
        out.mkdir(parents=True, exist_ok=True)
        render(report, upload, out, settings)
        timings["render"] = time.perf_counter() - start
    except Abandoned:
        log.warning("check_abandoned", check_id=check_id)
        storage.discard(check_id)
        return None
    except Exception as exc:
        log.error("check_internal_error", check_id=check_id, error=type(exc).__name__)
        if out is not None:
            shutil.rmtree(out, ignore_errors=True)
        return fail_check(sessions, check_id, Failure(INTERNAL, None))
    finally:
        upload.unlink(missing_ok=True)  # the submitted PDF never outlives its check

    summary = summary_of(result, report)
    finished = datetime.now(UTC)
    expires = finished + settings.retention.result_ttl
    with sessions() as session, session.begin():
        row = session.execute(
            select(Check).where(Check.id == check_id).with_for_update()
        ).scalar_one()
        if row.status != "rendering":  # failed by the sweeper meanwhile: no result
            log.warning("check_abandoned", check_id=check_id)
            storage.discard(check_id)
            return None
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
                matches=result_of(result, report, settings),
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
