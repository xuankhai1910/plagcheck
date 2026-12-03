"""Shared pytest configuration and fixtures."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip `docker` tests outside the project image instead of failing on host tools.

    On the Windows host `pdftotext` is xpdf, not poppler (DECISIONS.md), so these tests only
    mean something inside the image: run them with `make test-docker`.
    """
    if os.environ.get("IN_PLAGCHECK_IMAGE") == "1":
        return
    skip = pytest.mark.skip(reason="needs the project Docker image: make test-docker")
    for item in items:
        if "docker" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def synthetic_pdfs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Synthetic Vietnamese PDFs (+ truth JSON), generated once per test session."""
    from tests.fixtures.make_pdfs import build_all

    return build_all(tmp_path_factory.mktemp("synthetic_pdfs"))
