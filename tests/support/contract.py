"""Validate API bodies against components.schemas of docs/api/openapi-v0.json (PLAN M4 T4).

``strict`` closes every object schema of the contract that declares ``properties`` and says
nothing about extra keys (``additionalProperties: false``): the contract does not forbid extra
keys, but a key it does not name in a body of this service (a leftover internal field, a text
field) is a bug.
Not for schemas built with ``allOf`` (the webhook events): each closed part would reject the
other's keys.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

SPEC = Path(__file__).parents[2] / "docs" / "api" / "openapi-v0.json"


def spec() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SPEC.read_text(encoding="utf-8"))
    return data


def _close(schema: Any) -> None:
    if isinstance(schema, dict):
        if "properties" in schema and "additionalProperties" not in schema:
            schema["additionalProperties"] = False
        for value in schema.values():
            _close(value)
    elif isinstance(schema, list):
        for value in schema:
            _close(value)


def validator(name: str, *, strict: bool = True) -> Draft202012Validator:
    """Validator of ``components.schemas.<name>``; refs resolve within the contract."""
    components = copy.deepcopy(spec()["components"])
    if strict:
        _close(components["schemas"])
    root = {"$ref": f"#/components/schemas/{name}", "components": components}
    Draft202012Validator.check_schema(root)
    return Draft202012Validator(root)


def errors(name: str, body: Any) -> list[str]:
    """Messages of every violation (empty: valid), with the path of each."""
    return [
        f"{'/'.join(str(p) for p in e.absolute_path)}: {e.message}"
        for e in validator(name).iter_errors(body)
    ]
