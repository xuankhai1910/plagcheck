"""Files of a check (ARCHITECTURE.md §3.3): the submitted PDF while the check runs, then
report.pdf and highlight.pdf until RESULT_TTL. Paths live under ``infra.storage_dir``, never
inside ``corpus.dir`` (Settings validator, PLAN M4-Q2).

``highlight.pdf`` is a copy of the whole submission: it is subject to RESULT_TTL like the report.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Protocol

from plagcheck.config import Settings

REPORT = "report.pdf"
HIGHLIGHT = "highlight.pdf"


class Storage(Protocol):
    def upload_path(self, check_id: str) -> Path: ...

    def result_dir(self, check_id: str, day: date) -> Path: ...


class LocalStorage:
    """``uploads/<check_id>.pdf`` and ``checks/<yyyy-mm-dd>/<check_id>/``."""

    def __init__(self, settings: Settings) -> None:
        self._uploads = settings.infra.uploads_dir
        self._checks = settings.infra.checks_dir

    def upload_path(self, check_id: str) -> Path:
        return self._uploads / f"{check_id}.pdf"

    def result_dir(self, check_id: str, day: date) -> Path:
        return self._checks / day.isoformat() / check_id
