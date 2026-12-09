"""Request / response models of the HTTP API (docs/api/openapi-v0.json)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# info.version of docs/api/openapi-v0.json; a unit test keeps the two equal (docs/ is not in the
# runtime image, so the API cannot read the file).
API_VERSION = "0.2.2"

CheckStatus = Literal["queued", "extracting", "matching", "rendering", "done", "failed"]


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
