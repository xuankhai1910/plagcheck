"""The API contract draft (docs/api/openapi-v0.json) is a valid OpenAPI 3.1 document."""

from __future__ import annotations

import json
from pathlib import Path

from openapi_spec_validator import validate

SPEC = Path(__file__).parents[2] / "docs" / "api" / "openapi-v0.json"


def test_openapi_draft_is_valid_3_1() -> None:
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    assert spec["openapi"].startswith("3.1")
    validate(spec)


def test_version_is_in_the_changelog() -> None:
    version = json.loads(SPEC.read_text(encoding="utf-8"))["info"]["version"]
    assert f"| {version} |" in SPEC.with_name("API-v0.md").read_text(encoding="utf-8")
