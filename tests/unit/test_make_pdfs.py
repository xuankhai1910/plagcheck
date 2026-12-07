"""The synthetic PDFs have the properties their names promise (tests/fixtures/make_pdfs.py)."""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

import pdfplumber
import pytest
from pdfplumber.utils.exceptions import PdfminerException

from plagcheck.config import Settings
from tests.fixtures.make_pdfs import BUILDERS, ENCRYPTED_USER_PASSWORD, build_all

X_TOLERANCE = Settings(_env_file=None).extraction.x_tolerance


def truth(pdf: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    return data


def truth_tokens(pdf: Path) -> list[str]:
    return [tok for line in truth(pdf)["lines"] for tok in line["text"].split()]


def extracted_words(pdf: Path) -> list[str]:
    with pdfplumber.open(pdf) as doc:
        return [w["text"] for p in doc.pages for w in p.extract_words(x_tolerance=X_TOLERANCE)]


def extracted_text(pdf: Path) -> str:
    with pdfplumber.open(pdf) as doc:
        return "\n".join(p.extract_text() or "" for p in doc.pages)


def overlap(found: list[str], expected: list[str]) -> float:
    """Share of expected tokens recovered (multiset intersection)."""
    return sum((Counter(found) & Counter(expected)).values()) / len(expected)


def test_builds_every_document_with_truth(synthetic_pdfs: dict[str, Path]) -> None:
    assert set(synthetic_pdfs) == set(BUILDERS)
    for name, pdf in synthetic_pdfs.items():
        password = ENCRYPTED_USER_PASSWORD if name == "encrypted" else ""
        with pdfplumber.open(pdf, password=password) as doc:
            assert len(doc.pages) == truth(pdf)["page_count"], name


def test_thesis_truth_covers_every_zone(synthetic_pdfs: dict[str, Path]) -> None:
    zones = {line["zone"] for line in truth(synthetic_pdfs["word_style"])["lines"]}
    assert zones == {
        "cover",
        "toc",
        "list_of_figures",
        "header_footer",
        "caption",
        "body",
        "references",
        "appendix",
        "code",
    }


@pytest.mark.parametrize("name", ["word_style", "latex_style"])
def test_pdfplumber_recovers_the_words(synthetic_pdfs: dict[str, Path], name: str) -> None:
    pdf = synthetic_pdfs[name]
    assert overlap(extracted_words(pdf), truth_tokens(pdf)) >= 0.98


def _space_chars(pdf: Path) -> int:
    with pdfplumber.open(pdf) as doc:
        return sum(1 for p in doc.pages for ch in p.chars if ch["text"].isspace())


def test_latex_style_contains_no_space_character(synthetic_pdfs: dict[str, Path]) -> None:
    assert _space_chars(synthetic_pdfs["latex_style"]) == 0
    assert _space_chars(synthetic_pdfs["word_style"]) > 100  # the check can tell them apart


def test_ligature_is_in_the_pdf_and_expanded_by_pdfplumber(
    synthetic_pdfs: dict[str, Path],
) -> None:
    with pdfplumber.open(synthetic_pdfs["word_style"]) as doc:
        raw = "".join(p.extract_text(expand_ligatures=False) or "" for p in doc.pages)
    assert "ﬁle cấu hình" in raw  # the PDF really holds U+FB01
    assert "file cấu hình" in extracted_text(synthetic_pdfs["word_style"])  # default expands it


def test_thesis_has_vietnamese_edge_cases(synthetic_pdfs: dict[str, Path]) -> None:
    text = extracted_text(synthetic_pdfs["word_style"])
    assert "hoà" in text and "hóa" in text  # old and new tone placement
    assert "Thuỷ" in text and "Thủy" in text
    assert "rela-" in text and "tional" in text  # hyphenated line break
    assert "̛" in text  # NFD paragraph: combining horn survives extraction
    assert "Hướng phát triển" in unicodedata.normalize("NFC", text)


def test_scanned_pages_have_images_and_no_text(synthetic_pdfs: dict[str, Path]) -> None:
    with pdfplumber.open(synthetic_pdfs["scanned"]) as doc:
        assert all(p.images and not p.chars for p in doc.pages)


def test_blank_pages_document(synthetic_pdfs: dict[str, Path]) -> None:
    with pdfplumber.open(synthetic_pdfs["blank_pages"]) as doc:
        has_text = [bool(p.chars) for p in doc.pages]
        assert not any(p.images for p in doc.pages)
    assert has_text == [True, True] + [False] * 8


def test_encrypted_needs_password(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["encrypted"]
    with pytest.raises(PdfminerException), pdfplumber.open(pdf) as doc:
        _ = doc.pages
    with pdfplumber.open(pdf, password=ENCRYPTED_USER_PASSWORD) as doc:
        assert doc.pages[0].chars


def test_legacy_tcvn3_text_is_garbled(synthetic_pdfs: dict[str, Path]) -> None:
    text = extracted_text(synthetic_pdfs["legacy_tcvn3"])
    assert "qu\xb6n l\xfd" in text  # "quản lý" typed in TCVN3
    assert "quản lý" not in text


def _page_chars(pdf: Path) -> list[int]:
    with pdfplumber.open(pdf) as doc:
        return [sum(1 for ch in p.chars if not ch["text"].isspace()) for p in doc.pages]


def test_pages_without_text_match_the_truth(synthetic_pdfs: dict[str, Path]) -> None:
    near_empty = Settings(_env_file=None).quality.near_empty_page_chars
    for name, pdf in synthetic_pdfs.items():
        expected = truth(pdf)["pages_without_text"]
        if expected is not None:
            assert sum(n < near_empty for n in _page_chars(pdf)) == expected, name


def _image_share(page: Any) -> float:
    area = sum((im["x1"] - im["x0"]) * (im["bottom"] - im["top"]) for im in page.images)
    return float(area / (page.width * page.height))


def test_figure_pages_have_a_partial_image_and_a_short_caption(
    synthetic_pdfs: dict[str, Path],
) -> None:
    with pdfplumber.open(synthetic_pdfs["figure_heavy"]) as doc:
        shares = [_image_share(p) for p in doc.pages]
    assert [n for n, share in enumerate(shares, start=1) if share] == [2, 4, 6, 8]
    assert all(0.2 <= share <= 0.6 for share in shares if share)
    chars = _page_chars(synthetic_pdfs["figure_heavy"])
    assert all(0 < chars[n - 1] < 50 for n in (2, 4, 6, 8))  # caption only
    zones = {line["zone"] for line in truth(synthetic_pdfs["figure_heavy"])["lines"]}
    assert zones == {"body", "caption"}


def test_blank_40_interleaves_empty_pages(synthetic_pdfs: dict[str, Path]) -> None:
    has_text = [n > 0 for n in _page_chars(synthetic_pdfs["blank_40"])]
    assert has_text == [True, False] * 4 + [True, True]


def test_vector_text_has_strokes_but_no_text_or_image(synthetic_pdfs: dict[str, Path]) -> None:
    with pdfplumber.open(synthetic_pdfs["vector_text"]) as doc:
        for page in doc.pages:
            assert not page.chars and not page.images
            assert len(page.lines) > 1000  # ~30 lines of stroked "glyphs"


def test_ascii_garbage_is_ascii_letters_only(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["ascii_garbage"]
    words = extracted_words(pdf)
    assert words and all(w.isascii() and w.isalpha() for w in words)
    assert overlap(words, truth_tokens(pdf)) >= 0.98


def _share(pdf: Path, key: str) -> float:
    """Share of the truth tokens on lines whose zone or variant is ``key``."""
    lines = truth(pdf)["lines"]
    tokens = [(key in (line["zone"], line["variant"]), len(line["text"].split())) for line in lines]
    return sum(n for hit, n in tokens if hit) / sum(n for _, n in tokens)


def test_garbage_english_composition(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["garbage_english"]
    assert _share(pdf, "garbage") >= 0.80  # Q1: garbage is at least 80% of the tokens
    assert _share(pdf, "garbage") + _share(pdf, "english") == pytest.approx(1.0)
    zones = {line["zone"] for line in truth(pdf)["lines"] if line["variant"] == "english"}
    assert zones == {"body", "references"}  # abstract and references


def test_code_heavy_composition(synthetic_pdfs: dict[str, Path]) -> None:
    assert 0.25 <= _share(synthetic_pdfs["code_heavy"], "code") <= 0.35  # Q1: ~30% code


def test_english_composition(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["english"]
    assert 0.80 <= _share(pdf, "english") <= 0.90
    assert "TÓM TẮT" in [line["text"] for line in truth(pdf)["lines"]]


def test_owner_password_opens_without_a_password(synthetic_pdfs: dict[str, Path]) -> None:
    with pdfplumber.open(synthetic_pdfs["owner_password"]) as doc:
        assert doc.doc.encryption is not None  # encrypted, copying forbidden
        assert doc.pages[0].chars


def test_generation_is_deterministic(tmp_path: Path) -> None:
    first = build_all(tmp_path / "a")
    second = build_all(tmp_path / "b")
    for name in BUILDERS:
        assert first[name].read_bytes() == second[name].read_bytes(), name


def test_mixed_garbage_composition(synthetic_pdfs: dict[str, Path]) -> None:
    t = truth(synthetic_pdfs["mixed_garbage"])
    assert t["garbage_pages"] == [2, 5, 7, 9] and t["page_count"] == 10
    variants = {(line["page"], line["variant"]) for line in t["lines"]}
    garbage = {p for p, v in variants if v in ("garbage", "garbage_printable")}
    assert garbage == set(t["garbage_pages"])
    assert {"garbage", "garbage_printable"} <= {v for _, v in variants}
