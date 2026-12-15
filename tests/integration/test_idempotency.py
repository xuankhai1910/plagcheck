"""PLAN M4 T3, ``request_id`` idempotent (D1), in process against a database of its own:

- same file and parameters again -> ``200`` with the same check_id, no second job;
- another file or other parameters -> ``409 REQUEST_ID_CONFLICT``, no row, no job;
- two concurrent requests with one request_id -> exactly one check. The race is forced into
  the ``IntegrityError`` branch of ``_register``: both requests see no earlier row, both
  INSERT, the unique ``(client_id, request_id)`` lets one through and the loser answers like a
  replay. Two requests merely sent together usually do not interleave like that.

Jobs are counted with a stand-in Celery; the losing request leaves no file in ``uploads/``.
"""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from plagcheck.config import Settings
from plagcheck.service.api import app as app_module
from plagcheck.service.db.models import Check
from plagcheck.service.db.repositories import create_client
from plagcheck.service.db.session import make_sessionmaker

pytestmark = pytest.mark.integration

INT_DIR = Path(os.environ.get("INT_DIR", "storage/int"))
SUBMISSION = INT_DIR / "check" / "check.pdf"
OTHER = INT_DIR / "corpus" / "A.pdf"


class FakeCelery:
    def __init__(self) -> None:
        self.sent: list[tuple[str, list[Any]]] = []

    def send_task(self, name: str, args: list[Any]) -> None:
        self.sent.append((name, args))


class Api:
    def __init__(
        self,
        app: FastAPI,
        settings: Settings,
        celery: FakeCelery,
        url: str,
        clients: dict[str, tuple[str, int]],
    ) -> None:
        self.app, self.settings, self.celery = app, settings, celery
        self.engine = create_engine(url)
        self.keys = {alias: key for alias, (key, _) in clients.items()}  # alias -> X-API-Key
        self.client_ids = {alias: id_ for alias, (_, id_) in clients.items()}

    def uploads(self) -> list[str]:
        folder = self.settings.infra.uploads_dir
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def rows(self, request_id: str) -> int:
        with Session(self.engine) as session:
            return (
                session.scalar(
                    select(func.count()).select_from(Check).where(Check.request_id == request_id)
                )
                or 0
            )


@pytest.fixture
def api(tmp_path: Path, own_database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Api]:
    if not SUBMISSION.is_file():
        pytest.skip("run through make test-int (it generates storage/int)")
    monkeypatch.setenv("PLAGCHECK_INFRA__STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("PLAGCHECK_CORPUS__DIR", str(INT_DIR / "corpus"))
    monkeypatch.setenv("PLAGCHECK_INFRA__DATABASE_URL", own_database_url)
    settings = Settings(_env_file=None)
    engine = create_engine(own_database_url)
    with make_sessionmaker(engine).begin() as session:
        made = {alias: create_client(session, f"t3-{alias}") for alias in ("k1", "k2")}
        clients = {alias: (c.api_key, c.id) for alias, c in made.items()}
    engine.dispose()
    celery = FakeCelery()
    monkeypatch.setattr(app_module, "create_celery", lambda _: celery)
    by_key = {key: id_ for key, id_ in clients.values()}
    app = app_module.create_app(settings, lookup=by_key.get)
    found = Api(app, settings, celery, own_database_url, clients)
    try:
        yield found
    finally:
        found.engine.dispose()


async def post(
    http: httpx.AsyncClient, request_id: str, path: Path, key: str, **form: str
) -> httpx.Response:
    return await http.post(
        "/v1/checks",
        headers={"X-API-Key": key},
        data={"request_id": request_id, **form},
        files={"file": ("bài.pdf", path.read_bytes(), "application/pdf")},
    )


def run(api: Api, *posts: tuple[str, Path, dict[str, str]]) -> list[httpx.Response]:
    """The posts at once: anyio threads run ``_register`` in parallel."""

    async def go() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t", timeout=60) as h:
            key = api.keys["k1"]
            return list(await asyncio.gather(*(post(h, r, p, key, **f) for r, p, f in posts)))

    return asyncio.run(go())


def test_same_file_again_returns_the_same_check_without_a_new_job(api: Api) -> None:
    (first,) = run(api, ("r-same", SUBMISSION, {"title": "Đề tài"}))
    (again,) = run(api, ("r-same", SUBMISSION, {"title": "Đề tài"}))
    assert (first.status_code, again.status_code) == (202, 200)
    assert again.json()["check_id"] == first.json()["check_id"]
    assert again.json()["status"] == "queued" and again.json()["request_id"] == "r-same"
    assert api.celery.sent == [("plagcheck.check", [first.json()["check_id"]])]
    assert api.uploads() == [f"{first.json()['check_id']}.pdf"]
    assert api.rows("r-same") == 1


@pytest.mark.parametrize(
    ("path", "form"),
    [(OTHER, {"title": "Đề tài"}), (SUBMISSION, {"title": "Đề tài khác"})],
    ids=["other-file", "other-params"],
)
def test_other_file_or_params_conflict(api: Api, path: Path, form: dict[str, str]) -> None:
    (first,) = run(api, ("r-409", SUBMISSION, {"title": "Đề tài"}))
    (clash,) = run(api, ("r-409", path, form))
    assert (first.status_code, clash.status_code) == (202, 409)
    assert clash.json()["error_code"] == "REQUEST_ID_CONFLICT"
    assert len(api.celery.sent) == 1 and api.rows("r-409") == 1
    assert api.uploads() == [f"{first.json()['check_id']}.pdf"]


def test_replay_of_a_failed_check_returns_it_failed(api: Api) -> None:
    """Current behaviour, proposed TẠM (DECISIONS 2026-12-15): a request_id names one check
    for good; retrying a failed check takes a new request_id (QUICKSTART-dotnet)."""
    (first,) = run(api, ("r-failed", SUBMISSION, {}))
    with Session(api.engine) as session, session.begin():
        row = session.get(Check, first.json()["check_id"])
        assert row is not None
        row.status, row.error_code = "failed", "INTERNAL"
    (again,) = run(api, ("r-failed", SUBMISSION, {}))
    assert again.status_code == 200
    assert again.json() == {
        "check_id": first.json()["check_id"],
        "request_id": "r-failed",
        "status": "failed",
    }
    assert len(api.celery.sent) == 1


def test_request_id_is_scoped_to_the_client(api: Api) -> None:
    async def go() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as h:
            return [await post(h, "r-shared", SUBMISSION, api.keys[k]) for k in ("k1", "k2")]

    one, two = asyncio.run(go())
    assert (one.status_code, two.status_code) == (202, 202)
    assert one.json()["check_id"] != two.json()["check_id"]


@pytest.fixture
def forced_race(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """``_earlier`` of the first two calls waits for the other: both requests see no earlier
    row before either INSERTs, so one of them must take the IntegrityError branch, whose own
    lookup is a third call. Returns the call log."""
    real = app_module._earlier
    barrier = threading.Barrier(2, timeout=20)
    lock = threading.Lock()
    calls: list[str] = []

    def earlier(db: Session, client_id: int, request_id: str) -> Check | None:
        found = real(db, client_id, request_id)
        with lock:
            calls.append("none" if found is None else "row")
            first_two = len(calls) <= 2
        if first_two:
            barrier.wait()
        return found

    monkeypatch.setattr(app_module, "_earlier", earlier)
    return calls


def test_concurrent_same_request_gives_one_check(api: Api, forced_race: list[str]) -> None:
    a, b = run(api, *[("r-race", SUBMISSION, {})] * 2)
    # both looked first and saw nothing; the loser's retry after IntegrityError found the row
    assert forced_race == ["none", "none", "row"]
    assert sorted((a.status_code, b.status_code)) == [200, 202]
    assert a.json()["check_id"] == b.json()["check_id"]
    assert len(api.celery.sent) == 1 and api.rows("r-race") == 1
    assert api.uploads() == [f"{a.json()['check_id']}.pdf"]  # the loser's file is gone


def test_concurrent_other_file_gives_one_check_and_a_conflict(
    api: Api, forced_race: list[str]
) -> None:
    a, b = run(api, ("r-race-409", SUBMISSION, {}), ("r-race-409", OTHER, {}))
    assert forced_race == ["none", "none", "row"]
    winner, loser = (a, b) if a.status_code == 202 else (b, a)
    assert (winner.status_code, loser.status_code) == (202, 409)
    assert loser.json()["error_code"] == "REQUEST_ID_CONFLICT"
    assert len(api.celery.sent) == 1 and api.rows("r-race-409") == 1
    assert api.uploads() == [f"{winner.json()['check_id']}.pdf"]
