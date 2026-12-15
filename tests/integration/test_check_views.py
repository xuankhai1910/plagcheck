"""PLAN M4 T4 in process, against a database of its own: GET /v1/checks/{id} and
GET /v1/checks/{id}/result on rows in every state.

- bodies valid against the contract with no extra key (``tests/support/contract.py``);
- ``/result``: 409 NOT_READY while queued / processing, 409 CHECK_FAILED, 410 EXPIRED after
  expires_at, 404 for another client's check, 410 for a result stored before T4;
- expiry by the database clock: an app host clock a day ahead does not expire a result (the
  same rule as the sweeper; PLAN T7 (b), done here for every route that checks expiry).

The real worker's bodies (numbers of report.pdf, summary of the webhook) are tested on the
stack in test_check_flow.py.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from plagcheck.service.api import app as app_module
from plagcheck.service.api.schemas import RESULT_FORMAT
from plagcheck.service.db.models import Check, CheckResult
from plagcheck.service.idempotency import params_sha256
from plagcheck.service.ids import new_check_id
from plagcheck.service.storage import LocalStorage
from tests.integration.test_idempotency import Api, api
from tests.support.contract import errors

pytestmark = pytest.mark.integration

__all__ = ["api"]  # the fixture

SUMMARY = {
    "word_coverage": 0.1234,
    "sentence_ratio": 0.2,
    "level": "medium",
    "matched_sources": 1,
    "documents_compared": 2,
    "pages_without_text": 0,
    "extractor": "pdfplumber",
    "verbatim_coverage": 0.1,
    "near_verbatim_coverage": 0.0234,
    # kept for the report, not in the contract's Summary
    "pages_unreadable": 0,
    "code_detection": "rules",
    "passages": 1,
}
RESULT = {
    "format": RESULT_FORMAT,
    "excluded_words": {"cover": 120, "references": 300},
    "sources": [
        {
            "number": 1,
            "source_ref": "A",
            "color": "#ffd54f",
            "grouped_as_other": False,
            "coverage": 0.123,
            "words": 40,
            "sentences": 3,
            "passages": 1,
        }
    ],
    "passages": [
        {
            "number": 1,
            "source_ref": "A",
            "color": "#ffd54f",
            "check_pages": [2],
            "words": 40,
            "similarity": 0.95,
            "label": "verbatim",
            "matches": [{"check_page": 2, "source_page": 5, "sim": 0.95, "label": "verbatim"}],
        }
    ],
}
SCANNED = {"reason": "image_pages", "pages": 10, "scan_like_pages": 9, "pages_without_text": 9}


def add(
    api: Api,
    status: str,
    *,
    key: str = "k1",
    expires_in: timedelta | None = None,
    error: tuple[str, dict[str, Any] | None] | None = None,
    result: dict[str, Any] | None = None,
) -> str:
    """A row in ``status``; when done, its check_results row and two files on disk."""
    check_id = new_check_id()
    with Session(api.engine) as session, session.begin():
        session.add(
            Check(
                id=check_id,
                request_id=f"v-{check_id}",
                client_id=api.client_ids[key],
                status=status,
                sha256="0" * 64,
                params_sha256=params_sha256(),
                params={},
                error_code=error[0] if error else None,
                error_detail=error[1] if error else None,
                pipeline_version="m2.11" if status == "done" else None,
            )
        )
        session.flush()
        session.execute(
            text(
                "UPDATE checks SET finished_at = now(),"
                " expires_at = now() + CAST(:expires AS interval) WHERE id = :id"
            ),
            {"expires": expires_in, "id": check_id},
        )
        if status == "done":
            folder = LocalStorage(api.settings).result_dir(check_id, date(2026, 12, 15))
            folder.mkdir(parents=True)
            for name in ("report", "highlight"):
                (folder / f"{name}.pdf").write_bytes(b"%PDF-1.7\n")
            session.add(
                CheckResult(
                    check_id=check_id,
                    word_coverage=SUMMARY["word_coverage"],
                    sentence_ratio=SUMMARY["sentence_ratio"],
                    verbatim_coverage=SUMMARY["verbatim_coverage"],
                    near_verbatim_coverage=SUMMARY["near_verbatim_coverage"],
                    level=SUMMARY["level"],
                    matched_sources=SUMMARY["matched_sources"],
                    summary=SUMMARY,
                    matches=RESULT if result is None else result,
                    report_path=str(folder / "report.pdf"),
                    highlight_path=str(folder / "highlight.pdf"),
                )
            )
    return check_id


def get(api: Api, path: str, key: str = "k1") -> Any:
    with TestClient(api.app) as http:
        return http.get(path, headers={"X-API-Key": api.keys.get(key, key)})


def contract_summary() -> dict[str, Any]:
    return {
        k: v
        for k, v in SUMMARY.items()
        if k not in ("pages_unreadable", "code_detection", "passages")
    }


def test_done_check_and_its_result(api: Api) -> None:
    check_id = add(api, "done", expires_in=timedelta(days=7))
    got = get(api, f"/v1/checks/{check_id}")
    assert got.status_code == 200 and errors("Check", got.json()) == []
    body = got.json()
    assert body["status"] == "done" and body["pipeline_version"] == "m2.11"
    assert body["summary"] == contract_summary()
    assert body["files"] == {
        "report": f"/v1/checks/{check_id}/report.pdf",
        "highlight": f"/v1/checks/{check_id}/highlight.pdf",
        "result": f"/v1/checks/{check_id}/result",
    }
    result = get(api, f"/v1/checks/{check_id}/result")
    assert result.status_code == 200 and errors("CheckResult", result.json()) == []
    stored = {k: v for k, v in RESULT.items() if k != "format"}
    assert result.json() == {"check_id": check_id, "summary": contract_summary(), **stored}
    assert get(api, body["files"]["report"]).status_code == 200


@pytest.mark.parametrize("status", ["queued", "extracting", "matching", "rendering"])
def test_not_done_yet(api: Api, status: str) -> None:
    check_id = add(api, status)
    got = get(api, f"/v1/checks/{check_id}")
    assert got.status_code == 200 and errors("Check", got.json()) == []
    assert (got.json()["status"], got.json()["summary"], got.json()["files"]) == (
        status,
        None,
        None,
    )
    result = get(api, f"/v1/checks/{check_id}/result")
    assert (result.status_code, result.json()["error_code"]) == (409, "NOT_READY")


@pytest.mark.parametrize("detail", [SCANNED, None], ids=["scanned", "internal"])
def test_failed_check(api: Api, detail: dict[str, Any] | None) -> None:
    code = "SCANNED_PDF" if detail else "INTERNAL"
    check_id = add(api, "failed", error=(code, detail))
    got = get(api, f"/v1/checks/{check_id}")
    assert got.status_code == 200 and errors("Check", got.json()) == []
    body = got.json()
    assert (body["error_code"], body["error_detail"]) == (code, detail)
    assert (body["summary"], body["files"]) == (None, None)
    result = get(api, f"/v1/checks/{check_id}/result")
    assert (result.status_code, result.json()["error_code"]) == (409, "CHECK_FAILED")


def test_expired_check_keeps_its_summary(api: Api) -> None:
    check_id = add(api, "done", expires_in=-timedelta(seconds=1))
    got = get(api, f"/v1/checks/{check_id}")
    assert got.status_code == 200 and errors("Check", got.json()) == []
    assert got.json()["files"] is None and got.json()["summary"] == contract_summary()
    for path in ("result", "report.pdf", "highlight.pdf"):
        gone = get(api, f"/v1/checks/{check_id}/{path}")
        assert (gone.status_code, gone.json()["error_code"]) == (410, "EXPIRED"), path


def test_another_clients_check_is_not_found(api: Api) -> None:
    check_id = add(api, "done", key="k2", expires_in=timedelta(days=7))
    for path in ("", "/result", "/report.pdf"):
        got = get(api, f"/v1/checks/{check_id}{path}")
        assert (got.status_code, got.json()["error_code"]) == (404, "NOT_FOUND"), path
    assert get(api, f"/v1/checks/{check_id}", key="k2").status_code == 200


def test_unknown_and_malformed_ids(api: Api) -> None:
    assert get(api, f"/v1/checks/{new_check_id()}/result").status_code == 404
    assert get(api, "/v1/checks/not-an-id").status_code == 404
    assert get(api, f"/v1/checks/{new_check_id()}", key="nobody").status_code == 401


def test_result_stored_before_t4_is_not_served(api: Api) -> None:
    """check_results.matches of T1 (no "format"): another shape, answered as gone."""
    old = {"sources": [{"number": 1, "source_id": "A", "tenths": 5}], "passages": []}
    check_id = add(api, "done", expires_in=timedelta(days=7), result=old)
    got = get(api, f"/v1/checks/{check_id}/result")
    assert (got.status_code, got.json()["error_code"]) == (410, "EXPIRED")


def test_expiry_follows_the_database_clock(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    """Expiry is compared with the database's now(), not the API host's clock: a host clock
    a day ahead must not expire the files or the result of a check that has an hour left.
    Only code reading this module's ``datetime`` is covered. (expires_at itself is still
    written with the worker's clock: proposal under PLAN T7.)"""

    class AheadClock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> AheadClock:
            return cls.fromtimestamp(time.time() + 86400, tz)

    monkeypatch.setattr(app_module, "datetime", AheadClock, raising=False)
    check_id = add(api, "done", expires_in=timedelta(hours=1))
    assert get(api, f"/v1/checks/{check_id}").json()["files"] is not None
    for path in ("result", "report.pdf", "highlight.pdf"):
        assert get(api, f"/v1/checks/{check_id}/{path}").status_code == 200, path
