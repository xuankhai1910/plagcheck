"""GET /v1/health and the version constants (PLAN M4 T0)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from plagcheck.config import Settings
from plagcheck.engine.pipeline import PIPELINE_VERSION
from plagcheck.service.api.app import create_app
from plagcheck.service.api.schemas import API_VERSION

SPEC = Path(__file__).parents[2] / "docs" / "api" / "openapi-v0.json"


def spec() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SPEC.read_text(encoding="utf-8"))
    return data


def test_api_version_is_the_contract_version() -> None:
    assert spec()["info"]["version"] == API_VERSION


def test_health_returns_versions_without_key() -> None:
    client = TestClient(create_app(Settings(_env_file=None)))
    response = client.get("/v1/health")  # no X-API-Key: health is public (security: [])
    assert response.status_code == 200
    body = response.json()
    assert body == {"status": "ok", "api_version": API_VERSION, "pipeline_version": "m2.11"}
    assert PIPELINE_VERSION == "m2.11"


def test_health_body_fits_the_contract_schema() -> None:
    schema = spec()["components"]["schemas"]["Health"]
    body = TestClient(create_app(Settings(_env_file=None))).get("/v1/health").json()
    assert set(schema["required"]) <= set(body)
    assert set(body) <= set(schema["properties"])
    for key, value in body.items():
        prop = schema["properties"][key]
        assert isinstance(value, str)
        if "enum" in prop:
            assert value in prop["enum"]
