"""report.pdf / highlight.pdf (M5-lite): one model, numbers that agree, boxes on the page."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from pathlib import Path

import pdfplumber
import pytest

from plagcheck.config import ReportSettings, Settings
from plagcheck.engine.models import BBox, Word
from plagcheck.engine.pipeline import PIPELINE_VERSION
from plagcheck.report.highlight_pdf import line_rects, read_highlight, write_highlight
from plagcheck.report.model import ReportData, build, largest_remainder, pct
from plagcheck.report.report_pdf import FOOTER, render_html, write_report
from tests.fixtures.report_case import ReportCase, build_report_case

SETTINGS = Settings(_env_file=None)


@pytest.fixture(scope="module")
def case(tmp_path_factory: pytest.TempPathFactory) -> ReportCase:
    return build_report_case(tmp_path_factory.mktemp("report_case"), SETTINGS)


@pytest.fixture(scope="module")
def data(case: ReportCase) -> ReportData:
    return build(
        case.result,
        case.layout,
        case.corpus.__getitem__,
        case.settings,
        "check.pdf",
        datetime(2026, 12, 9, 9, 0),
        PIPELINE_VERSION,
    )


@pytest.fixture(scope="module")
def highlight(case: ReportCase, data: ReportData, tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("highlight") / "highlight.pdf"
    write_highlight(case.check_pdf, out, data.passages, case.settings.report)
    return out


# ----------------------------------------------------------------------------- numbers


@pytest.mark.parametrize(
    ("parts", "whole"),
    [([1, 1, 1], 3), ([1, 1, 1], 7), ([5, 3, 2, 1], 13), ([2, 2], 9), ([], 10), ([0], 0)],
)
def test_largest_remainder_adds_up_to_the_rounded_total(parts: list[int], whole: int) -> None:
    total = round(sum(parts) * 1000 / whole) if whole else 0
    shares = largest_remainder(parts, whole, total)
    assert len(shares) == len(parts)
    assert sum(shares) == (total if parts else 0)
    for share, part in zip(shares, parts, strict=True):
        assert abs(share - (part * 1000 / whole if whole else 0)) < 1


def test_pct_uses_a_decimal_comma() -> None:
    assert (pct(0), pct(7), pct(123), pct(1000)) == ("0,0%", "0,7%", "12,3%", "100,0%")


def test_the_case_has_two_sources_and_own_text(data: ReportData, case: ReportCase) -> None:
    assert {s.source_id for s in data.sources} == {"A", "B"}
    assert 0 < case.result.stats.word_coverage < 1
    assert data.total_tenths == round(case.result.stats.word_coverage * 1000)


def test_source_shares_add_up_to_the_total(data: ReportData, case: ReportCase) -> None:
    assert sum(s.tenths for s in data.sources) == data.total_tenths
    assert data.verbatim_tenths + data.near_verbatim_tenths == data.total_tenths
    assert sum(s.words for s in data.sources) == case.result.stats.matched_words
    assert len({s.color for s in data.sources}) == len(data.sources)


def test_highlighted_words_are_the_credited_words(data: ReportData, case: ReportCase) -> None:
    hits = sum(w.hit for p in data.passages for pair in p.pairs for w in pair.check)
    assert hits == case.result.stats.matched_words
    for p in data.passages:  # each passage in the color of its source
        assert p.color == next(s.color for s in data.sources if s.source_id == p.source_id)
        assert any(w.hit for pair in p.pairs for w in pair.source)


def test_passages_are_numbered_in_reading_order(data: ReportData) -> None:
    assert [p.number for p in data.passages] == list(range(1, len(data.passages) + 1))
    firsts = [(p.words[0].page, p.words[0].bbox.top) for p in data.passages]
    assert [f[0] for f in firsts] == sorted(f[0] for f in firsts)
    assert sum(s.passages for s in data.sources) == len(data.passages)


def test_vietnamese_text_is_kept_in_the_report_model(data: ReportData) -> None:
    text = " ".join(w.text for p in data.passages for pair in p.pairs for w in pair.source)
    assert "hoà hợp" in text  # tone kept as drawn (hoà, not hòa)
    assert "file" in text  # ligature fi
    assert "relational" in text  # word broken by a line-end hyphen, rejoined


# ----------------------------------------------------------------------------- highlight


def test_line_rects_merge_words_of_one_line_only() -> None:
    s = ReportSettings()
    words = [
        Word("a", 1, BBox(10, 100, 20, 110)),
        Word("b", 1, BBox(23, 100, 35, 110)),  # same line, small gap: merged
        Word("c", 1, BBox(80, 100, 90, 110)),  # gap 45 > 1.5 heights: new rectangle
        Word("d", 1, BBox(10, 114, 20, 124)),  # next line
        Word("e", 2, BBox(10, 114, 20, 124)),  # next page
    ]
    assert line_rects(words, s) == [
        (1, BBox(10, 100, 35, 110)),
        (1, BBox(80, 100, 90, 110)),
        (1, BBox(10, 114, 20, 124)),
        (2, BBox(10, 114, 20, 124)),
    ]


def test_annotations_follow_the_report_numbers(data: ReportData, highlight: Path) -> None:
    annotations, bookmarks = read_highlight(highlight)
    assert all(re.fullmatch(r"\[\d+\]", a.title) for a in annotations)
    numbers = sorted({int(a.title[1:-1]) for a in annotations})
    assert numbers == [p.number for p in data.passages]
    # one annotation per passage and page
    pages = {(p.number, w.page) for p in data.passages for w in p.words}
    assert len(annotations) == len(pages)
    by_number = {p.number: p for p in data.passages}
    for a in annotations:
        p = by_number[int(a.title[1:-1])]
        assert a.content == p.popup
        assert a.content.startswith(f"[{p.number}] Nguồn {p.source_id} · trang nguồn ")
    marks = [(t, page) for t, page in bookmarks if t.startswith("Đoạn trùng")]
    assert [t for t, _ in marks] == [f"Đoạn trùng {p.number}" for p in data.passages]


def test_margin_numbers_sit_next_to_the_highlights(data: ReportData, highlight: Path) -> None:
    marks, _ = read_highlight(highlight, "FreeText")
    spans, _ = read_highlight(highlight)
    assert sorted((m.title, m.page) for m in marks) == sorted((h.title, h.page) for h in spans)
    for m in marks:
        assert m.content == m.title
        assert m.rect.within(m.page_width, m.page_height, tolerance=0)
        # in the margin: left of every highlight of the page
        assert all(m.rect.x1 <= h.rect.x0 for h in spans if h.page == m.page)
    for page in {m.page for m in marks}:  # numbers never overlap
        rects = [m.rect for m in marks if m.page == page]
        for i, a in enumerate(rects):
            for b in rects[i + 1 :]:
                assert min(a.x1, b.x1) <= max(a.x0, b.x0) or min(a.bottom, b.bottom) <= max(
                    a.top, b.top
                )


def test_annotation_boxes_lie_on_their_page(highlight: Path) -> None:
    annotations, _ = read_highlight(highlight)
    assert annotations
    for a in annotations:
        assert a.rect.within(a.page_width, a.page_height, tolerance=0)
        assert a.rect.x1 > a.rect.x0 and a.rect.bottom > a.rect.top


def test_highlight_keeps_the_original_text(case: ReportCase, highlight: Path) -> None:
    with pdfplumber.open(case.check_pdf) as a, pdfplumber.open(highlight) as b:
        assert len(a.pages) == len(b.pages)
        for pa, pb in zip(a.pages, b.pages, strict=True):
            assert pa.extract_text() == pb.extract_text()


# ----------------------------------------------------------------------------- report


def test_report_html_has_every_part(data: ReportData) -> None:
    html = render_html(data)
    for heading in ("1. Thông tin tài liệu", "2. Kết quả tổng", "3. Nguồn trùng", "4. Chi tiết"):
        assert heading in html
    assert FOOTER in html
    for p in data.passages:
        assert f"[{p.number}] Nguồn {p.source_id}" in html
    assert pct(data.total_tenths) in html


@pytest.mark.docker
def test_report_pdf_renders_vietnamese(data: ReportData, tmp_path: Path) -> None:
    out = tmp_path / "report.pdf"
    write_report(data, out)
    with pdfplumber.open(out) as pdf:
        text = unicodedata.normalize(
            "NFC", "\n".join(page.extract_text() or "" for page in pdf.pages)
        )
    for expected in (
        "Báo cáo kiểm tra trùng lặp",
        "Số trang không trích được chữ",
        "Mức cảnh báo",
        "Trùng lặp không đồng nghĩa với đạo văn",
        pct(data.total_tenths),
    ):
        assert unicodedata.normalize("NFC", expected) in text, expected
    # passage columns sit side by side, so their lines interleave in the extracted text:
    # every word of a copied sentence must be there, glyphs and tone marks intact
    words = set(text.split())
    for word in [
        "Hệ",
        "thống",
        "hướng",
        "tới",
        "sự",
        "hoà",
        "hợp",
        "giữa",
        "giao",
        "diện",
        "thân",
        "thiện",
    ]:
        assert word in words, word


# ----------------------------------------------------------------------------- colors, names


def _build(case: ReportCase, settings: Settings, names: dict[str, str] | None = None) -> ReportData:
    return build(
        case.result,
        case.layout,
        case.corpus.__getitem__,
        settings,
        "check.pdf",
        datetime(2026, 12, 9, 9, 0),
        PIPELINE_VERSION,
        names,
    )


def test_the_default_palette_has_16_distinct_colors() -> None:
    s = ReportSettings()
    assert len(s.palette) >= 16
    assert len({c.lower() for c in s.palette}) == len(s.palette)
    assert s.other_color.lower() not in {c.lower() for c in s.palette}


@pytest.mark.parametrize(
    "change",
    [{"palette": ("#ffd54f", "#FFD54F")}, {"other_color": "#ffd54f"}, {"palette": ("red",)}],
)
def test_palette_colors_are_distinct_hex(change: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="color"):
        ReportSettings(**{**ReportSettings().model_dump(), **change})


def test_no_two_displayed_sources_share_a_color(data: ReportData) -> None:
    colors = [s.color for s in data.sources]
    assert len(set(colors)) == len(colors)


def test_sources_beyond_the_palette_are_grouped_in_gray(case: ReportCase) -> None:
    report = ReportSettings(palette=("#ffd54f",))
    one_color = case.settings.model_copy(update={"report": report})
    data = _build(case, one_color)
    first, other = data.sources  # A or B keeps the color, the smaller one is grouped
    assert first.color == "#ffd54f" and first.members == 1
    assert other.color == report.other_color and other.members == 1
    assert other.label == "Nguồn khác (1 nguồn)"
    assert len({s.color for s in data.sources}) == len(data.sources)
    assert sum(s.tenths for s in data.sources) == data.total_tenths
    assert sum(s.passages for s in data.sources) == len(data.passages)
    grouped = {p.source_id for p in data.passages if p.color == report.other_color}
    assert grouped and first.source_id not in grouped


def test_file_names_are_shown_next_to_ids(case: ReportCase) -> None:
    data = _build(case, case.settings, {"A": "giao-trinh-a.pdf", "Q": "bai-kiem-tra.pdf"})
    dash = chr(0x2013)
    a = next(s for s in data.sources if s.source_id == "A")
    assert a.label == f"A {dash} giao-trinh-a.pdf"
    assert next(s for s in data.sources if s.source_id == "B").label == "B"  # no name known
    assert data.file_name == f"Q {dash} bai-kiem-tra.pdf"
    p = next(p for p in data.passages if p.source_id == "A")
    assert p.popup.startswith(f"[{p.number}] Nguồn A {dash} giao-trinh-a.pdf · trang nguồn ")
    assert f"A {dash} giao-trinh-a.pdf" in render_html(data)
