"""Streaming upload of POST /v1/checks (PLAN M4 T2, contract D2).

FastAPI parses a whole multipart body before any dependency runs, so a keyless 50 MiB upload
used to be read in full before its 401 (measured: 20 MiB pulled for a 20 MiB body). Here:

- ``UploadGuard`` (pure ASGI middleware) answers 401 (X-API-Key) and 413 (Content-Length)
  before the body is touched, and hands the client id found to the route in ``scope["state"]``.
- ``receive_form`` streams the body through python-multipart's parser into a ``.part`` file,
  counting bytes, so a chunked upload (no Content-Length) stops at the limit too.
- ``inspect_pdf`` refuses what D2 refuses at submission: 415 NOT_PDF, 422 ENCRYPTED_PDF,
  413 too many pages.

Every error removes the ``.part`` file; nothing here writes to the database.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from email.header import decode_header, make_header
from pathlib import Path
from typing import IO, Any, cast
from urllib.parse import unquote

import anyio.to_thread
import pdfplumber
import structlog
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfplumber.utils.exceptions import PdfminerException
from python_multipart.multipart import MultipartParser, parse_options_header
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from plagcheck.config import LimitSettings
from plagcheck.engine.extract.plumber import quiet_pdfminer
from plagcheck.service.api.schemas import ApiError
from plagcheck.service.db.repositories import client_by_key

log = structlog.get_logger(__name__)

FILE_FIELD = "file"
STATE_CLIENT_ID = "client_id"  # key in scope["state"]: the authenticated api_clients.id
PDF_MAGIC = b"%PDF-"
HEADER_BYTES = 1024  # readers accept the header anywhere in the first KiB
FEED_BYTES = 1024 * 1024  # body bytes handed to the parser (in a thread) at a time

_FILENAME_STAR = re.compile(rb"""filename\*\s*=\s*"?([^";]*)""", re.IGNORECASE)


def invalid(field: str, message: str = "missing or invalid field") -> ApiError:
    return ApiError(400, "VALIDATION_ERROR", message, {"fields": [field]})


def too_large(limit: int, actual: int) -> ApiError:
    return ApiError(
        413,
        "TOO_LARGE",
        "file larger than the limit",
        {"reason": "file_too_large", "limit": limit, "actual": actual},
    )


class UploadGuard:
    """401 / 413 for the upload ``routes`` before the body is read (pure ASGI: no buffering)."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        routes: frozenset[tuple[str, str]],
        lookup: Callable[[str], int | None],
        limits: LimitSettings,
    ) -> None:
        self.app = app
        self.routes = routes
        self.lookup = lookup  # X-API-Key -> api_clients.id; blocking, run in a thread
        self.limits = limits

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or (scope["method"], scope["path"]) not in self.routes:
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        key = headers.get("x-api-key")
        client_id = await anyio.to_thread.run_sync(self.lookup, key) if key else None
        if client_id is None:
            error = ApiError(401, "UNAUTHORIZED", "missing or wrong X-API-Key")
            await _reply(error, scope, receive, send)
            return
        length = headers.get("content-length", "")
        if (
            length.isdigit()
            and int(length) > self.limits.max_file_bytes + self.limits.max_form_bytes
        ):
            await _reply(too_large(self.limits.max_file_bytes, int(length)), scope, receive, send)
            return
        scope.setdefault("state", {})[STATE_CLIENT_ID] = client_id
        await self.app(scope, receive, send)


def client_lookup(sessions: sessionmaker[Session]) -> Callable[[str], int | None]:
    def lookup(key: str) -> int | None:
        with sessions() as db:
            found = client_by_key(db, key)
            return None if found is None else found.id

    return lookup


async def _reply(error: ApiError, scope: Scope, receive: Receive, send: Send) -> None:
    response = JSONResponse(error.body.model_dump(), status_code=error.status)
    await response(scope, receive, send)


@dataclass(frozen=True, slots=True)
class Received:
    """The multipart body: text fields (every value, in order) and the PDF written to disk."""

    fields: dict[str, list[str]]
    file_name: str | None  # multipart file name, NFC
    size: int
    sha256: str
    head: bytes  # first HEADER_BYTES of the file


def _rfc5987(value: bytes) -> str | None:
    """``utf-8''%E1%BB%93.pdf`` (filename*, sent by .NET next to an ASCII filename)."""
    charset, _, rest = value.partition(b"'")
    _, sep, encoded = rest.partition(b"'")
    if not sep:
        return None
    try:
        return unquote(
            encoded.decode("ascii"), encoding=charset.decode("ascii") or "utf-8", errors="strict"
        )
    except (LookupError, UnicodeError):
        return None


def _plain(value: bytes) -> str:
    """Raw UTF-8 (browsers, httpx), else Latin-1; RFC 2047 ``=?utf-8?B?...?=`` decoded."""
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError:
        text = value.decode("latin-1")
    if text.startswith("=?") and text.endswith("?="):
        try:
            return str(make_header(decode_header(text)))
        except (LookupError, UnicodeError, ValueError):
            return text
    return text


def content_disposition(raw: bytes) -> tuple[str | None, str | None]:
    """(field name, file name in NFC) of a part's Content-Disposition; ``filename*`` wins."""
    _, params = parse_options_header(raw)
    name = params.get(b"name")
    star = _FILENAME_STAR.search(raw)
    file_name = _rfc5987(star.group(1)) if star else None
    if file_name is None and b"filename" in params:
        file_name = _plain(params[b"filename"])
    return (
        None if name is None else name.decode("utf-8", errors="replace"),
        None if file_name is None else unicodedata.normalize("NFC", file_name),
    )


class _Collector:
    """python-multipart callbacks: text parts in memory (capped), the file part to ``dest``."""

    def __init__(self, dest: Path, limits: LimitSettings) -> None:
        self.dest = dest
        self.limits = limits
        self.fields: dict[str, list[str]] = {}
        self.parts = 0
        self.file_parts = 0
        self.size = 0
        self.form_bytes = 0
        self.digest = hashlib.sha256()
        self.head = bytearray()
        self.file_name: str | None = None
        self.ended = False
        self.out: IO[bytes] | None = None
        self._header_field = bytearray()
        self._header_value = bytearray()
        self._disposition = b""
        self._name: str | None = None
        self._value = bytearray()

    def callbacks(self) -> dict[str, Callable[..., None]]:
        return {
            "on_part_begin": self._part_begin,
            "on_header_field": self._header_field_data,
            "on_header_value": self._header_value_data,
            "on_header_end": self._header_end,
            "on_headers_finished": self._headers_finished,
            "on_part_data": self._part_data,
            "on_part_end": self._part_end,
            "on_end": self._end,
        }

    def _part_begin(self) -> None:
        self.parts += 1
        if self.parts > self.limits.max_form_parts:
            raise invalid("body", "too many multipart parts")
        self._disposition = b""
        self._name = None
        self._value.clear()

    def _header_field_data(self, data: bytes, start: int, end: int) -> None:
        self._header_field += data[start:end]

    def _header_value_data(self, data: bytes, start: int, end: int) -> None:
        self._header_value += data[start:end]

    def _header_end(self) -> None:
        if bytes(self._header_field).strip().lower() == b"content-disposition":
            self._disposition = bytes(self._header_value).strip()
        self._header_field.clear()
        self._header_value.clear()

    def _headers_finished(self) -> None:
        name, file_name = content_disposition(self._disposition)
        if name is None:
            raise invalid("body", "multipart part without a name")
        self._name = name
        if name == FILE_FIELD:
            if self.file_parts:
                raise invalid(FILE_FIELD, "more than one file")
            self.file_parts = 1
            self.file_name = file_name
            self.dest.parent.mkdir(parents=True, exist_ok=True)
            self.out = self.dest.open("xb")

    def _part_data(self, data: bytes, start: int, end: int) -> None:
        chunk = data[start:end]
        if self._name == FILE_FIELD:
            assert self.out is not None
            self.size += len(chunk)
            if self.size > self.limits.max_file_bytes:
                raise too_large(self.limits.max_file_bytes, self.size)
            if len(self.head) < HEADER_BYTES:
                self.head += chunk[: HEADER_BYTES - len(self.head)]
            self.digest.update(chunk)
            self.out.write(chunk)
            return
        self.form_bytes += len(chunk)
        if self.form_bytes > self.limits.max_form_bytes:
            raise invalid(self._name or "body", "form fields larger than the limit")
        self._value += chunk

    def _part_end(self) -> None:
        if self._name == FILE_FIELD:
            self.close()
            return
        assert self._name is not None
        try:
            text = self._value.decode("utf-8")
        except UnicodeDecodeError:
            raise invalid(self._name, "field is not UTF-8") from None
        self.fields.setdefault(self._name, []).append(text)

    def _end(self) -> None:
        self.ended = True

    def close(self) -> None:
        if self.out is not None:
            self.out.close()
            self.out = None

    def discard(self) -> None:
        self.close()
        self.dest.unlink(missing_ok=True)

    def result(self) -> Received:
        return Received(
            fields=self.fields,
            file_name=self.file_name,
            size=self.size,
            sha256=self.digest.hexdigest(),
            head=bytes(self.head),
        )


async def receive_form(request: Request, dest: Path, limits: LimitSettings) -> Received:
    """Stream the multipart body; the file part goes to ``dest``, removed on any error.

    Never holds more than FEED_BYTES of the body in memory, and stops reading as soon as the
    file passes ``limits.max_file_bytes`` (Content-Length or chunked alike).
    """
    kind, params = parse_options_header(request.headers.get("content-type"))
    boundary = params.get(b"boundary")
    if kind != b"multipart/form-data" or not boundary:
        raise invalid("body", "expected multipart/form-data")
    collector = _Collector(dest, limits)
    parser = MultipartParser(boundary, cast(Any, collector.callbacks()))
    pending = bytearray()
    try:
        try:
            async for chunk in request.stream():
                pending += chunk
                if len(pending) >= FEED_BYTES:
                    await anyio.to_thread.run_sync(parser.write, bytes(pending))
                    pending.clear()
        except ClientDisconnect:
            raise invalid("body", "client disconnected") from None
        if pending:
            await anyio.to_thread.run_sync(parser.write, bytes(pending))
        parser.finalize()
        collector.close()
        if not collector.ended:
            raise invalid("body", "truncated multipart body")
        if not collector.file_parts:
            raise invalid(FILE_FIELD)
    except BaseException:
        collector.discard()
        raise
    return collector.result()


def _password_error(exc: BaseException) -> bool:
    cause = exc.args[0] if isinstance(exc, PdfminerException) and exc.args else exc
    return isinstance(cause, PDFPasswordIncorrect)


def inspect_pdf(path: Path, head: bytes, limits: LimitSettings) -> None:
    """415 NOT_PDF, 422 ENCRYPTED_PDF (user password), 413 too many pages (D2). Blocking: run
    in a thread. A PDF the parser cannot open is let through: the worker answers it (TẠM)."""
    if PDF_MAGIC not in head:
        raise ApiError(415, "NOT_PDF", "the file is not a PDF")
    quiet_pdfminer()
    try:
        with pdfplumber.open(path) as doc:
            pages = len(doc.pages)
    except Exception as exc:
        if _password_error(exc):
            raise ApiError(422, "ENCRYPTED_PDF", "the PDF needs a password") from None
        log.info("upload_not_parsed", error=type(exc).__name__)
        return
    if pages > limits.max_pages:
        raise ApiError(
            413,
            "TOO_LARGE",
            "more pages than the limit",
            {"reason": "too_many_pages", "limit": limits.max_pages, "actual": pages},
        )
