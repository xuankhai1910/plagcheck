"""POST /v1/checks upload checks (PLAN M4 T2, contract D2), without a database.

The real app runs with a stubbed key lookup; every case here is answered before the check row
would be written. Body bytes pulled by the app are counted at the ASGI ``receive`` boundary:
401 / 413-by-Content-Length must pull none, a chunked upload must stop near the limit, and no
error may leave a file under the storage folder.
"""

from __future__ import annotations

import asyncio
import base64
import json
import unicodedata
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pdfplumber
import pytest
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from plagcheck.config import Settings
from plagcheck.service.api.app import _form, create_app
from plagcheck.service.api.schemas import ApiError
from plagcheck.service.api.upload import FEED_BYTES, content_disposition, inspect_pdf

KEY = "good-key"
CLIENT_ID = 7
BOUNDARY = b"plagcheckBoundary42"
MIB = 1024 * 1024
SPEC = Path(__file__).parents[2] / "docs" / "api" / "openapi-v0.json"
NFD_NAME = unicodedata.normalize("NFD", "Đồ án tốt nghiệp - Hoà.pdf")
PDF = b"%PDF-1.4\n" + b"0" * 2000  # magic only: enough for the cases refused before parsing


def lookup(key: str) -> int | None:
    return CLIENT_ID if key == KEY else None


def make_settings(storage: Path, **limits: int) -> Settings:
    return Settings(
        _env_file=None,
        infra={"storage_dir": storage},  # type: ignore[arg-type]
        limits=limits,  # type: ignore[arg-type]
    )


class Counted:
    """ASGI wrapper counting the body bytes the app pulls through ``receive``."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.pulled = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def counting() -> Message:
            message = await receive()
            self.pulled += len(message.get("body", b""))
            return message

        await self.app(scope, counting, send)


def part(disposition: bytes, content: bytes) -> bytes:
    return (
        b"--"
        + BOUNDARY
        + b"\r\nContent-Disposition: "
        + disposition
        + b"\r\n\r\n"
        + content
        + b"\r\n"
    )


def field(name: str, value: str) -> bytes:
    return part(b'form-data; name="' + name.encode() + b'"', value.encode())


def file_part(content: bytes, name: bytes = b'filename="a.pdf"') -> bytes:
    return part(b'form-data; name="file"; ' + name, content)


def multipart(*parts: bytes) -> bytes:
    return b"".join(parts) + b"--" + BOUNDARY + b"--\r\n"


HEADERS = {"Content-Type": "multipart/form-data; boundary=" + BOUNDARY.decode()}


def post(
    app: ASGIApp, content: bytes | AsyncIterator[bytes], key: str | None = KEY, **headers: str
) -> httpx.Response:
    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            sent = {**HEADERS, **headers, **({"X-API-Key": key} if key else {})}
            return await client.post("/v1/checks", content=content, headers=sent)

    return asyncio.run(go())


def leftovers(storage: Path) -> list[Path]:
    return [p for p in storage.rglob("*") if p.is_file()]


@pytest.fixture
def storage(tmp_path: Path) -> Path:
    return tmp_path / "storage"


def app_for(storage: Path, **limits: int) -> Counted:
    return Counted(create_app(make_settings(storage, **limits), lookup=lookup))


def error(response: httpx.Response) -> dict[str, Any]:
    body: dict[str, Any] = response.json()
    assert set(body) == {"error_code", "message", "error_detail"}
    return body


# --- before the body: X-API-Key and Content-Length ----------------------------------------


@pytest.mark.parametrize("key", [None, "wrong-key"])
def test_upload_without_a_valid_key_is_401_before_any_body_byte(
    storage: Path, key: str | None
) -> None:
    app = app_for(storage)
    body = multipart(field("request_id", "r1"), file_part(PDF + b"0" * (20 * MIB)))
    response = post(app, body, key=key)
    assert response.status_code == 401
    assert error(response)["error_code"] == "UNAUTHORIZED"
    assert app.pulled == 0
    assert leftovers(storage) == []


def test_content_length_over_the_limit_is_413_before_any_body_byte(storage: Path) -> None:
    app = app_for(storage, max_file_bytes=MIB, max_form_bytes=1024)
    body = multipart(field("request_id", "r1"), file_part(PDF + b"0" * (3 * MIB)))
    response = post(app, body)
    assert response.status_code == 413
    detail = error(response)
    assert detail["error_code"] == "TOO_LARGE"
    assert detail["error_detail"] == {"reason": "file_too_large", "limit": MIB, "actual": len(body)}
    assert app.pulled == 0


def test_chunked_upload_stops_reading_at_the_limit(storage: Path) -> None:
    app = app_for(storage, max_file_bytes=MIB)
    total = 16 * MIB
    chunk = 64 * 1024

    async def stream() -> AsyncIterator[bytes]:  # no Content-Length: Transfer-Encoding chunked
        yield (
            field("request_id", "r1")
            + b"--"
            + BOUNDARY
            + b'\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
        )
        yield PDF
        for _ in range(total // chunk):
            yield b"0" * chunk
        yield b"\r\n--" + BOUNDARY + b"--\r\n"

    response = post(app, stream())
    assert response.status_code == 413
    detail = error(response)["error_detail"]
    assert detail["reason"] == "file_too_large"
    assert detail["limit"] == MIB
    assert detail["actual"] > MIB  # bytes received when the read stopped
    assert app.pulled <= MIB + FEED_BYTES + 2 * chunk + 4096
    assert leftovers(storage) == []


# --- the file: 415 / 422 / 413 pages ---------------------------------------------------------


def test_not_a_pdf_is_415(storage: Path) -> None:
    app = app_for(storage)
    response = post(app, multipart(field("request_id", "r1"), file_part(b"PK\x03\x04 zip" * 300)))
    assert response.status_code == 415
    assert error(response)["error_code"] == "NOT_PDF"
    assert leftovers(storage) == []


def test_password_protected_pdf_is_422(storage: Path, synthetic_pdfs: dict[str, Path]) -> None:
    app = app_for(storage)
    pdf = synthetic_pdfs["encrypted"].read_bytes()
    response = post(app, multipart(field("request_id", "r1"), file_part(pdf)))
    assert response.status_code == 422
    assert error(response)["error_code"] == "ENCRYPTED_PDF"
    assert leftovers(storage) == []


def test_too_many_pages_is_413_with_the_page_count(
    storage: Path, synthetic_pdfs: dict[str, Path]
) -> None:
    path = synthetic_pdfs["blank_40"]
    with pdfplumber.open(path) as doc:
        pages = len(doc.pages)
    assert pages > 2
    app = app_for(storage, max_pages=2)
    response = post(app, multipart(field("request_id", "r1"), file_part(path.read_bytes())))
    assert response.status_code == 413
    body = error(response)
    assert body["error_code"] == "TOO_LARGE"
    assert body["error_detail"] == {"reason": "too_many_pages", "limit": 2, "actual": pages}
    assert leftovers(storage) == []


def test_owner_password_only_passes_inspection(synthetic_pdfs: dict[str, Path]) -> None:
    path = synthetic_pdfs["owner_password"]
    inspect_pdf(path, path.read_bytes()[:1024], Settings(_env_file=None).limits)


def test_pdf_the_parser_cannot_open_is_left_to_the_worker(tmp_path: Path) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(PDF)
    inspect_pdf(path, PDF[:1024], Settings(_env_file=None).limits)  # no ApiError


def test_magic_after_the_first_kib_is_not_a_pdf(tmp_path: Path) -> None:
    path = tmp_path / "late.pdf"
    path.write_bytes(b" " * 1024 + PDF)
    with pytest.raises(ApiError) as caught:
        inspect_pdf(path, path.read_bytes()[:1024], Settings(_env_file=None).limits)
    assert caught.value.status == 415


# --- the form ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "fields"),
    [
        (multipart(field("request_id", "r1")), ["file"]),
        (multipart(field("request_id", "r1"), file_part(PDF), file_part(PDF)), ["file"]),
        (multipart(file_part(PDF)), ["request_id"]),
        (multipart(field("request_id", ""), file_part(PDF)), ["request_id"]),
        (
            multipart(field("request_id", "r1"), field("title", "x" * 501), file_part(PDF)),
            ["title"],
        ),
        (multipart(field("request_id", "x" * 201), file_part(PDF)), ["request_id"]),
        (multipart(part(b"form-data", b"v"), file_part(PDF)), ["body"]),
        (field("request_id", "r1") + file_part(PDF), ["body"]),  # no closing boundary
        (multipart(part(b'form-data; name="title"', b"\xff\xfe"), file_part(PDF)), ["title"]),
    ],
    ids=[
        "no-file",
        "two-files",
        "no-request-id",
        "empty-request-id",
        "title-too-long",
        "request-id-too-long",
        "part-without-name",
        "truncated",
        "not-utf8",
    ],
)
def test_invalid_form_is_400_with_the_field_names(
    storage: Path, content: bytes, fields: list[str]
) -> None:
    response = post(app_for(storage), content)
    assert response.status_code == 400
    body = error(response)
    assert body["error_code"] == "VALIDATION_ERROR"
    assert body["error_detail"] == {"fields": fields}
    assert leftovers(storage) == []


def test_body_that_is_not_multipart_is_400(storage: Path) -> None:
    response = post(
        app_for(storage), b'{"request_id": "r1"}', **{"Content-Type": "application/json"}
    )
    assert response.status_code == 400
    assert error(response)["error_detail"] == {"fields": ["body"]}


def test_too_many_parts_is_400(storage: Path) -> None:
    sources = [field("sources", "thesis") for _ in range(5)]
    response = post(
        app_for(storage, max_form_parts=4),
        multipart(field("request_id", "r1"), *sources, file_part(PDF)),
    )
    assert response.status_code == 400
    assert error(response)["error_detail"] == {"fields": ["body"]}
    assert leftovers(storage) == []


@pytest.mark.parametrize(("parts", "code"), [(64, "UNKNOWN_SOURCE"), (65, "VALIDATION_ERROR")])
def test_default_part_limit_is_64_with_the_file(storage: Path, parts: int, code: str) -> None:
    """request_id + file + (parts - 2) sources, the last one unknown: 64 parts get past the
    part limit (and stop at UNKNOWN_SOURCE), 65 are refused while streaming."""
    assert Settings(_env_file=None).limits.max_form_parts == 64
    sources = [field("sources", "thesis") for _ in range(parts - 3)] + [field("sources", "web")]
    response = post(
        app_for(storage), multipart(field("request_id", "r1"), *sources, file_part(PDF))
    )
    assert response.status_code == 400
    body = error(response)
    assert body["error_code"] == code
    if code == "VALIDATION_ERROR":
        assert body["error_detail"] == {"fields": ["body"]}
    assert leftovers(storage) == []


def test_repeated_scalar_fields_are_400_naming_each(storage: Path) -> None:
    response = post(
        app_for(storage),
        multipart(
            field("request_id", "r1"),
            field("title", "a"),
            field("request_id", "r1"),
            field("title", "b"),
            field("author_name", "c"),
            field("unknown", "x"),
            field("unknown", "y"),
            file_part(PDF),
        ),
    )
    assert response.status_code == 400
    body = error(response)
    assert body["error_code"] == "VALIDATION_ERROR"
    assert body["error_detail"] == {"fields": ["request_id", "title"]}
    assert leftovers(storage) == []


def test_text_fields_over_the_form_limit_are_400(storage: Path) -> None:
    response = post(
        app_for(storage, max_form_bytes=100),
        multipart(field("request_id", "r1"), field("author_name", "x" * 150), file_part(PDF)),
    )
    assert response.status_code == 400
    assert error(response)["error_detail"] == {"fields": ["author_name"]}


def test_unknown_source_is_400_and_leaves_no_file(storage: Path) -> None:
    response = post(
        app_for(storage),
        multipart(field("request_id", "r1"), field("sources", "web"), file_part(PDF)),
    )
    assert response.status_code == 400
    body = error(response)
    assert body["error_code"] == "UNKNOWN_SOURCE"
    assert body["error_detail"] == {"sources": ["web"]}
    assert leftovers(storage) == []


def test_client_disconnect_mid_upload_removes_the_partial_file(storage: Path) -> None:
    app = create_app(make_settings(storage), lookup=lookup)
    head = (
        field("request_id", "r1")
        + b"--"
        + BOUNDARY
        + b'\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
    )
    messages: list[Message] = [
        {"type": "http.request", "body": head + PDF + b"0" * (2 * FEED_BYTES), "more_body": True},
        {"type": "http.disconnect"},
    ]
    sent: list[Message] = []

    async def receive() -> Message:
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/checks",
        "raw_path": b"/v1/checks",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"x-api-key", KEY.encode()),
            (b"content-type", HEADERS["Content-Type"].encode()),
            (b"transfer-encoding", b"chunked"),
        ],
        "client": ("127.0.0.1", 1),
        "server": ("t", 80),
    }
    asyncio.run(app(scope, receive, send))
    assert sent[0]["status"] == 400
    assert leftovers(storage) == []


def test_form_drops_empty_optionals_and_keeps_every_list_item() -> None:
    form = _form({"request_id": ["a"], "title": [""], "sources": ["thesis", "paper"]})
    assert form.request_id == "a"
    assert form.title is None
    assert form.sources == ["thesis", "paper"]


def test_form_refuses_a_repeated_scalar_even_with_equal_values() -> None:
    with pytest.raises(ApiError) as caught:
        _form({"request_id": ["a", "a"], "file_name": ["x", "y"], "sources": ["a", "b"]})
    assert caught.value.status == 400
    assert caught.value.body.error_detail == {"fields": ["file_name", "request_id"]}


# --- file names --------------------------------------------------------------------------------


def test_dotnet_file_name_star_wins_and_is_nfc() -> None:
    """MultipartFormDataContent.Add(content, "file", name) sends an RFC 2047 filename and an
    RFC 5987 filename*; the name may come NFD from macOS."""
    encoded = base64.b64encode(NFD_NAME.encode()).decode()
    raw = (
        f'form-data; name=file; filename="=?utf-8?B?{encoded}?="; '
        f"filename*=utf-8''{quote(NFD_NAME, safe='')}"
    ).encode()
    assert content_disposition(raw) == ("file", unicodedata.normalize("NFC", NFD_NAME))


def test_raw_utf8_file_name_is_nfc() -> None:
    raw = b'form-data; name="file"; filename="' + NFD_NAME.encode() + b'"'
    assert content_disposition(raw) == ("file", unicodedata.normalize("NFC", NFD_NAME))


def test_rfc2047_file_name_alone_is_decoded() -> None:
    encoded = base64.b64encode("hoà.pdf".encode()).decode()
    raw = f'form-data; name="file"; filename="=?utf-8?B?{encoded}?="'.encode()
    assert content_disposition(raw) == ("file", "hoà.pdf")


def test_part_without_file_name() -> None:
    assert content_disposition(b'form-data; name="title"') == ("title", None)


# --- contract ----------------------------------------------------------------------------------


def test_request_body_is_the_contract_check_request() -> None:
    contract = json.loads(SPEC.read_text(encoding="utf-8"))
    generated = create_app(Settings(_env_file=None), lookup=lookup).openapi()
    op = generated["paths"]["/v1/checks"]["post"]
    assert op["requestBody"] == contract["paths"]["/v1/checks"]["post"]["requestBody"]
    schemas = generated["components"]["schemas"]
    assert schemas["CheckRequest"] == contract["components"]["schemas"]["CheckRequest"]
    assert op["security"] == [{"ApiKey": []}]
