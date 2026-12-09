"""Response models of the HTTP API (docs/api/openapi-v0.json)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

# info.version of docs/api/openapi-v0.json; a unit test keeps the two equal (docs/ is not in the
# runtime image, so the API cannot read the file).
API_VERSION = "0.2.1"


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "down"] | None = None
    queue: Literal["ok", "down"] | None = None
    api_version: str
    pipeline_version: str
