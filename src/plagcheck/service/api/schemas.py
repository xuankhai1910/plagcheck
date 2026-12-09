"""Request / response models of the HTTP API (docs/api/openapi-v0.json)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

# info.version of docs/api/openapi-v0.json; a unit test keeps the two equal (docs/ is not in the
# runtime image, so the API cannot read the file).
API_VERSION = "0.2.1"

CheckStatus = Literal["queued", "extracting", "matching", "rendering", "done", "failed"]


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "down"] | None = None
    queue: Literal["ok", "down"] | None = None
    api_version: str | None = None  # only status is required by the contract
    pipeline_version: str | None = None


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
