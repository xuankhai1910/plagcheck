"""Files of a check (ARCHITECTURE.md §3.3): the submitted PDF while the check runs, then
report.pdf and highlight.pdf until RESULT_TTL. Paths live under ``infra.storage_dir``, never
inside ``corpus.dir`` (Settings validator, PLAN M4-Q2).

``highlight.pdf`` is a copy of the whole submission: it is subject to RESULT_TTL like the report.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Protocol

from plagcheck.config import Settings

REPORT = "report.pdf"
HIGHLIGHT = "highlight.pdf"


class Storage(Protocol):
    def upload_path(self, check_id: str) -> Path: ...

    def result_dir(self, check_id: str, day: date) -> Path: ...

    def discard(self, check_id: str) -> None: ...


class LocalStorage:
    """``uploads/<check_id>.pdf`` and ``checks/<yyyy-mm-dd>/<check_id>/``."""

    def __init__(self, settings: Settings) -> None:
        self._uploads = settings.infra.uploads_dir
        self._checks = settings.infra.checks_dir

    def upload_path(self, check_id: str) -> Path:
        return self._uploads / f"{check_id}.pdf"

    def result_dir(self, check_id: str, day: date) -> Path:
        return self._checks / day.isoformat() / check_id

    def uploads(self) -> Iterator[tuple[str, Path]]:
        """(check id, path) of every upload: ``<id>.pdf`` and partial ``<id>.part``."""
        if self._uploads.is_dir():
            for path in self._uploads.iterdir():
                if path.is_file():
                    yield path.stem, path

    def result_dirs(self) -> Iterator[tuple[str, Path]]:
        """(check id, folder) of every result folder, any day."""
        if self._checks.is_dir():
            for day in self._checks.iterdir():
                if day.is_dir():
                    for folder in day.iterdir():
                        if folder.is_dir():
                            yield folder.name, folder

    def day_dirs(self) -> Iterator[Path]:
        if self._checks.is_dir():
            yield from (d for d in self._checks.iterdir() if d.is_dir())

    def discard(self, check_id: str) -> None:
        """Delete the upload (``.pdf`` / ``.part``) and every result folder of a check."""
        for suffix in (".pdf", ".part"):
            (self._uploads / f"{check_id}{suffix}").unlink(missing_ok=True)
        if self._checks.is_dir():
            for folder in self._checks.glob(f"*/{check_id}"):
                shutil.rmtree(folder, ignore_errors=True)
