"""Shared pytest configuration and fixtures."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest

# Numbers a test reports without asserting on them (counts and ratios only, never text).
_TRACKED = pytest.StashKey[list[str]]()


def pytest_configure(config: pytest.Config) -> None:
    config.stash[_TRACKED] = []


@pytest.fixture
def track(request: pytest.FixtureRequest) -> Callable[[str], None]:
    """Record a tracking number; printed in the terminal summary, never pass/fail."""
    return request.config.stash[_TRACKED].append


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    lines = terminalreporter.config.stash.get(_TRACKED, [])
    if lines:
        terminalreporter.section("tracking numbers (not pass/fail)")
        for line in sorted(lines):
            terminalreporter.write_line(line)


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
