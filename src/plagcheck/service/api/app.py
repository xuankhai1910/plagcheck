"""FastAPI application (ARCHITECTURE.md §3.1, contract docs/api/openapi-v0.json).

Loading the settings here fails fast on a bad configuration, e.g. results inside the corpus
folder (PLAN M4-Q2). The API never reads the corpus: checks are queued for the worker.
"""

# No "from __future__ import annotations": FastAPI resolves the Annotated dependencies of the
# routes defined inside create_app at definition time.

import hashlib
import unicodedata
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import structlog
from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from plagcheck.config import Settings, get_settings
from plagcheck.engine.pipeline import PIPELINE_VERSION
from plagcheck.service.api.schemas import API_VERSION, ApiError, CheckAccepted, Error, Health
from plagcheck.service.db.models import ApiClient, Check, CheckResult
from plagcheck.service.db.repositories import client_by_key
from plagcheck.service.db.session import make_engine, make_sessionmaker
from plagcheck.service.idempotency import params_sha256
from plagcheck.service.ids import new_check_id
from plagcheck.service.storage import LocalStorage
from plagcheck.service.worker.app import create_celery

log = structlog.get_logger(__name__)

CHUNK = 1024 * 1024
PDF_MAGIC = b"%PDF-"
HEADER_BYTES = 1024  # readers accept the header anywhere in the first KiB
CHECK_ID = r"^chk_[0-9A-HJKMNP-TV-Z]{26}$"
CheckIdParam = Annotated[str, PathParam(pattern=CHECK_ID)]

api_key_header = APIKeyHeader(name="X-API-Key", scheme_name="ApiKey", auto_error=False)


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": Error} for code in codes}


def _nfc(text: str | None) -> str | None:
    return None if text is None else unicodedata.normalize("NFC", text)


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title="Swantech Plagiarism Check Service",
        version=API_VERSION,
        docs_url=None,
        redoc_url=None,
    )
    engine = make_engine(settings)
    sessions = make_sessionmaker(engine)
    storage = LocalStorage(settings)
    celery = create_celery(settings)
    app.state.settings = settings

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(exc.body.model_dump(), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        if any(e["loc"][0] == "path" for e in exc.errors()):  # malformed id: no such check
            return JSONResponse(
                Error(error_code="NOT_FOUND", message="unknown id").model_dump(), status_code=404
            )
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors()})
        body = Error(
            error_code="VALIDATION_ERROR",
            message="missing or invalid field",
            error_detail={"fields": fields},
        )
        return JSONResponse(body.model_dump(), status_code=400)

    def session() -> Iterator[Session]:
        with sessions() as s:
            yield s

    def client(
        key: Annotated[str | None, Depends(api_key_header)],
        db: Annotated[Session, Depends(session)],
    ) -> ApiClient:
        found = client_by_key(db, key) if key else None
        if found is None:
            raise ApiError(401, "UNAUTHORIZED", "missing or wrong X-API-Key")
        return found

    @app.get(
        "/v1/health",
        tags=["ops"],
        operation_id="health",
        response_model_exclude_none=True,
        responses={503: {"model": Health}},  # degraded: answered from T10 on
    )
    def health() -> Health:
        """Liveness and versions; DB / queue probes come with PLAN M4 T10."""
        return Health(status="ok", api_version=API_VERSION, pipeline_version=PIPELINE_VERSION)

    @app.post(
        "/v1/checks",
        tags=["checks"],
        operation_id="createCheck",
        status_code=202,
        response_model=CheckAccepted,
        responses={200: {"model": CheckAccepted}, **_errors(400, 401, 409, 413, 415, 422)},
    )
    def create_check(
        caller: Annotated[ApiClient, Depends(client)],
        db: Annotated[Session, Depends(session)],
        file: Annotated[UploadFile, File()],
        request_id: Annotated[str, Form(min_length=1, max_length=200)],
        title: Annotated[str | None, Form(max_length=500)] = None,
        author_name: Annotated[str | None, Form(max_length=200)] = None,
        file_name: Annotated[str | None, Form(max_length=255)] = None,
        sources: Annotated[list[str] | None, Form()] = None,
        exclude_external_ids: Annotated[list[str] | None, Form()] = None,
    ) -> Any:
        unknown = sorted(set(sources or ()) - set(settings.corpus.source_codes))
        if unknown:
            raise ApiError(400, "UNKNOWN_SOURCE", "unknown source code", {"sources": unknown})
        check_id = new_check_id()
        upload = storage.upload_path(check_id)
        digest = _save(file, upload)
        params = {
            "title": _nfc(title),
            "author_name": _nfc(author_name),
            "sources": [_nfc(s) for s in sources or ()],
            "exclude_external_ids": [_nfc(s) for s in exclude_external_ids or ()],
        }
        p_hash = params_sha256(**params)  # type: ignore[arg-type]
        row = Check(
            id=check_id,
            request_id=request_id,
            client_id=caller.id,
            status="queued",
            file_name=_nfc(file_name or file.filename),
            sha256=digest,
            params_sha256=p_hash,
            params=params,
        )
        try:
            existing = _earlier(db, caller.id, request_id)
            if existing is None:
                db.add(row)
                db.commit()
        except IntegrityError:  # the same request_id raced in: answer like a replay
            db.rollback()
            existing = _earlier(db, caller.id, request_id)
        if existing is not None:
            upload.unlink(missing_ok=True)
            if (existing.sha256, existing.params_sha256) != (digest, p_hash):
                raise ApiError(
                    409, "REQUEST_ID_CONFLICT", "request_id used with another file or parameters"
                )
            accepted = CheckAccepted(
                check_id=existing.id,
                request_id=request_id,
                status=existing.status,  # type: ignore[arg-type]
            )
            return JSONResponse(accepted.model_dump(), status_code=200)
        try:
            celery.send_task("plagcheck.check", args=[check_id])
        except Exception as exc:  # the row stays queued; the outbox / sweep of T6 re-sends
            log.error("enqueue_failed", check_id=check_id, error=type(exc).__name__)
        log.info("check_queued", check_id=check_id, client_id=caller.id)
        return CheckAccepted(check_id=check_id, request_id=request_id, status="queued")

    def _file(name: str, caller: ApiClient, db: Session, check_id: str) -> FileResponse:
        row = db.get(Check, check_id)
        if row is None or row.client_id != caller.id:
            raise ApiError(404, "NOT_FOUND", "unknown check")
        if row.status == "failed":
            raise ApiError(409, "CHECK_FAILED", "the check failed: no file")
        if row.status != "done":
            raise ApiError(409, "NOT_READY", "the check is not done yet")
        result = db.get(CheckResult, check_id)
        path = getattr(result, f"{name}_path", None) if result is not None else None
        expired = row.expires_at is not None and row.expires_at <= datetime.now(UTC)
        if expired or path is None or not Path(path).is_file():
            raise ApiError(410, "EXPIRED", "the file was deleted after RESULT_TTL")
        return FileResponse(path, media_type="application/pdf", filename=f"{name}.pdf")

    pdf_responses: dict[int | str, dict[str, Any]] = {
        200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
        **_errors(401, 404, 409, 410),
    }

    @app.get(
        "/v1/checks/{check_id}/report.pdf",
        tags=["checks"],
        operation_id="getReport",
        response_class=FileResponse,
        responses=pdf_responses,
    )
    def report(
        check_id: CheckIdParam,
        caller: Annotated[ApiClient, Depends(client)],
        db: Annotated[Session, Depends(session)],
    ) -> FileResponse:
        return _file("report", caller, db, check_id)

    @app.get(
        "/v1/checks/{check_id}/highlight.pdf",
        tags=["checks"],
        operation_id="getHighlight",
        response_class=FileResponse,
        responses=pdf_responses,
    )
    def highlight(
        check_id: CheckIdParam,
        caller: Annotated[ApiClient, Depends(client)],
        db: Annotated[Session, Depends(session)],
    ) -> FileResponse:
        return _file("highlight", caller, db, check_id)

    def openapi() -> dict[str, Any]:
        """FastAPI documents a 422 HTTPValidationError on every route with parameters; this API
        answers validation errors with 400 VALIDATION_ERROR / 404 NOT_FOUND instead."""
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            for item in schema["paths"].values():
                for op in item.values():
                    generic = op["responses"].get("422", {}).get("content", {})
                    ref = generic.get("application/json", {}).get("schema", {}).get("$ref", "")
                    if ref.endswith("/HTTPValidationError"):
                        del op["responses"]["422"]
            for name in ("HTTPValidationError", "ValidationError"):
                schema["components"]["schemas"].pop(name, None)
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app


def _earlier(db: Session, client_id: int, request_id: str) -> Check | None:
    return db.scalar(
        select(Check).where(Check.client_id == client_id, Check.request_id == request_id)
    )


def _save(file: UploadFile, dest: Path) -> str:
    """Copy the upload to ``dest`` in chunks; sha256 of the bytes. Not a PDF -> 415 (nothing
    kept). Size / page limits and encryption: PLAN M4 T2."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    head = b""
    with dest.open("wb") as out:
        while chunk := file.file.read(CHUNK):
            if len(head) < HEADER_BYTES:
                head += chunk[: HEADER_BYTES - len(head)]
            digest.update(chunk)
            out.write(chunk)
    if PDF_MAGIC not in head:
        dest.unlink(missing_ok=True)
        raise ApiError(415, "NOT_PDF", "the file is not a PDF")
    return digest.hexdigest()


app = create_app(get_settings())
