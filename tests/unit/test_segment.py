"""Rule-based sentence splitting (engine/segment.py)."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from plagcheck.config import Settings
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.models import BBox, Line, Sentence, Word, Zone
from plagcheck.engine.normalize import normalize
from plagcheck.engine.segment import ends_sentence, is_list_marker, segment

SETTINGS = Settings(_env_file=None)
EN_DASH, RIGHT_QUOTE, ELLIPSIS = chr(0x2013), chr(0x201D), chr(0x2026)
BODY, HEADER = Zone.BODY, Zone.HEADER_FOOTER


@pytest.mark.parametrize(
    ("word", "numbering", "ends"),
    [
        ("thống.", False, True),
        ("sao?", False, True),
        ("vậy!", False, True),
        ("sau;", False, True),
        (f"hết{ELLIPSIS}", False, True),
        (f"thống.{RIGHT_QUOTE}", False, True),
        ("[1]).", False, True),
        ("là 3.", False, True),
        ("TS.", False, False),
        ("ThS.", False, False),
        ("PGS.", False, False),
        ("v.v.", False, False),
        ("(v.v.", False, False),
        ("Tp.", False, False),
        ("TP.", False, False),
        ("e.g.", False, False),
        ("A.", False, False),  # initial: "Nguyễn V. A."
        ("1.", True, False),  # list item number opening a line
        ("1.", False, True),
        ("sau:", False, False),
        ("thống,", False, False),
        ("", False, False),
    ],
)
def test_ends_sentence(word: str, numbering: bool, ends: bool) -> None:
    assert ends_sentence(word, numbering=numbering) is ends


@pytest.mark.parametrize(
    "word", ["•", "-", EN_DASH, "+", "1.", "a)", "(2)", "IV.", "2.3", "2.3.1", "•Quản", "➢"]
)
def test_list_markers(word: str) -> None:
    assert is_list_marker(word)


@pytest.mark.parametrize("word", ["civil.", "Hà", "2026", "", "x-1"])
def test_not_list_markers(word: str) -> None:
    assert not is_list_marker(word)


# ----------------------------------------------------------------------------- segment


def _lines(*rows: str) -> list[Line]:
    lines = []
    for n, row in enumerate(rows):
        top = 100.0 + 20 * n
        words = row.split()
        boxes = [BBox(40.0 * i, top, 40.0 * i + 30, top + 12) for i in range(len(words))]
        lines.append(Line(tuple(Word(w, 1, b) for w, b in zip(words, boxes, strict=True))))
    return lines


def _sentences(rows: Sequence[str], zones: Sequence[Zone] | None = None) -> list[Sentence]:
    lines = _lines(*rows)
    labels = list(zones) if zones is not None else [BODY] * len(lines)
    tokens, _ = normalize(lines, labels)
    return segment(tokens, lines, labels)


def _texts(sentences: Sequence[Sentence]) -> list[str]:
    return [" ".join(t.text for t in s.tokens) for s in sentences]


def test_sentences_end_at_punctuation_but_not_after_abbreviations() -> None:
    rows = ["Theo TS. Nguyễn Văn A. Bình, hệ thống tốt.", "Kết quả đạt 95%; tốt v.v. rồi!"]
    assert _texts(_sentences(rows)) == [
        "theo ts nguyễn văn a bình hệ thống tốt",
        "kết quả đạt <num>",
        "tốt v.v rồi",
    ]


def test_a_sentence_continues_across_lines() -> None:
    sentences = _sentences(["Hệ thống quản lý", "thư viện của khoa."])
    assert _texts(sentences) == ["hệ thống quản lý thư viện của khoa"]
    assert sentences[0].start == 0 and sentences[0].zone is BODY


def test_bullets_and_numbered_items_start_sentences() -> None:
    rows = ["Các chức năng gồm:", "- Quản lý sách", "- Lập phiếu mượn", "1. Thống kê", "2. Báo cáo"]
    assert _texts(_sentences(rows)) == [
        "các chức năng gồm",
        "quản lý sách",
        "lập phiếu mượn",
        "<num> thống kê",
        "<num> báo cáo",
    ]


def test_headings_are_sentences_of_their_own() -> None:
    rows = [
        "CHƯƠNG 1. TỔNG QUAN",
        "1.1 Lý do chọn đề tài",
        "Trong những năm gần đây,",
        "nhu cầu tăng.",
    ]
    assert _texts(_sentences(rows)) == [
        "chương <num> tổng quan",
        "<num> lý do chọn đề tài",
        "trong những năm gần đây nhu cầu tăng",
    ]


def test_a_section_number_glued_onto_the_heading() -> None:
    """The heading is not glued onto the next sentence (seen in a sample: 41 tokens)."""
    rows = ["1.2.3.Vì sao chọn vườn rau", "Để tưới tự động cần cảm biến độ ẩm.", "2.Kết quả"]
    rows += ["Vườn đủ nước."]
    assert _texts(_sentences(rows)) == [
        "1.2.3.vì sao chọn vườn rau",
        "để tưới tự động cần cảm biến độ ẩm",
        "2.kết quả",
        "vườn đủ nước",
    ]
    wrapped = ["1.2.Vì sao chọn vườn rau và", "cảm biến độ ẩm"]  # lower-case next line
    assert _texts(_sentences(wrapped)) == ["1.2.vì sao chọn vườn rau và cảm biến độ ẩm"]


def test_mixed_case_chapter_heading() -> None:
    """A chapter line without end punctuation, then a capitalised line: two sentences."""
    assert _texts(_sentences(["Chương 2. Phân tích", "Hệ thống có ba tác nhân."])) == [
        "chương <num> phân tích",
        "hệ thống có ba tác nhân",
    ]


def test_a_wrapped_list_item_stays_one_sentence() -> None:
    rows = ["1. Quản lý sách và", "độc giả của thư viện."]
    assert _texts(_sentences(rows)) == ["<num> quản lý sách và độc giả của thư viện"]


def test_zone_changes_break_sentences() -> None:
    rows = ["Kết luận của chương", "[1] Nguyễn Văn Bình (2020), Giáo trình"]
    sentences = _sentences(rows, [BODY, Zone.REFERENCES])
    assert [s.zone for s in sentences] == [BODY, Zone.REFERENCES]


def test_running_headers_do_not_cut_the_body_sentence() -> None:
    rows = ["Hệ thống quản", "Đồ án tốt nghiệp", "12", "lý sách tốt."]
    sentences = _sentences(rows, [BODY, HEADER, HEADER, BODY])
    assert _texts(sentences) == ["hệ thống quản lý sách tốt", "đồ án tốt nghiệp", "<num>"]
    assert [s.zone for s in sentences] == [BODY, HEADER, HEADER]
    assert [s.start for s in sentences] == [0, 3, 7]


def test_a_hyphen_joined_word_belongs_to_one_sentence() -> None:
    rows = ["cơ sở dữ liệu (rela-", "tional database) gồm các bảng."]
    assert _texts(_sentences(rows)) == ["cơ sở dữ liệu relational database gồm các bảng"]


def test_one_zone_per_line() -> None:
    lines = _lines("một dòng")
    with pytest.raises(ValueError, match="one zone per line"):
        segment(normalize(lines)[0], lines, [])


# ----------------------------------------------------------------------------- fixture


def _key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).replace(chr(0xFB01), "fi").split())


def _truth_zones(pdf: Path, lines: Sequence[Line]) -> list[Zone]:
    """The truth zone of each extracted line (they match the drawn lines: test_plumber)."""
    truth: dict[str, Any] = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    by_line = {(t["page"], _key(t["text"])): Zone(t["zone"]) for t in truth["lines"]}
    return [by_line[(line.page, _key(line.text))] for line in lines]


@pytest.mark.parametrize("name", ["word_style", "latex_style"])
def test_fixture_sentences(synthetic_pdfs: dict[str, Path], name: str) -> None:
    pdf = synthetic_pdfs[name]
    result = extract_checked(pdf, SETTINGS)
    zones = _truth_zones(pdf, result.lines)
    tokens, _ = normalize(result.lines, zones)
    sentences = segment(tokens, result.lines, zones)

    assert [t for s in sentences for t in s.tokens] == tokens  # a partition, in document order
    starts = [s.start for s in sentences]
    assert starts == sorted(starts) and len(set(starts)) == len(starts)

    texts = _texts(sentences)
    assert (
        "trong những năm gần đây nhu cầu tra cứu và mượn sách tại các thư viện trường học "
        "ngày càng tăng"
    ) in texts
    assert (
        "dữ liệu được lưu trong một cơ sở dữ liệu quan hệ relational database gồm các bảng "
        "sách độc giả và phiếu mượn"
    ) in texts
    assert any("hướng dẫn ths lê thị hoa" in t for t in texts)  # "ThS." does not end a sentence
    header = "đồ án tốt nghiệp xây dựng hệ thống quản lý thư viện"
    assert texts.count(header) == 8  # every page after the cover
    assert all(s.zone is HEADER for s in sentences if " ".join(t.text for t in s.tokens) == header)
