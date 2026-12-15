"""FastAPI application (ARCHITECTURE.md §3.1, contract docs/api/openapi-v0.json).

Loading the settings here fails fast on a bad configuration, e.g. results inside the corpus
folder (PLAN M4-Q2). The API never reads the corpus: checks are queued for the worker.
"""

# No "from __future__ import annotations": FastAPI resolves the Annotated dependencies of the
# routes defined inside create_app at definition time.

import unicodedata
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated, Any

import anyio.to_thread
import structlog
from fastapi import Depends, FastAPI, Request
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from plagcheck.config import Settings, get_settings
from plagcheck.engine.pipeline import PIPELINE_VERSION
from plagcheck.service.api.schemas import (
    API_VERSION,
    CHECK_REQUEST,
    CHECK_REQUEST_BODY,
    CONTRACT_SUMMARY,
    FORM_LISTS,
    RESULT_FORMAT,
    ApiError,
    CheckAccepted,
    CheckFiles,
    CheckForm,
    CheckView,
    Error,
    Health,
    Summary,
    files_of,
)
from plagcheck.service.api.schemas import CheckResult as CheckResultBody
from plagcheck.service.api.upload import (
    STATE_CLIENT_ID,
    Received,
    UploadGuard,
    client_lookup,
    inspect_pdf,
    receive_form,
)
from plagcheck.service.db.models import ApiClient, Check, CheckResult
from plagcheck.service.db.repositories import client_by_key
from plagcheck.service.db.session import make_engine, make_sessionmaker
from plagcheck.service.idempotency import params_sha256
from plagcheck.service.ids import new_check_id
from plagcheck.service.storage import LocalStorage
from plagcheck.service.worker.app import create_celery

log = structlog.get_logger(__name__)

UPLOAD_ROUTES = frozenset({("POST", "/v1/checks")})
CHECK_ID = r"^chk_[0-9A-HJKMNP-TV-Z]{26}$"
CheckIdParam = Annotated[str, PathParam(pattern=CHECK_ID)]

api_key_header = APIKeyHeader(name="X-API-Key", scheme_name="ApiKey", auto_error=False)


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": Error} for code in codes}


def _nfc(text: str | None) -> str | None:
    return None if text is None else unicodedata.normalize("NFC", text)


def create_app(settings: Settings, *, lookup: Callable[[str], int | None] | None = None) -> FastAPI:
    """``lookup`` (X-API-Key -> client id) defaults to the database; tests may stub it."""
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
    app.add_middleware(
        UploadGuard,
        routes=UPLOAD_ROUTES,
        lookup=lookup or client_lookup(sessions),
        limits=settings.limits,
    )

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
        openapi_extra={"requestBody": CHECK_REQUEST_BODY},
    )
    async def create_check(
        request: Request,
        _key: Annotated[str | None, Depends(api_key_header)],  # checked by UploadGuard
    ) -> Any:
        """The body is streamed (api/upload.py), not parsed by FastAPI: 401 / 413 come before
        any byte is read. Only the stream loop runs on the event loop; the rest in threads."""
        client_id: int = getattr(request.state, STATE_CLIENT_ID)
        check_id = new_check_id()
        upload = storage.upload_path(check_id)
        part = upload.with_suffix(".part")
        received = await receive_form(request, part, settings.limits)
        try:
            form = _form(received.fields)
            unknown = sorted(set(form.sources) - set(settings.corpus.source_codes))
            if unknown:
                raise ApiError(400, "UNKNOWN_SOURCE", "unknown source code", {"sources": unknown})
            await anyio.to_thread.run_sync(inspect_pdf, part, received.head, settings.limits)
            part.replace(upload)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        try:
            return await anyio.to_thread.run_sync(
                _register, client_id, check_id, upload, received, form
            )
        except BaseException:
            upload.unlink(missing_ok=True)  # kept only when a new check row points at it
            raise

    def _register(
        client_id: int, check_id: str, upload: Path, received: Received, form: CheckForm
    ) -> Any:
        params = {
            "title": _nfc(form.title),
            "author_name": _nfc(form.author_name),
            "sources": [_nfc(s) for s in form.sources],
            "exclude_external_ids": [_nfc(s) for s in form.exclude_external_ids],
        }
        p_hash = params_sha256(**params)  # type: ignore[arg-type]
        row = Check(
            id=check_id,
            request_id=form.request_id,
            client_id=client_id,
            status="queued",
            file_name=_nfc(form.file_name or received.file_name),
            sha256=received.sha256,
            params_sha256=p_hash,
            params=params,
        )
        with sessions() as db:
            try:
                existing = _earlier(db, client_id, form.request_id)
                if existing is None:
                    db.add(row)
                    db.commit()
            except IntegrityError:  # the same request_id raced in: answer like a replay
                db.rollback()
                existing = _earlier(db, client_id, form.request_id)
            if existing is not None:
                upload.unlink(missing_ok=True)
                if (existing.sha256, existing.params_sha256) != (received.sha256, p_hash):
                    raise ApiError(
                        409,
                        "REQUEST_ID_CONFLICT",
                        "request_id used with another file or parameters",
                    )
                accepted = CheckAccepted(
                    check_id=existing.id,
                    request_id=form.request_id,
                    status=existing.status,  # type: ignore[arg-type]
                )
                return JSONResponse(accepted.model_dump(), status_code=200)
        try:
            celery.send_task("plagcheck.check", args=[check_id])
        except Exception as exc:  # the row stays queued; the sweeper of T5 re-sends
            log.error("enqueue_failed", check_id=check_id, error=type(exc).__name__)
        log.info("check_queued", check_id=check_id, client_id=client_id)
        return CheckAccepted(check_id=check_id, request_id=form.request_id, status="queued")

    def _done(caller: ApiClient, db: Session, check_id: str) -> CheckResult:
        """The stored result of a done, unexpired check of ``caller``, or the contract's error:
        404 (unknown or another client's), 409 CHECK_FAILED / NOT_READY, 410 EXPIRED."""
        row, expired = _owned(db, caller, check_id)
        if row.status == "failed":
            raise ApiError(409, "CHECK_FAILED", "the check failed: no result")
        if row.status != "done":
            raise ApiError(409, "NOT_READY", "the check is not done yet")
        result = db.get(CheckResult, check_id)
        if expired or result is None:
            raise ApiError(410, "EXPIRED", "the result was deleted after RESULT_TTL")
        return result

    def _file(name: str, caller: ApiClient, db: Session, check_id: str) -> FileResponse:
        path = getattr(_done(caller, db, check_id), f"{name}_path", None)
        if path is None or not Path(path).is_file():
            raise ApiError(410, "EXPIRED", "the file was deleted after RESULT_TTL")
        return FileResponse(path, media_type="application/pdf", filename=f"{name}.pdf")

    @app.get(
        "/v1/checks/{check_id}",
        tags=["checks"],
        operation_id="getCheck",
        response_model=CheckView,
        responses=_errors(401, 404),
    )
    def get_check(
        check_id: CheckIdParam,
        caller: Annotated[ApiClient, Depends(client)],
        db: Annotated[Session, Depends(session)],
    ) -> CheckView:
        """Status and summary. ``summary`` stays after RESULT_TTL; ``files`` only while the
        check is done and unexpired (database clock)."""
        row, expired = _owned(db, caller, check_id)
        stored = db.get(CheckResult, check_id) if row.status == "done" else None
        summary = (
            Summary.model_validate({k: stored.summary[k] for k in CONTRACT_SUMMARY})
            if stored is not None
            else None
        )
        live = row.status == "done" and not expired
        return CheckView(
            check_id=row.id,
            request_id=row.request_id,
            status=row.status,  # type: ignore[arg-type]
            created_at=row.created_at,
            finished_at=row.finished_at,
            expires_at=row.expires_at,
            error_code=row.error_code,
            error_detail=row.error_detail,
            summary=summary,
            files=CheckFiles(**files_of(row.id)) if live else None,
            pipeline_version=row.pipeline_version,
        )

    @app.get(
        "/v1/checks/{check_id}/result",
        tags=["checks"],
        operation_id="getCheckResult",
        response_model=CheckResultBody,
        response_model_exclude_none=True,
        responses=_errors(401, 404, 409, 410),
    )
    def get_result(
        check_id: CheckIdParam,
        caller: Annotated[ApiClient, Depends(client)],
        db: Annotated[Session, Depends(session)],
    ) -> CheckResultBody:
        """Sources and passages numbered as in report.pdf; no text (D3)."""
        stored = _done(caller, db, check_id)
        body = dict(stored.matches or {})
        if body.pop("format", None) != RESULT_FORMAT:  # written before T4: not this shape
            raise ApiError(410, "EXPIRED", "the result was stored in an older format")
        summary = {k: stored.summary[k] for k in CONTRACT_SUMMARY}
        return CheckResultBody.model_validate({"check_id": check_id, "summary": summary, **body})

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
            schema["components"]["schemas"]["CheckRequest"] = CHECK_REQUEST
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    return app


def _owned(db: Session, caller: ApiClient, check_id: str) -> tuple[Check, bool]:
    """The check if it belongs to ``caller`` (else 404), and whether its ``expires_at`` has
    passed, compared with the database's now() (one clock for every API host and the
    sweeper; expires_at itself is still written with the worker's clock, PLAN T7)."""
    expired = func.coalesce(Check.expires_at <= func.now(), False)
    found = db.execute(select(Check, expired).where(Check.id == check_id)).one_or_none()
    if found is None or found[0].client_id != caller.id:
        raise ApiError(404, "NOT_FOUND", "unknown check")
    return found[0], bool(found[1])


def _earlier(db: Session, client_id: int, request_id: str) -> Check | None:
    return db.scalar(
        select(Check).where(Check.client_id == client_id, Check.request_id == request_id)
    )


def _form(fields: dict[str, list[str]]) -> CheckForm:
    """Text fields -> CheckForm: a repeated scalar field of the contract is a 400 naming every
    repeated field (a client sending one twice by mistake must not be accepted), an empty
    optional scalar counts as missing, unknown fields are ignored. Invalid -> 400
    VALIDATION_ERROR with the names."""
    repeated = sorted(
        name
        for name, values in fields.items()
        if len(values) > 1 and name in CheckForm.model_fields and name not in FORM_LISTS
    )
    if repeated:
        raise ApiError(400, "VALIDATION_ERROR", "field sent more than once", {"fields": repeated})
    data: dict[str, Any] = {}
    for name, values in fields.items():
        if name in FORM_LISTS:
            data[name] = values
        elif values[-1] != "" or name == "request_id":
            data[name] = values[-1]
    try:
        return CheckForm.model_validate(data)
    except ValidationError as exc:
        names = sorted({str(e["loc"][0]) for e in exc.errors()})
        raise ApiError(
            400, "VALIDATION_ERROR", "missing or invalid field", {"fields": names}
        ) from None


app = create_app(get_settings())
