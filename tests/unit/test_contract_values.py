"""The contract states config defaults in prose; pin them so neither drifts alone (PLAN M4 T0).

Changing a default in config.py needs a contract version bump and a changelog line
(docs/api/API-v0.md §4), and the other way round.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

from plagcheck.config import Settings

SPEC = Path(__file__).parents[2] / "docs" / "api" / "openapi-v0.json"
UNIT_S = {"s": 1, "m": 60, "h": 3600}


def spec() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SPEC.read_text(encoding="utf-8"))
    return data


def webhook_descriptions() -> list[str]:
    hooks = spec()["webhooks"]
    assert set(hooks) == {"check.completed", "check.failed", "document.indexed", "document.failed"}
    return [str(h["post"]["description"]) for h in hooks.values()]


def test_result_ttl_matches_the_contract() -> None:
    text = spec()["components"]["schemas"]["Check"]["properties"]["expires_at"]["description"]
    days = re.search(r"default (\d+) days", text)
    assert days is not None
    assert timedelta(days=int(days.group(1))) == Settings(_env_file=None).retention.result_ttl


def test_webhook_timeout_retries_and_skew_match_the_contract() -> None:
    webhook = Settings(_env_file=None).webhook
    for text in webhook_descriptions():
        timeout = re.search(r"timeout \((\d+) s\)", text)
        assert timeout is not None and float(timeout.group(1)) == webhook.timeout_s
        retries = re.search(r"retry after (.+?), then given up", text)
        assert retries is not None
        delays = [int(n) * UNIT_S[u] for n, u in re.findall(r"(\d+) ([smh])\b", retries.group(1))]
        assert tuple(delays) == webhook.retry_backoff_s
        skew = re.search(r"X-Timestamp\| > (\d+) s", text)
        assert skew is not None and int(skew.group(1)) == webhook.max_clock_skew_s


def test_form_part_limit_matches_the_contract() -> None:
    text = spec()["paths"]["/v1/checks"]["post"]["responses"]["400"]["description"]
    parts = re.search(r"more than (\d+) multipart parts", text)
    assert parts is not None
    assert int(parts.group(1)) == Settings(_env_file=None).limits.max_form_parts
