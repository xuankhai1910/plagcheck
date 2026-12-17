"""PLAN M4 T1: the minimal end-to-end flow on the integration stack (make test-int).

POST /v1/checks -> worker (extract, match, render) -> check.completed webhook signed, received
in the compose network -> report.pdf / highlight.pdf downloadable. The numbers equal a direct
check_document() on the same input; the submission never reaches the corpus, the disk after
its check, the logs or the database as text.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import subprocess
import time
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pdfplumber
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from plagcheck.config import Settings
from plagcheck.engine.pipeline import (
    PIPELINE_VERSION,
    check_document,
    index_pdf,
    index_pdf_with_layout,
)
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.report.model import ReportData, build
from plagcheck.service.checks import run_check
from plagcheck.service.corpus import load_retriever
from plagcheck.service.db.models import Check, CheckResult, OutboxEvent
from plagcheck.service.db.repositories import create_client
from plagcheck.service.db.session import make_sessionmaker
from plagcheck.service.idempotency import params_sha256
from plagcheck.service.ids import new_check_id
from plagcheck.service.storage import HIGHLIGHT, REPORT, LocalStorage
from tests.fixtures.report_case import check_texts
from tests.support.contract import errors
from tests.support.signature import verify

pytestmark = pytest.mark.integration

INT_DIR = Path(os.environ.get("INT_DIR", "storage/int"))
CORPUS = INT_DIR / "corpus"
SUBMISSION = INT_DIR / "check" / "check.pdf"
API = f"http://127.0.0.1:{os.environ.get('API_PORT', '18000')}"
RECEIVER = f"http://127.0.0.1:{os.environ.get('RECEIVER_PORT', '18080')}"
PROJECT = "plagcheck-int"
CHECK_ID = re.compile(r"^chk_[0-9A-HJKMNP-TV-Z]{26}$")
WEBHOOK_DEADLINE_S = 60


@dataclass(frozen=True, slots=True)
class Client:
    key: str
    secret: str
    hook_path: str


def settings() -> Settings:
    return Settings(_env_file=None)


@pytest.fixture(scope="module")
def client() -> Client:
    """A client of the integration database whose webhooks go to the receiver."""
    if not SUBMISSION.is_file():
        pytest.skip("run through make test-int (it generates storage/int)")
    name = f"it-{uuid.uuid4().hex[:8]}"
    engine = create_engine(settings().infra.database_url.get_secret_value())
    try:
        with make_sessionmaker(engine).begin() as session:
            new = create_client(session, name, webhook_url=f"http://receiver:8080/hook/{name}")
    finally:
        engine.dispose()
    assert new.webhook_secret is not None
    return Client(new.api_key, new.webhook_secret, f"/hook/{name}")


def submit(key: str | None, request_id: str, **form: str) -> httpx.Response:
    headers = {"X-API-Key": key} if key else {}
    with SUBMISSION.open("rb") as f:
        return httpx.post(
            f"{API}/v1/checks",
            headers=headers,
            data={"request_id": request_id, **form},
            files={"file": ("bài nộp.pdf", f, "application/pdf")},
            timeout=30,
        )


def received(path: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = httpx.get(f"{RECEIVER}/events", timeout=5).json()
    return [e for e in events if e["path"] == path]


def wait_for_webhook(path: str, check_id: str) -> dict[str, Any]:
    """The first webhook of ``check_id`` (the module's tests share one client)."""
    deadline = time.monotonic() + WEBHOOK_DEADLINE_S
    while time.monotonic() < deadline:
        for event in received(path):
            if json.loads(base64.b64decode(event["body"]))["check_id"] == check_id:
                return event
        time.sleep(0.5)
    pytest.fail(f"no webhook within {WEBHOOK_DEADLINE_S} s")


def docker(*args: str) -> str:
    out = subprocess.run(
        ["docker", "compose", "-p", PROJECT, *args], capture_output=True, check=True
    )
    return out.stdout.decode("utf-8", errors="replace")


def corpus_listing() -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(CORPUS.iterdir())}


def leaks(blob: str) -> list[str]:
    """Sentences (or long pieces) of the submission found in ``blob``: raw, or as JSON would
    escape them."""
    found = []
    for paragraph in check_texts():
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
            piece = sentence.strip()[:60]
            if len(piece) < 25:
                continue
            escaped = json.dumps(piece)[1:-1]
            if piece in blob or escaped in blob:
                found.append(piece)
    return found


def report_numbers(pdf: bytes) -> list[tuple[int, str]]:
    """``[n] Nguồn <id>`` headings of report.pdf's passage list, in order."""
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        text = "\n".join(page.extract_text() or "" for page in doc.pages)
    found = re.findall(r"\[(\d+)\]\s*Nguồn\s+(\S+)", unicodedata.normalize("NFC", text))
    return [(int(n), ref) for n, ref in found]


def test_status_moves_forward_to_done(client: Client) -> None:
    """GET /v1/checks/{id} polled while the check runs: states only move forward
    (queued -> extracting -> matching -> rendering -> done), every body valid."""
    order = ["queued", "extracting", "matching", "rendering", "done"]
    check_id = submit(client.key, f"req-{uuid.uuid4().hex}").json()["check_id"]
    seen: list[str] = []
    deadline = time.monotonic() + WEBHOOK_DEADLINE_S
    while time.monotonic() < deadline and (not seen or seen[-1] != "done"):
        body = httpx.get(f"{API}/v1/checks/{check_id}", headers={"X-API-Key": client.key}).json()
        assert errors("Check", body) == []
        if not seen or seen[-1] != body["status"]:
            seen.append(body["status"])
        assert (body["summary"] is None) == (body["status"] != "done")
        time.sleep(0.05)
    assert seen[-1] == "done" and len(seen) >= 2, seen
    assert [order.index(s) for s in seen] == sorted({order.index(s) for s in seen}), seen


def reference() -> tuple[ReportData, Any]:
    """The same check run directly with the engine (host, same corpus files and submission)."""
    s = settings()
    corpus = [index_pdf(p, p.stem, s) for p in sorted(CORPUS.glob("*.pdf"))]
    retriever = InMemoryRetriever(corpus, s.retrieval)
    doc, layout = index_pdf_with_layout(SUBMISSION, "ref", s)
    result = check_document(doc, retriever, s)
    report = build(result, layout, retriever.document, s, "x", datetime.now(UTC), PIPELINE_VERSION)
    return report, result


def test_api_key_is_required(client: Client) -> None:
    assert submit(None, "no-key").status_code == 401
    assert submit("wrong-key", "bad-key").status_code == 401
    body = submit(None, "no-key").json()
    assert body["error_code"] == "UNAUTHORIZED" and set(body) == {
        "error_code",
        "message",
        "error_detail",
    }


def test_end_to_end(client: Client) -> None:
    corpus_before = corpus_listing()
    response = submit(client.key, f"req-{uuid.uuid4().hex}", title="Đồ án thử")
    assert response.status_code == 202, response.text
    accepted = response.json()
    check_id = accepted["check_id"]
    assert CHECK_ID.match(check_id) and accepted["status"] == "queued"

    # Webhook received in the compose network, signature verified independently of webhook.py.
    event = wait_for_webhook(client.hook_path, check_id)
    raw = base64.b64decode(event["body"])
    headers = {k.lower(): v for k, v in event["headers"].items()}
    assert verify(client.secret, headers["x-timestamp"], headers["x-signature"], raw)
    payload = json.loads(raw)
    assert payload["type"] == "check.completed" and payload["check_id"] == check_id
    assert payload["event_id"].startswith("evt_") and payload["api_version"]
    assert payload["files"] == {
        "report": f"/v1/checks/{check_id}/report.pdf",
        "highlight": f"/v1/checks/{check_id}/highlight.pdf",
        "result": f"/v1/checks/{check_id}/result",
    }

    # Files downloadable.
    for name in ("report", "highlight"):
        got = httpx.get(f"{API}{payload['files'][name]}", headers={"X-API-Key": client.key})
        assert got.status_code == 200 and got.content.startswith(b"%PDF")
        assert got.headers["content-type"] == "application/pdf"
    other = httpx.get(f"{API}{payload['files']['report']}", headers={"X-API-Key": "x"})
    assert other.status_code == 401

    # Status and result (T4): valid against the contract with no extra key, the webhook's
    # summary, passages numbered as the [n] of report.pdf, no text.
    key = {"X-API-Key": client.key}
    status = httpx.get(f"{API}/v1/checks/{check_id}", headers=key).json()
    assert errors("Check", status) == []
    assert status["status"] == "done" and status["summary"] == payload["summary"]
    assert status["files"] == payload["files"] and status["expires_at"] == payload["expires_at"]
    got = httpx.get(f"{API}{payload['files']['result']}", headers=key)
    assert got.status_code == 200 and errors("CheckResult", got.json()) == []
    body = got.json()
    assert body["check_id"] == check_id and body["summary"] == payload["summary"]
    assert leaks(json.dumps(body, ensure_ascii=False)) == []
    pdf = httpx.get(f"{API}{payload['files']['report']}", headers=key).content
    assert report_numbers(pdf) == [(p["number"], p["source_ref"]) for p in body["passages"]]

    # Same numbers as the engine called directly (engine frozen at m2.11).
    report, result = reference()
    assert len(body["passages"]) == len(report.passages) > 0
    summary = payload["summary"]
    assert summary["extractor"] == "pdfplumber" == result.document.stats.extractor.value
    assert summary["pages_without_text"] == result.document.stats.pages_without_text
    assert summary["word_coverage"] == round(result.stats.word_coverage, 4)
    assert summary["sentence_ratio"] == round(result.stats.sentence_ratio, 4)
    assert summary["documents_compared"] == result.corpus_size == 2
    assert summary["word_coverage"] > 0.2  # the case copies two sources: not a vacuous pass

    engine = create_engine(settings().infra.database_url.get_secret_value())
    try:
        with Session(engine) as session:
            row = session.get(Check, check_id)
            stored = session.get(CheckResult, check_id)
            events = session.scalars(
                select(OutboxEvent).where(OutboxEvent.id == payload["event_id"])
            ).all()
            assert row is not None and stored is not None and len(events) == 1
            assert row.status == "done" and row.pipeline_version == "m2.11"
            assert row.expires_at is not None and row.finished_at is not None
            assert stored.summary["passages"] == len(report.passages) > 0
            assert events[0].delivered_at is not None and events[0].attempts == 1
            # No text of the submission in what the database keeps (PLAN M4-Q1).
            blob = json.dumps(
                [stored.matches, stored.summary, events[0].payload, row.params],
                ensure_ascii=False,
            )
            assert leaks(blob) == []
            assert not re.search(r'"[a-z_]*text"\s*:', json.dumps(stored.matches))
    finally:
        engine.dispose()

    # The submission is gone from the disk; the corpus did not change.
    uploads = docker("exec", "-T", "worker", "ls", "-1", "/var/lib/plagcheck/uploads")
    assert f"{check_id}.pdf" not in uploads
    assert corpus_listing() == corpus_before
    # No sentence of the submission in the logs of the run.
    logs = docker("logs", "--no-color", "api", "worker", "worker-io")
    assert "check_completed" in logs  # the logs were read at all
    assert leaks(logs) == []


def test_run_check_in_process_leaves_the_corpus_alone(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker's core with a corpus retriever of this process: state() unchanged."""
    monkeypatch.setenv("PLAGCHECK_CORPUS__DIR", str(CORPUS))
    monkeypatch.setenv("PLAGCHECK_INFRA__STORAGE_DIR", str(tmp_path / "storage"))
    s = settings()
    retriever = load_retriever(s)
    before, ids = retriever.state(), retriever.doc_ids
    storage = LocalStorage(s)
    engine = create_engine(s.infra.database_url.get_secret_value())
    sessions = make_sessionmaker(engine)
    check_id = new_check_id()
    with sessions.begin() as session:
        client_id = session.execute(text("SELECT max(id) FROM api_clients")).scalar_one()
        session.add(
            Check(
                id=check_id,
                request_id=f"inproc-{check_id}",
                client_id=client_id,
                status="queued",
                sha256="0" * 64,
                params_sha256=params_sha256(),
                params={},
            )
        )
    upload = storage.upload_path(check_id)
    upload.parent.mkdir(parents=True)
    shutil.copyfile(SUBMISSION, upload)

    def fake_render(report: ReportData, submitted: Path, out: Path, _: Settings) -> None:
        assert submitted == upload and submitted.is_file()
        (out / REPORT).write_bytes(b"%PDF-")
        (out / HIGHLIGHT).write_bytes(b"%PDF-")

    try:
        with capture_logs() as logs:
            run_check(
                check_id,
                sessions=sessions,
                retriever=retriever,
                settings=s,
                storage=storage,
                render=fake_render,
            )
        with sessions() as session:
            row = session.get(Check, check_id)
            assert row is not None and row.status == "done"
    finally:
        engine.dispose()
    assert retriever.state() == before and retriever.doc_ids == ids == ("A", "B")
    assert check_id not in retriever.doc_ids
    assert not upload.exists()
    assert leaks(json.dumps(logs, ensure_ascii=False, default=str)) == []
