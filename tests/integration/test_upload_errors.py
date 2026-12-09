"""PLAN M4 T2 on the integration stack (make test-int): upload errors leave nothing behind.

- Over real TCP to the dockerised api: a keyless 20 MiB upload gets a readable 401 (the app
  answers without reading the body; the client must still see the status, not a reset).
- In process against the integration database: every submission error (400 / 413 / 415 /
  422) writes no ``checks`` row and leaves no file; a .NET-style NFD file name is stored NFC.
"""

from __future__ import annotations

import base64
import os
import unicodedata
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from plagcheck.config import Settings
from plagcheck.service.api import app as api_app
from plagcheck.service.db.models import Check
from plagcheck.service.db.repositories import create_client
from plagcheck.service.db.session import make_sessionmaker

pytestmark = pytest.mark.integration

API = f"http://127.0.0.1:{os.environ.get('API_PORT', '18000')}"
MIB = 1024 * 1024
NFD_NAME = unicodedata.normalize("NFD", "Đồ án tốt nghiệp - Thuỷ.pdf")


class _Celery:
    """Records send_task instead of queueing: the in-process uploads live in a temp folder the
    dockerised worker cannot see."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, list[Any]]] = []

    def send_task(self, name: str, args: list[Any]) -> None:
        self.sent.append((name, args))


@pytest.fixture(scope="module")
def key() -> str:
    engine = create_engine(Settings(_env_file=None).infra.database_url.get_secret_value())
    try:
        with make_sessionmaker(engine).begin() as session:
            return create_client(session, f"upload-{uuid.uuid4().hex[:8]}").api_key
    finally:
        engine.dispose()


@pytest.fixture
def storage(tmp_path: Path) -> Path:
    return tmp_path / "storage"


@pytest.fixture
def celery(monkeypatch: pytest.MonkeyPatch) -> _Celery:
    fake = _Celery()
    monkeypatch.setattr(api_app, "create_celery", lambda _settings: fake)
    return fake


@pytest.fixture
def client(storage: Path, celery: _Celery) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, infra={"storage_dir": storage}, limits={"max_pages": 2})  # type: ignore[arg-type]
    with TestClient(api_app.create_app(settings)) as test_client:
        yield test_client


def rows(request_id: str) -> list[Check]:
    engine = create_engine(Settings(_env_file=None).infra.database_url.get_secret_value())
    try:
        with Session(engine) as session:
            return list(session.scalars(select(Check).where(Check.request_id == request_id)))
    finally:
        engine.dispose()


def files(storage: Path) -> list[Path]:
    return [p for p in storage.rglob("*") if p.is_file()]


def test_keyless_large_upload_over_tcp_gets_a_readable_401() -> None:
    body = b"%PDF-1.4\n" + b"0" * (20 * MIB)
    response = httpx.post(
        f"{API}/v1/checks",
        data={"request_id": f"tcp-{uuid.uuid4().hex}"},
        files={"file": ("a.pdf", body, "application/pdf")},
        timeout=60,
    )
    assert response.status_code == 401
    assert response.json()["error_code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    ("make", "status", "code"),
    [
        (lambda pdfs: b"PK\x03\x04" * 400, 415, "NOT_PDF"),
        (lambda pdfs: pdfs["encrypted"].read_bytes(), 422, "ENCRYPTED_PDF"),
        (lambda pdfs: pdfs["blank_40"].read_bytes(), 413, "TOO_LARGE"),
    ],
    ids=["not-pdf", "encrypted", "too-many-pages"],
)
def test_refused_file_writes_no_row_and_no_file(
    client: TestClient,
    key: str,
    storage: Path,
    synthetic_pdfs: dict[str, Path],
    make: Any,
    status: int,
    code: str,
) -> None:
    request_id = f"err-{uuid.uuid4().hex}"
    response = client.post(
        "/v1/checks",
        headers={"X-API-Key": key},
        data={"request_id": request_id},
        files={"file": ("a.pdf", make(synthetic_pdfs), "application/pdf")},
    )
    assert response.status_code == status
    assert response.json()["error_code"] == code
    assert rows(request_id) == []
    assert files(storage) == []


def test_invalid_form_writes_no_row_and_no_file(
    client: TestClient, key: str, storage: Path
) -> None:
    request_id = f"err-{uuid.uuid4().hex}"
    response = client.post(
        "/v1/checks",
        headers={"X-API-Key": key},
        data={"request_id": request_id, "sources": "web"},
        files={"file": ("a.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "UNKNOWN_SOURCE"
    assert rows(request_id) == []
    assert files(storage) == []


def test_dotnet_nfd_file_name_is_stored_nfc(
    client: TestClient,
    key: str,
    storage: Path,
    celery: _Celery,
    synthetic_pdfs: dict[str, Path],
) -> None:
    """Content-Disposition as .NET MultipartFormDataContent writes it, name in NFD."""
    request_id = f"nfd-{uuid.uuid4().hex}"
    pdf = synthetic_pdfs["owner_password"].read_bytes()
    boundary = "dotnetBoundary"
    encoded = base64.b64encode(NFD_NAME.encode()).decode()
    disposition = (
        f'form-data; name=file; filename="=?utf-8?B?{encoded}?="; '
        f"filename*=utf-8''{quote(NFD_NAME, safe='')}"
    )
    body = (
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=request_id\r\n\r\n"
            f"{request_id}\r\n--{boundary}\r\nContent-Type: application/pdf\r\n"
            f"Content-Disposition: {disposition}\r\n\r\n"
        ).encode()
        + pdf
        + f"\r\n--{boundary}--\r\n".encode()
    )
    response = client.post(
        "/v1/checks",
        headers={"X-API-Key": key, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        content=body,
    )
    assert response.status_code == 202, response.text
    check_id = response.json()["check_id"]
    [row] = rows(request_id)
    assert row.file_name == unicodedata.normalize("NFC", NFD_NAME)
    assert [p.name for p in files(storage)] == [f"{check_id}.pdf"]
    assert celery.sent == [("plagcheck.check", [check_id])]

    replay = client.post(
        "/v1/checks",
        headers={"X-API-Key": key, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        content=body,
    )
    assert replay.status_code == 200
    assert replay.json()["check_id"] == check_id
    assert [p.name for p in files(storage)] == [f"{check_id}.pdf"]  # the replay's copy is gone
    assert len(celery.sent) == 1
