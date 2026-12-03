"""Shared pytest configuration."""

from __future__ import annotations

import os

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
