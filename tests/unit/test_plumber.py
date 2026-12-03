"""pdfplumber extractor: words with fonts, lines, page measurements, upload limits."""

from __future__ import annotations

import json
import logging
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from plagcheck.config import Settings
from plagcheck.engine.extract import plumber
from plagcheck.engine.models import BBox, ErrorCode, PlagcheckError, Word
from tests.fixtures.make_pdfs import ENCRYPTED_USER_PASSWORD

SETTINGS = Settings(_env_file=None)


def _settings(**groups: dict[str, Any]) -> Settings:
    return Settings(_env_file=None, **groups)  # type: ignore[arg-type]


def _truth(pdf: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    return data


def _key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).replace("ﬁ", "fi").split())


@pytest.mark.parametrize("name", ["word_style", "latex_style"])
def test_lines_match_the_drawn_lines(synthetic_pdfs: dict[str, Path], name: str) -> None:
    pdf = synthetic_pdfs[name]
    pages = plumber.extract(pdf, SETTINGS)
    truth = _truth(pdf)
    assert len(pages) == truth["page_count"]
    extracted = [(p.number, _key(line.text)) for p in pages for line in p.lines]
    expected = [(line["page"], _key(line["text"])) for line in truth["lines"]]
    assert sorted(extracted) == sorted(expected)


def test_words_carry_font_size_and_a_bbox_on_their_page(synthetic_pdfs: dict[str, Path]) -> None:
    pages = plumber.extract(synthetic_pdfs["word_style"], SETTINGS)
    for page in pages:
        for word in page.words:
            assert word.page == page.number
            assert word.bbox.within(page.width, page.height)
            assert word.font and word.size
    code = [line for p in pages for line in p.lines if line.text == "public class Book"]
    fonts = {w.font or "" for w in code[0].words}
    assert all("Mono" in f or "Courier" in f for f in fonts), fonts  # Noto Mono / Courier New


def test_page_measurements(synthetic_pdfs: dict[str, Path]) -> None:
    text_pages = plumber.extract(synthetic_pdfs["word_style"], SETTINGS)
    assert not any(p.near_empty for p in text_pages)
    assert all(p.image_coverage == 0.0 for p in text_pages)
    scanned = plumber.extract(synthetic_pdfs["scanned"], SETTINGS)
    assert all(p.near_empty and (p.image_coverage or 0) >= 0.8 for p in scanned)
    blank = plumber.extract(synthetic_pdfs["blank_pages"], SETTINGS)
    assert sum(p.near_empty for p in blank) == 8


def test_encrypted_pdf_needs_the_user_password(synthetic_pdfs: dict[str, Path]) -> None:
    with pytest.raises(PlagcheckError) as caught:
        plumber.extract(synthetic_pdfs["encrypted"], SETTINGS)
    assert (caught.value.error_code, caught.value.reason) == (
        ErrorCode.ENCRYPTED_PDF,
        "password_required",
    )
    with pytest.raises(PlagcheckError):
        plumber.extract(synthetic_pdfs["encrypted"], SETTINGS, password="wrong")
    pages = plumber.extract(synthetic_pdfs["encrypted"], SETTINGS, password=ENCRYPTED_USER_PASSWORD)
    assert pages and pages[0].lines


def test_too_large_by_size_and_by_pages(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["word_style"]
    small = _settings(limits={"max_file_bytes": pdf.stat().st_size - 1})
    with pytest.raises(PlagcheckError) as caught:
        plumber.extract(pdf, small)
    assert (caught.value.error_code, caught.value.reason) == (ErrorCode.TOO_LARGE, "file_too_large")
    few_pages = _settings(limits={"max_pages": 3})
    with pytest.raises(PlagcheckError) as caught:
        plumber.extract(pdf, few_pages)
    assert (caught.value.error_code, caught.value.reason) == (ErrorCode.TOO_LARGE, "too_many_pages")


def test_unparsable_file_is_internal(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4\nnot really a pdf")
    with pytest.raises(PlagcheckError) as caught:
        plumber.extract(bad, SETTINGS)
    assert (caught.value.error_code, caught.value.reason) == (ErrorCode.INTERNAL, "pdf_parse_error")


def test_pdfminer_warnings_are_silenced(synthetic_pdfs: dict[str, Path]) -> None:
    plumber.extract(synthetic_pdfs["word_style"], SETTINGS)
    assert logging.getLogger("pdfminer").level == logging.ERROR


def _w(text: str, x0: float, top: float, height: float = 12.0) -> Word:
    return Word(text, 1, BBox(x0, top, x0 + 20, top + height))


def test_group_lines_splits_on_vertical_gaps_and_backward_jumps() -> None:
    words = [
        _w("a", 10, 100),
        _w("b", 40, 101),  # same line, slight baseline jitter
        _w("sup", 70, 97, 7),  # superscript, half inside the line: same line
        _w("c", 10, 120),  # next line
        _w("d", 300, 120),
        _w("e", 100, 120),  # back to the left at the same height: new line (text flow order)
    ]
    lines = plumber.group_lines(words)
    assert [line.text for line in lines] == ["a b sup", "c d", "e"]
    assert plumber.group_lines([]) == ()
