"""The project image provides the external tools the pipeline relies on (AGENTS.md §4)."""

from __future__ import annotations

import subprocess

import pytest

pytestmark = pytest.mark.docker


def _run(*cmd: str) -> str:
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    return done.stdout + done.stderr


def test_pdftotext_is_poppler_with_bbox_layout() -> None:
    assert "poppler" in _run("pdftotext", "-v").lower()
    assert "-bbox-layout" in _run("pdftotext", "-h")


def test_noto_fonts_cover_vietnamese() -> None:
    families = _run("fc-list", ":lang=vi", "family")
    assert "Noto Sans" in families
    assert "Noto Serif" in families


def test_monospace_font_for_code() -> None:
    # Noto Mono does not cover every Vietnamese letter (DECISIONS.md, TẠM): fine for code.
    assert "Noto Mono" in _run("fc-list", ":spacing=mono", "family")
