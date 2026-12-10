"""``error_code`` + ``error_detail`` of a failed check (contract D4, PLAN M4 T5).

The engine raises ``PlagcheckError`` with its own codes and a QualityReport; the contract's
``ErrorDetail`` is built here, from counts and ratios only (never text of the submission):

- SCANNED_PDF: ``ScannedPdfDetail`` (reason, pages, scan_like_pages, pages_without_text);
- UNREADABLE_TEXT: ``UnreadableTextDetail`` (reason, branch, ratios of the kept extraction);
- the engine's ``INTERNAL pdf_parse_error`` (pdfplumber cannot parse the file) is the
  contract's CORRUPT_PDF (0.2.3): upload accepts a PDF its parser cannot open, the worker
  names it (DECISIONS 2026-12-10);
- TOO_LARGE / ENCRYPTED_PDF reaching the worker (upload checks them first): ``TooLargeDetail``
  with the limit / null;
- anything else: INTERNAL, null detail.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from plagcheck.config import LimitSettings
from plagcheck.engine.models import Branch, ErrorCode, PlagcheckError

CORRUPT_PDF = "CORRUPT_PDF"
PARSE_ERROR = "pdf_parse_error"  # reason of the engine's INTERNAL when pdfplumber fails
INTERNAL = ErrorCode.INTERNAL.value
# Contract UnreadableTextDetail.branch: the engine's "other" branch is judged on English
# function words (ARCHITECTURE §5.2), named "en" in the contract.
BRANCHES = {Branch.VIETNAMESE: "vi", Branch.OTHER: "en"}
RATIOS = ("valid", "accented", "function_words", "glued")
DIGITS = 4


@dataclass(frozen=True, slots=True)
class Failure:
    error_code: str
    error_detail: dict[str, Any] | None


def failure_of(exc: PlagcheckError, limits: LimitSettings) -> Failure:
    code, reason, report = exc.error_code, exc.reason, exc.report
    if code is ErrorCode.SCANNED_PDF:
        detail: dict[str, Any] = {"reason": reason}
        if report is not None:
            if report.pages:
                detail["pages"] = report.pages
            detail["scan_like_pages"] = report.scan_like_pages
            detail["pages_without_text"] = report.pages_without_text
        return Failure(code.value, detail)
    if code is ErrorCode.UNREADABLE_TEXT:
        detail = {"reason": reason}
        kept = report.kept if report is not None else None
        if kept is not None:
            detail["branch"] = BRANCHES[kept.branch]
            ratios = kept.ratios()
            detail["ratios"] = {
                name: round(value, DIGITS) for name in RATIOS if (value := ratios[name]) is not None
            }
        return Failure(code.value, detail)
    if code is ErrorCode.TOO_LARGE:
        limit = limits.max_pages if reason == "too_many_pages" else limits.max_file_bytes
        return Failure(code.value, {"reason": reason, "limit": limit})
    if code is ErrorCode.ENCRYPTED_PDF:
        return Failure(code.value, None)
    if code is ErrorCode.INTERNAL and reason == PARSE_ERROR:
        return Failure(CORRUPT_PDF, None)
    return Failure(INTERNAL, None)
