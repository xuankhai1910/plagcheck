"""Request / response models of the HTTP API (docs/api/openapi-v0.json)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

# info.version of docs/api/openapi-v0.json; a unit test keeps the two equal (docs/ is not in the
# runtime image, so the API cannot read the file).
API_VERSION = "0.2.4"

CheckStatus = Literal["queued", "extracting", "matching", "rendering", "done", "failed"]
Level = Literal["low", "medium", "high"]
MatchLabel = Literal["verbatim", "near_verbatim"]

# Summary fields of the contract (check_results.summary also keeps pages_unreadable,
# code_detection and passages for the report).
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
# check_results.matches written before T4 (format 1) has no "format" key and another shape.
RESULT_FORMAT = 2


def files_of(check_id: str) -> dict[str, str]:
    """``files`` of a done, unexpired check (GET /v1/checks/{id}, check.completed)."""
    base = f"/v1/checks/{check_id}"
    return {
        "report": f"{base}/report.pdf",
        "highlight": f"{base}/highlight.pdf",
        "result": f"{base}/result",
    }


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "down"] | None = None
    queue: Literal["ok", "down"] | None = None
    api_version: str | None = None  # only status is required by the contract
    pipeline_version: str | None = None


class CheckForm(BaseModel):
    """Text fields of POST /v1/checks (CheckRequest without the file); limits as the contract."""

    request_id: str = Field(min_length=1, max_length=200)
    title: str | None = Field(None, max_length=500)
    author_name: str | None = Field(None, max_length=200)
    file_name: str | None = Field(None, max_length=255)
    sources: list[str] = Field(default_factory=list)
    exclude_external_ids: list[str] = Field(default_factory=list)


FORM_LISTS = frozenset({"sources", "exclude_external_ids"})

# POST /v1/checks reads its multipart body itself (api/upload.py), so FastAPI cannot derive the
# request body: it is declared here, equal to components.schemas.CheckRequest of the contract (a
# unit test compares them).
CHECK_REQUEST: dict[str, Any] = {
    "type": "object",
    "required": ["file", "request_id"],
    "properties": {
        "file": {
            "type": "string",
            "format": "binary",
            "description": "PDF, at most 50 MiB and 400 pages (config: limits.max_file_bytes, "
            "limits.max_pages).",
        },
        "request_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 200,
            "description": "Client id of this request; idempotency key, unique per API client "
            "(D1).",
        },
        "title": {
            "type": "string",
            "maxLength": 500,
            "description": "Shown in report.pdf section 1. Not stored after RESULT_TTL.",
        },
        "author_name": {
            "type": "string",
            "maxLength": 200,
            "description": "Shown in report.pdf section 1. Not stored after RESULT_TTL.",
        },
        "file_name": {
            "type": "string",
            "maxLength": 255,
            "description": "Original file name, UTF-8 (NFC or NFD accepted); defaults to the "
            "multipart file name. Not stored after RESULT_TTL.",
        },
        "sources": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Source codes to compare against (e.g. thesis, paper, textbook). Empty "
            "or missing: all (D6). Until the corpus store exists (M3) codes are validated but "
            "every code compares against the whole corpus.",
        },
        "exclude_external_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Corpus documents to leave out (e.g. an earlier version of the same "
            "work).",
        },
    },
}
CHECK_REQUEST_BODY: dict[str, Any] = {
    "required": True,
    "content": {
        "multipart/form-data": {
            "schema": {"$ref": "#/components/schemas/CheckRequest"},
            "encoding": {"file": {"contentType": "application/pdf"}},
        }
    },
}


class Error(BaseModel):
    error_code: str
    message: str
    error_detail: dict[str, Any] | None = None


class CheckAccepted(BaseModel):
    check_id: str
    request_id: str
    status: CheckStatus


class ApiError(Exception):
    """A request error answered as ``Error`` with ``status``."""

    def __init__(
        self,
        status: int,
        error_code: str,
        message: str,
        error_detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.body = Error(error_code=error_code, message=message, error_detail=error_detail)


# --- GET /v1/checks/{id} and /result (PLAN M4 T4, D3, D11) ---------------------------------------


class Summary(BaseModel):
    word_coverage: float
    sentence_ratio: float
    level: Level
    matched_sources: int
    documents_compared: int
    pages_without_text: int
    extractor: Literal["pdfplumber", "pdftotext"]
    verbatim_coverage: float | None = None
    near_verbatim_coverage: float | None = None


class CheckFiles(BaseModel):
    report: str | None = None
    highlight: str | None = None
    result: str | None = None


class CheckView(BaseModel):
    """``Check`` of the contract; optional fields are answered as null."""

    check_id: str
    request_id: str
    status: CheckStatus
    created_at: datetime
    finished_at: datetime | None = None
    expires_at: datetime | None = None
    error_code: str | None = None
    error_detail: dict[str, Any] | None = None
    summary: Summary | None = None
    files: CheckFiles | None = None
    pipeline_version: str | None = None


class ResultMatch(BaseModel):
    check_page: int
    check_sentence: int | None = None
    source_page: int
    source_sentence: int | None = None
    sim: float
    label: MatchLabel


class ResultSource(BaseModel):
    number: int
    source_ref: str
    display_name: str | None = None
    source_code: str | None = None
    kind: Literal["internal", "external", "internet"] | None = None
    visibility: Literal["public", "private"] | None = None
    color: str
    grouped_as_other: bool | None = None
    coverage: float
    words: int
    sentences: int
    passages: int


class ResultPassage(BaseModel):
    number: int
    source_ref: str
    color: str
    check_pages: list[int]
    words: int
    similarity: float
    label: MatchLabel
    matches: list[ResultMatch]


class CheckResult(BaseModel):
    """``CheckResult`` of the contract, answered without null fields (its optional fields are
    not nullable). No text: the text is in report.pdf (D3)."""

    check_id: str
    summary: Summary
    excluded_words: dict[str, int] | None = None
    sources: list[ResultSource]
    passages: list[ResultPassage]
