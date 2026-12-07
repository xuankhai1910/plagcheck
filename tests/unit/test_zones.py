"""Rule-based zones (engine/zones.py): unit rules on built pages, accuracy on the fixtures."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from plagcheck.config import Settings
from plagcheck.engine.extract import plumber, poppler
from plagcheck.engine.models import (
    BBox,
    CodeDetection,
    ExtractionResult,
    Extractor,
    Line,
    Page,
    QualityReport,
    Word,
    Zone,
)
from plagcheck.engine.zones import (
    code_signals,
    has_leaders,
    is_appendix_heading,
    is_entry,
    is_front_matter_heading,
    is_monospace,
    is_references_heading,
    label_zones,
    page_ranges,
)

SETTINGS = Settings(_env_file=None)
ZS = SETTINGS.zones
W, H = 595.0, 842.0
ELLIPSIS, EN_DASH = chr(0x2026), chr(0x2013)
BODY_TEXT = "Hệ thống quản lý thư viện giúp sinh viên tra cứu và mượn sách."
LONG_TEXT = "Kết quả khảo sát cho thấy phần lớn sinh viên dùng thư viện mỗi tuần."
HEADER = "Đồ án tốt nghiệp 2026"
WATERMARK = "Tải tại https://tailieu.example.vn"

# A row of a built page: text, top, and optionally x0 / centred / font.
Row = tuple[str, float] | tuple[str, float, dict[str, Any]]


def _line(text: str, page: int, top: float, opts: dict[str, Any] | None = None) -> Line:
    opts = opts or {}
    words = text.split()
    widths = [6.0 * len(w) for w in words]
    total = sum(widths) + 4.0 * (len(words) - 1)
    x = (W - total) / 2 if opts.get("centred") else float(opts.get("x0", 72.0))
    out = []
    for word, width in zip(words, widths, strict=True):
        out.append(Word(word, page, BBox(x, top, x + width, top + 12), font=opts.get("font")))
        x += width + 4.0
    return Line(tuple(out))


def _page(number: int, rows: Sequence[Row]) -> Page:
    lines = tuple(_line(r[0], number, r[1], r[2] if len(r) == 3 else None) for r in rows)
    chars = sum(len(w.text) for line in lines for w in line.words)
    return Page(number, W, H, lines, chars, chars < 50)


def _result(
    pages: Sequence[Sequence[Row]], extractor: Extractor = Extractor.PDFPLUMBER
) -> ExtractionResult:
    built = tuple(_page(n, rows) for n, rows in enumerate(pages, start=1))
    return ExtractionResult(built, QualityReport(len(built), 0, 0), extractor)


def _labelled(pages: Sequence[Sequence[Row]], **kw: Any) -> list[tuple[int, str, Zone]]:
    result = _result(pages, **kw)
    zones = label_zones(result, ZS).zones
    return [(line.page, line.text, z) for line, z in zip(result.lines, zones, strict=True)]


def _zone_of(labelled: list[tuple[int, str, Zone]], page: int, text: str) -> Zone:
    (zone,) = [z for p, t, z in labelled if p == page and t == text]
    return zone


def _body_page(top: float = 200.0, n: int = 3) -> list[Row]:
    return [(BODY_TEXT, top + 20 * i) for i in range(n)]


# ----------------------------------------------------------------------------- keyword helpers


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("LỜI CẢM ƠN", True),
        ("Lời cảm ơn", True),
        ("CHƯƠNG 1. TỔNG QUAN", True),
        ("MỤC LỤC", True),
        ("ABSTRACT", True),
        ("Lời cảm ơn chân thành của em gửi đến thầy cô trong khoa đã giúp đỡ em", False),
        ("LỜI CẢM ƠN 3", False),  # a table-of-contents entry
        (f"MỞ ĐẦU {'.' * 20}", False),  # an entry that lost its page number
        ("Hệ thống quản lý", False),
    ],
)
def test_front_matter_headings(text: str, expected: bool) -> None:
    assert is_front_matter_heading(_line(text, 1, 100), ZS) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("TÀI LIỆU THAM KHẢO", True),
        ("Tài liệu tham khảo", True),
        ("5. TÀI LIỆU THAM KHẢO", True),
        ("DANH MỤC TÀI LIỆU THAM KHẢO", True),
        ("REFERENCES", True),
        ("TÀI LIỆU THAM KHẢO 52", False),  # entry
        ("Các tài liệu tham khảo được liệt kê ở cuối", False),
    ],
)
def test_references_headings(text: str, expected: bool) -> None:
    assert is_references_heading(_line(text, 1, 100), ZS) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("PHỤ LỤC", True),
        ("PHỤ LỤC A: MÃ NGUỒN", True),
        ("Phụ lục A: Mã nguồn", True),
        ("Appendix 2. Survey", True),
        ("Phụ lục 2 - Khảo sát", True),
        ("Phụ lục 1 trình bày các bảng số liệu", False),  # body sentence
        ("Phụ lục", False),  # mixed case without a number: not enough
        ("PHỤ LỤC 61", False),  # entry
    ],
)
def test_appendix_headings(text: str, expected: bool) -> None:
    assert is_appendix_heading(_line(text, 1, 100), ZS) is expected


@pytest.mark.parametrize(
    ("text", "leaders"),
    [
        ("1.1 Mục tiêu . . . . . . 5", True),
        ("1.1 Mục tiêu ............ 5", True),
        (f"1.1 Mục tiêu {ELLIPSIS * 6} 5", True),
        ("Họ và tên: ________", True),
        ("Các công cụ như Git, Docker, v.v. được dùng...", False),
        ("Kết thúc...", False),
    ],
)
def test_leaders(text: str, leaders: bool) -> None:
    assert has_leaders(text) is leaders


@pytest.mark.parametrize(
    ("text", "entry"),
    [
        ("1.1 Mục tiêu 5", True),
        ("Lời mở đầu iv", True),
        ("Kết quả (12)", True),
        ("12", False),
        ("1.1 Mục tiêu...........5", True),  # S11: page number glued to the leaders and title
        ("Lời mở đầu.......iv", True),
        ("Kết luận và hướng phát triển....", False),  # leaders, no page number
        ("Phiên bản 2.0.1.3", False),
    ],
)
def test_entries(text: str, entry: bool) -> None:
    assert is_entry(_line(text, 1, 100)) is entry


@pytest.mark.parametrize(
    ("font", "mono"),
    [
        ("LMMono10-Regular", True),
        ("ABCDEE+CourierNewPSMT", True),
        ("Consolas", True),
        ("SFTT1000", True),
        ("TimesNewRomanPSMT", False),
        (None, False),
    ],
)
def test_monospace_fonts(font: str | None, mono: bool) -> None:
    assert is_monospace(font) is mono


# ----------------------------------------------------------------------------- header / footer


def test_running_headers_and_page_numbers() -> None:
    pages: list[list[Row]] = [
        [(HEADER.replace("2026", str(2020 + n)), 40), *_body_page(), (str(n), 800)]
        for n in range(1, 5)
    ]
    pages[0].append(("Một dòng ở đáy trang", 790, {"x0": 300.0}))  # in the band, not repeated
    labelled = _labelled(pages)
    for page in range(1, 5):
        assert (
            _zone_of(labelled, page, HEADER.replace("2026", str(2020 + page))) is Zone.HEADER_FOOTER
        )
        assert _zone_of(labelled, page, str(page)) is Zone.HEADER_FOOTER
    assert _zone_of(labelled, 1, "Một dòng ở đáy trang") is Zone.BODY
    assert {z for _, t, z in labelled if t == BODY_TEXT} == {Zone.BODY}


@pytest.mark.parametrize("number", ["- 12 -", "Trang 3", "Page 3/10", "iv", "(5)", "[7]"])
def test_lone_page_numbers_in_the_band(number: str) -> None:
    labelled = _labelled([[*_body_page(), (number, 810)]])
    assert _zone_of(labelled, 1, number) is Zone.HEADER_FOOTER


def test_a_lone_number_outside_the_band_is_body() -> None:
    labelled = _labelled([[*_body_page(), ("12", 400)]])
    assert _zone_of(labelled, 1, "12") is Zone.BODY


def test_header_needs_the_whole_line_in_the_band() -> None:
    top = ZS.edge_band * H - 6  # straddles the band edge
    labelled = _labelled([[(HEADER, top), *_body_page()] for _ in range(4)])
    assert {z for _, t, z in labelled if t == HEADER} == {Zone.BODY}


def test_watermark_repeats_at_the_same_height_on_most_pages() -> None:
    link = "<a href='https://example.vn/page?id=1'>"
    pages: list[list[Row]] = []
    for n in range(1, 9):
        rows: list[Row] = [*_body_page(), (WATERMARK, 770)]
        if n in (2, 5, 7):  # a code line with a link, at one height, on 3 pages of 8
            rows.append((link, 500))
        pages.append(rows)
    labelled = _labelled(pages)
    assert {z for _, t, z in labelled if t == WATERMARK} == {Zone.HEADER_FOOTER}
    assert {z for _, t, z in labelled if t == link} == {Zone.BODY}


def test_watermark_at_changing_heights_is_body() -> None:
    pages = [[*_body_page(), (WATERMARK, 300 + 60 * n)] for n in range(4)]
    labelled = _labelled(pages)
    assert {z for _, t, z in labelled if t == WATERMARK} == {Zone.BODY}


# ----------------------------------------------------------------------------- cover


def test_cover_is_the_pages_before_the_first_front_matter_heading() -> None:
    cover: list[Row] = [("TRƯỜNG ĐẠI HỌC", 120, {"centred": True}), ("ĐỒ ÁN", 300)]
    labelled = _labelled([cover, cover, [("LỜI CẢM ƠN", 100), *_body_page()]])
    assert {z for p, _, z in labelled if p in (1, 2)} == {Zone.COVER}
    assert _zone_of(labelled, 3, "LỜI CẢM ƠN") is Zone.BODY


def test_cover_has_at_most_max_cover_pages() -> None:
    pages: list[list[Row]] = [_body_page() for _ in range(8)]
    pages.append([("CHƯƠNG 1. TỔNG QUAN", 100), *_body_page()])
    labelled = _labelled(pages)
    covered = sorted({p for p, _, z in labelled if z is Zone.COVER})
    assert covered == list(range(1, ZS.max_cover_pages + 1))


def test_a_wrapped_line_starting_in_lowercase_is_not_a_front_matter_heading() -> None:
    # The last line of a sentence that wraps before "danh mục của cửa hàng." (synthetic set,
    # seeds 20261208 / 20261209): pages 1-3 were taken for a cover.
    wrapped = [*_body_page(), ("danh mục của cửa hàng.", 260)]
    labelled = _labelled([_body_page(), _body_page(), _body_page(), wrapped])
    assert {z for _, _, z in labelled} == {Zone.BODY}
    assert not is_front_matter_heading(_line("danh mục của cửa hàng.", 4, 260), ZS)
    assert is_front_matter_heading(_line("Danh mục hình ảnh", 4, 260), ZS)


def test_no_front_matter_heading_no_cover() -> None:
    labelled = _labelled([_body_page(), _body_page()])
    assert {z for _, _, z in labelled} == {Zone.BODY}


# ----------------------------------------------------------------------------- toc / lists


def _toc_rows(entries: Sequence[str], top: float = 120) -> list[Row]:
    return [(e, top + 20 * i) for i, e in enumerate(entries)]


def test_toc_block_runs_across_pages_and_keeps_wrapped_entries() -> None:
    page1 = _toc_rows(
        [
            "MỤC LỤC",
            "LỜI CẢM ƠN ........ i",
            "CHƯƠNG 1. TỔNG QUAN ........ 1",
            "1.1 Lý do chọn đề tài và mục tiêu của đề tài",  # wrapped entry
            "nghiên cứu ........ 2",
        ]
    )
    page2 = _toc_rows(["1.2 Phạm vi ........ 3", "CHƯƠNG 2. PHÂN TÍCH ........ 9", "KẾT LUẬN 40"])
    page3 = [("CHƯƠNG 1. TỔNG QUAN", 100), *_body_page()]
    labelled = _labelled([page1, page2, page3])
    assert {z for p, _, z in labelled if p in (1, 2)} == {Zone.TOC}
    assert {z for p, _, z in labelled if p == 3} == {Zone.BODY}


def test_toc_entries_without_page_numbers_keep_the_block_open() -> None:
    """S20: the entries kept their dot leaders but lost their page numbers."""
    leaders = "." * 30
    rows = _toc_rows(
        ["MỤC LỤC", f"MỞ ĐẦU{leaders}", f"CHƯƠNG I TỔNG QUAN{leaders}", f"1.1 Mục tiêu{leaders}"]
    )
    labelled = _labelled([rows, [("MỞ ĐẦU", 100), *_body_page()]])
    assert {z for p, _, z in labelled if p == 1} == {Zone.TOC}
    assert {z for p, _, z in labelled if p == 2} == {Zone.BODY}


def test_list_of_figures_block() -> None:
    rows = _toc_rows(["DANH MỤC HÌNH ẢNH", "Hình 1.1 Sơ đồ khối 5", "Hình 1.2 Sơ đồ ca sử dụng 7"])
    rows.append(("DANH MỤC BẢNG", 300))
    rows.append(("Bảng 2.1: Danh sách tác nhân 12", 320))
    labelled = _labelled([rows, [("LỜI MỞ ĐẦU", 100), *_body_page()]])
    assert {z for p, _, z in labelled if p == 1} == {Zone.LIST_OF_FIGURES}


def test_a_section_heading_ends_the_block_on_the_same_page() -> None:
    rows = _toc_rows(["MỤC LỤC", "1.1 Mục tiêu ........ 5", "LỜI MỞ ĐẦU", BODY_TEXT])
    labelled = _labelled([rows])
    assert [z for _, _, z in labelled] == [Zone.TOC, Zone.TOC, Zone.BODY, Zone.BODY]


def test_a_toc_page_without_entries_ends_the_block() -> None:
    rows = _toc_rows(["MỤC LỤC", "1.1 Mục tiêu ........ 5"])
    labelled = _labelled([rows, _body_page()])
    assert {z for p, _, z in labelled if p == 2} == {Zone.BODY}


def test_a_leader_line_outside_a_block_is_toc_only_with_a_page_number() -> None:
    rows: list[Row] = [
        *_body_page(),
        ("2.1 Yêu cầu ........ 14", 300),
        ("Họ tên: ...........", 320),
    ]
    labelled = _labelled([rows])
    assert _zone_of(labelled, 1, "2.1 Yêu cầu ........ 14") is Zone.TOC
    assert _zone_of(labelled, 1, "Họ tên: ...........") is Zone.BODY


def test_a_figure_entry_outside_a_block_is_list_of_figures() -> None:
    """S09: list-of-figures entries after the block closed, page number glued to the leaders."""
    rows: list[Row] = [*_body_page(), ("Hình 1.1 Sơ đồ khối của hệ thống...........5", 300)]
    labelled = _labelled([rows])
    assert _zone_of(labelled, 1, rows[-1][0]) is Zone.LIST_OF_FIGURES


def test_glued_page_numbers_after_a_wrapped_chapter_entry_are_toc() -> None:
    """S11: a wrapped ``CHƯƠNG …`` entry (no leaders, no page number on its first line) looks
    like a front-matter heading and closes the block; the next entries have their page number
    glued to the leaders and to the last title word. They are table-of-contents lines all the
    same. The wrapped line itself stays ``body`` (known residual, docs/findings/cross-check.md)."""
    leaders = "." * 11
    wrapped = "CHƯƠNG 1: TỔNG QUAN VỀ HỆ THỐNG QUẢN LÝ THƯ VIỆN TRƯỜNG"  # 12 words
    rows = _toc_rows(
        [
            "MỤC LỤC",
            f"LỜI CẢM ƠN{leaders}1",
            wrapped,
            f"VÀ CÁC CÔNG CỤ SỬ DỤNG{leaders}3",
            f"1.1 Lý do chọn đề tài{leaders}3",
            f"1.2 Mục tiêu của đề tài{leaders}4",
        ]
    )
    page2 = _toc_rows([f"2.1 Phân tích yêu cầu{leaders}12", f"KẾT LUẬN{leaders}40"])
    labelled = _labelled([rows, page2, [("LỜI MỞ ĐẦU", 100), *_body_page()]])
    toc = [(p, t) for p, t, z in labelled if z is Zone.TOC]
    assert (1, "MỤC LỤC") in toc and len(toc) == 7
    assert _zone_of(labelled, 1, wrapped) is Zone.BODY
    assert {z for p, _, z in labelled if p == 3} == {Zone.BODY}


# ------------------------------------------------------------------------- references / appendix


def test_references_from_the_last_heading_then_appendix() -> None:
    pages: list[list[Row]] = [
        _toc_rows(["MỤC LỤC", "TÀI LIỆU THAM KHẢO ........ 4", "PHỤ LỤC ........ 5"]),
        [("CHƯƠNG 1. TỔNG QUAN", 100), ("Tài liệu tham khảo của chương này nằm ở cuối đồ án", 140)],
        [("Tài liệu tham khảo", 100), ("[1] Nguyễn Văn A, Giáo trình cơ sở dữ liệu", 120)],
        [("TÀI LIỆU THAM KHẢO", 100), ("[1] Trần Thị B, Phân tích thiết kế hệ thống", 120)],
        [("PHỤ LỤC", 100), ("Bảng khảo sát sinh viên", 120)],
    ]
    labelled = _labelled(pages)
    assert _zone_of(labelled, 1, "TÀI LIỆU THAM KHẢO ........ 4") is Zone.TOC
    assert _zone_of(labelled, 2, "Tài liệu tham khảo của chương này nằm ở cuối đồ án") is Zone.BODY
    assert {z for p, _, z in labelled if p == 3} == {Zone.BODY}  # an earlier heading: not used
    assert {z for p, _, z in labelled if p == 4} == {Zone.REFERENCES}
    assert {z for p, _, z in labelled if p == 5} == {Zone.APPENDIX}


def test_appendix_in_the_first_half_without_references_is_body() -> None:
    pages: list[list[Row]] = [[("PHỤ LỤC", 100), *_body_page()]] + [_body_page() for _ in range(3)]
    labelled = _labelled(pages)
    assert {z for _, _, z in labelled} == {Zone.BODY}


def test_appendix_in_the_second_half() -> None:
    pages: list[list[Row]] = [_body_page() for _ in range(3)]
    pages.append([("Phụ lục A: Mã nguồn", 100), *_body_page()])
    labelled = _labelled(pages)
    assert {z for p, _, z in labelled if p == 4} == {Zone.APPENDIX}
    assert {z for p, _, z in labelled if p < 4} == {Zone.BODY}


# ----------------------------------------------------------------------------- code


def test_monospace_lines_are_code_by_font_on_pdfplumber_only() -> None:
    mono = {"font": "LMMono10-Regular"}
    rows: list[Row] = [*_body_page(), ("return total", 300, mono)]  # 2 content signals only
    rows.append(("Hàm main trả về 0", 320, {"font": "TimesNewRomanPSMT"}))
    result = _result([rows])
    labels = label_zones(result, ZS)
    assert labels.zones[3] is Zone.CODE and labels.zones[4] is Zone.BODY
    assert labels.stats.code_rule_disabled is False
    assert labels.stats.code_detection is CodeDetection.FONT

    content = label_zones(_result([rows], Extractor.PDFTOTEXT), ZS)
    assert content.zones[3] is Zone.BODY  # no font names, too few content signals
    assert content.stats.code_rule_disabled is True
    assert content.stats.code_detection is CodeDetection.CONTENT
    no_content = ZS.model_copy(update={"code_content_rule": False})
    assert label_zones(_result([rows], Extractor.PDFTOTEXT), no_content).stats.code_detection is (
        CodeDetection.OFF
    )


CODE_ROWS: list[Row] = [  # an invented listing, as pdftotext gives it (no font names)
    ("public class ShelfService", 300),
    ("{", 312),
    ("    private readonly ShelfStore _store;", 324, {"x0": 96.0}),
    ("    public int Count(string room)", 336, {"x0": 96.0}),
    ("    {", 348, {"x0": 96.0}),
    ("        // returns the number of shelves", 360, {"x0": 120.0}),
    ("        return _store.Shelves.Where(s => s.Room == room).Count();", 372, {"x0": 120.0}),
    ("    }", 384, {"x0": 96.0}),
    ("}", 396),
    ("SELECT r.Name, COUNT(s.Id) AS Shelves", 408),
    ("FROM Rooms r JOIN Shelves s ON s.RoomId = r.Id", 420),
]


def test_code_by_content_on_pdftotext() -> None:
    rows: list[Row] = [*_body_page(), *CODE_ROWS, (LONG_TEXT, 440)]
    labelled = _labelled([rows], extractor=Extractor.PDFTOTEXT)
    zones = [z for _, _, z in labelled]
    assert zones[:3] == [Zone.BODY] * 3
    assert zones[3:-1] == [Zone.CODE] * len(CODE_ROWS)  # the comment line: between two code lines
    assert zones[-1] is Zone.BODY
    between = [*CODE_ROWS[:2], ("Bảng sách trong kho", 316), *CODE_ROWS[2:]]
    zones = [z for _, _, z in _labelled([[*_body_page(), *between]], extractor=Extractor.PDFTOTEXT)]
    assert zones[5] is Zone.BODY  # Vietnamese line between two code lines


@pytest.mark.parametrize(
    ("text", "signals"),
    [
        ("}", 3),  # ends with }, symbols, no Vietnamese word
        ("var total = items.Sum(x => x.Price);", 5),  # ;, symbols, keyword, identifier, no Vi
        ("public class ShelfService", 3),  # two keywords first, no Vietnamese word
        ("GROUP BY r.Name ORDER BY Shelves DESC;", 4),  # ;, keyword, identifier, no Vi
        ("The library opens at eight in the morning.", 1),  # English prose: no Vietnamese only
        ("Python and JavaScript are popular (see chapter 2).", 1),  # PascalCase is not code
        ("for example, readers return books on time", 1),  # "for" is not a keyword
    ],
)
def test_code_signals(text: str, signals: int) -> None:
    line = _line(text, 1, 100)
    assert code_signals(line, 72.0, W, ZS) == signals


def test_vietnamese_lines_are_never_code_by_content() -> None:
    for text in ("Hàm tính(x) trả về giá trị = 0;", "Ví dụ: if (x > 0) { đếm++; }"):
        assert code_signals(_line(text, 1, 100), 72.0, W, ZS) == -1
    mixed = _line("x = tong(a, b) + hieu(c, d); // tổng", 1, 100)  # 1 Vietnamese word of 6
    assert code_signals(mixed, 72.0, W, ZS) > 0


# Vietnamese prose in a table cell, with code-like marks (DECISIONS 2026-12-07).
TABLE_PROSE = "Trường này lưu mã sách; mỗi cuốn sách có một mã riêng (khóa chính) = id;"


def test_vietnamese_prose_in_a_table_is_never_code() -> None:
    mono = {"font": "CourierNewPSMT"}
    # By font: a table typeset in a monospace font.
    rows: list[Row] = [*_body_page(), (TABLE_PROSE, 300, mono), ("return total;", 320, mono)]
    zones = label_zones(_result([rows]), ZS, SETTINGS.quality).zones
    assert zones[3] is Zone.BODY and zones[4] is Zone.CODE
    off = ZS.model_copy(update={"code_prose_guard": False})
    assert label_zones(_result([rows]), off, SETTINGS.quality).zones[3] is Zone.CODE
    # By smoothing: a prose cell between two code rows, even with few Vietnamese words.
    plain = "Truong nay luu ma sach cua thu vien va moi cuon có một ma rieng;"  # 2 of 15 accented
    between = [*CODE_ROWS[:2], (plain, 316, {"x0": 96.0}), *CODE_ROWS[2:]]
    zones = label_zones(_result([[*_body_page(), *between]], Extractor.PDFTOTEXT), ZS).zones
    assert zones[5] is Zone.BODY
    zones = label_zones(_result([[*_body_page(), *between]], Extractor.PDFTOTEXT), off).zones
    assert zones[5] is Zone.CODE  # what the guard stops
    # A short cell is not prose: the table rule stays as approved.
    short = [*CODE_ROWS[:2], ("mã sách", 316, {"x0": 96.0}), *CODE_ROWS[2:]]
    zones = label_zones(_result([[*_body_page(), *short]], Extractor.PDFTOTEXT), ZS).zones
    assert zones[5] is Zone.BODY  # still blocked by the Vietnamese-word share


def test_database_column_rows_stay_code() -> None:
    rows: list[Row] = [*_body_page()]
    for n, cell in enumerate(("book_id int(11) Not Null", "title varchar(255) Not Null")):
        rows.append((cell, 300 + 12 * n, {"x0": 96.0}))
    zones = label_zones(_result([rows], Extractor.PDFTOTEXT), ZS, SETTINGS.quality).zones
    assert zones[3:] == (Zone.CODE, Zone.CODE)


def test_indented_lines_and_lists_keep_their_labels() -> None:
    indented = _line("return x", 1, 100, {"x0": 120.0})
    assert code_signals(indented, 72.0, W, ZS) == 3  # keyword, no Vietnamese word, indented
    toc = [("MỤC LỤC", 80), ("1.1 Thiết kế lớp ShelfService ........ 12", 100)]
    toc.append(("public void Count() { return; } ........ 13", 112))
    labelled = _labelled([toc, _body_page(), _body_page()], extractor=Extractor.PDFTOTEXT)
    assert {z for p, _, z in labelled if p == 1} == {Zone.TOC}


def test_a_line_with_few_monospace_words_is_body() -> None:
    line = Line(
        (
            Word("Lệnh", 1, BBox(72, 300, 100, 312), font="Times"),
            Word("git", 1, BBox(104, 300, 122, 312), font="Courier"),
            Word("commit", 1, BBox(126, 300, 162, 312), font="Times"),
            Word("ghi", 1, BBox(166, 300, 184, 312), font="Times"),
        )
    )
    page = Page(1, W, H, (line,), 17, True)
    result = ExtractionResult((page,), QualityReport(1, 0, 0), Extractor.PDFPLUMBER)
    assert label_zones(result, ZS).zones == (Zone.BODY,)


# ----------------------------------------------------------------------------- captions


def test_captions() -> None:
    rows: list[Row] = [
        (LONG_TEXT, 100),
        (LONG_TEXT, 120),
        ("Hình 2.1: Sơ đồ khối", 160),  # separator, left-aligned
        ("Hình 2.2 Sơ đồ ca", 200, {"centred": True}),  # centred, narrow
        ("sử dụng của hệ thống", 214, {"centred": True}),  # continuation right below
        ("Bảng 3. Kết quả", 260),
        ("Hình 2 cho thấy kết quả tốt hơn so với phương án cũ của nhóm", 300),
        ("Một dòng căn giữa", 400, {"centred": True}),  # centred, but not after a caption
        # A bare "-" between ":" and the en dash once made a character range in the separator
        # class: any character after the number counted as a separator.
        ("Bảng 3 tổng hợp kết quả khảo sát của sinh viên năm cuối", 440),
        (f"Hình 2-1 {EN_DASH} Kiến trúc", 480),
    ]
    labelled = _labelled([rows])
    zones = [z for _, _, z in labelled]
    assert zones == [
        Zone.BODY,
        Zone.BODY,
        Zone.CAPTION,
        Zone.CAPTION,
        Zone.CAPTION,
        Zone.CAPTION,
        Zone.BODY,
        Zone.BODY,
        Zone.BODY,
        Zone.CAPTION,
    ]


# ----------------------------------------------------------------------------- stats, ranges


def test_stats_count_lines_and_words_per_zone() -> None:
    pages = [[(HEADER, 40), *_body_page()] for _ in range(3)]
    labels = label_zones(_result(pages), ZS)
    assert labels.stats.lines[Zone.HEADER_FOOTER] == 3
    assert labels.stats.lines[Zone.BODY] == 9
    assert labels.stats.words[Zone.HEADER_FOOTER] == 3 * len(HEADER.split())
    assert sum(labels.stats.lines.values()) == 12
    assert set(labels.stats.lines) == set(Zone)


def test_page_ranges_join_consecutive_pages() -> None:
    lines = [_line("x", p, 100) for p in (1, 2, 3, 5, 7, 8)]
    zones = [Zone.BODY, Zone.BODY, Zone.BODY, Zone.BODY, Zone.CODE, Zone.BODY]
    assert page_ranges(lines, zones) == {Zone.BODY: [(1, 3), (5, 5), (8, 8)], Zone.CODE: [(7, 7)]}


# ----------------------------------------------------------------------------- fixtures

TEXT_FIXTURES = [
    "word_style",
    "latex_style",
    "figure_heavy",
    "blank_40",
    "english",
    "code_heavy",
    "owner_password",
    "garbage_english",
    "ascii_garbage",
]
MIN_ACCURACY = 0.95  # PLAN M1, acceptance criterion 4


def _key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).replace(chr(0xFB01), "fi").split())


def _check_against_truth(
    pdf: Path, result: ExtractionResult, track: Callable[[str], None] | None = None
) -> None:
    truth: dict[str, Any] = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    by_line = {(t["page"], _key(t["text"])): Zone(t["zone"]) for t in truth["lines"]}
    # Structure only: the per-page gate (tested below) would relabel the garbage fixtures.
    labels = label_zones(result, ZS, SETTINGS.quality.model_copy(update={"page_gate": False}))
    expected = [by_line[(line.page, _key(line.text))] for line in result.lines]
    raw = sum(a is b for a, b in zip(labels.zones, expected, strict=True))
    if track is not None:
        track(
            f"zones vs raw truth, {labels.stats.code_detection.value}, {pdf.stem}: "
            f"{raw / len(expected):.1%} ({raw}/{len(expected)} lines)"
        )
    if labels.stats.code_detection is CodeDetection.OFF:
        # No code rule ran: code lines are body (DECISIONS 2026-12-04).
        expected = [Zone.BODY if z is Zone.CODE else z for z in expected]
    right = sum(a is b for a, b in zip(labels.zones, expected, strict=True))
    assert right / len(expected) >= MIN_ACCURACY, (pdf.name, right, len(expected))
    lists = {Zone.TOC, Zone.LIST_OF_FIGURES}
    for got, want in zip(labels.zones, expected, strict=True):
        assert not (want in lists and got is Zone.BODY), pdf.name


def _raw(pages: tuple[Page, ...], extractor: Extractor) -> ExtractionResult:
    """Pages as extracted, without the gate (garbage fixtures fail it)."""
    return ExtractionResult(pages, QualityReport(len(pages), 0, 0), extractor)


@pytest.mark.parametrize("name", TEXT_FIXTURES)
def test_fixture_zones_with_pdfplumber(
    synthetic_pdfs: dict[str, Path], name: str, track: Callable[[str], None]
) -> None:
    pdf = synthetic_pdfs[name]
    _check_against_truth(pdf, _raw(plumber.extract(pdf, SETTINGS), Extractor.PDFPLUMBER), track)


@pytest.mark.docker
@pytest.mark.parametrize("name", TEXT_FIXTURES)
def test_fixture_zones_with_pdftotext(
    synthetic_pdfs: dict[str, Path], name: str, track: Callable[[str], None]
) -> None:
    pdf = synthetic_pdfs[name]
    pages = poppler.extract(pdf, SETTINGS)
    assert pages is not None
    _check_against_truth(pdf, _raw(pages, Extractor.PDFTOTEXT), track)


# ----------------------------------------------------------------------------- per-page gate

GARBAGE_LINE = "Xqz trbk uzk plw mno qyt vvb hhk jjr ttq zzk wqp"


def test_an_unreadable_page_loses_its_body_lines_only() -> None:
    header: list[Row] = [(HEADER, 30)]
    garbage: list[Row] = [(GARBAGE_LINE, 200), (GARBAGE_LINE, 220)]
    result = _result([header + _body_page(), header + garbage, header + _body_page()])
    labels = label_zones(result, ZS, SETTINGS.quality)
    assert labels.stats.unreadable_pages == (2,)
    got = {(line.page, z) for line, z in zip(result.lines, labels.zones, strict=True)}
    assert (2, Zone.UNREADABLE) in got
    assert (2, Zone.BODY) not in got
    assert (2, Zone.HEADER_FOOTER) in got  # the running header is not judged nor relabelled
    assert {z for p, z in got if p != 2} == {Zone.BODY, Zone.HEADER_FOOTER}


def test_the_page_gate_can_be_turned_off() -> None:
    result = _result([_body_page(), [(GARBAGE_LINE, 200), (GARBAGE_LINE, 220)]])
    off = SETTINGS.quality.model_copy(update={"page_gate": False})
    labels = label_zones(result, ZS, off)
    assert labels.stats.unreadable_pages == ()
    assert Zone.UNREADABLE not in labels.zones


def _garbage_split(pdf: Path, result: ExtractionResult) -> tuple[set[int], set[int], set[int]]:
    """Criterion 14 on words: (garbage pages, pages with a matched word, pages with an
    unreadable word)."""
    truth: dict[str, Any] = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    labels = label_zones(result, ZS, SETTINGS.quality)
    matched, unreadable = set(), set()
    for line, zone in zip(result.lines, labels.zones, strict=True):
        if zone in (Zone.BODY, Zone.CAPTION):
            matched.add(line.page)
        if zone is Zone.UNREADABLE:
            unreadable.add(line.page)
    assert labels.stats.unreadable_pages == tuple(sorted(unreadable))
    return set(truth["garbage_pages"]), matched, unreadable


def _assert_criterion_14(pdf: Path, result: ExtractionResult) -> None:
    garbage, matched, unreadable = _garbage_split(pdf, result)
    assert garbage and not garbage & matched  # every garbage word is out of the matched zones
    assert unreadable <= garbage  # no good page loses a word
    good = set(range(1, len(result.pages) + 1)) - garbage
    assert good <= matched


def test_mixed_garbage_with_pdfplumber(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["mixed_garbage"]
    _assert_criterion_14(pdf, _raw(plumber.extract(pdf, SETTINGS), Extractor.PDFPLUMBER))


@pytest.mark.docker
def test_mixed_garbage_with_pdftotext(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["mixed_garbage"]
    pages = poppler.extract(pdf, SETTINGS)
    assert pages is not None
    _assert_criterion_14(pdf, _raw(pages, Extractor.PDFTOTEXT))


def test_a_near_empty_page_is_not_judged() -> None:
    short = "Xqz trbk uzk plw mno qyt vvb hhk jjr ttq"  # 10 letter tokens, < 50 characters
    result = _result([_body_page(), [(short, 200)]])
    assert result.pages[1].near_empty
    assert label_zones(result, ZS, SETTINGS.quality).stats.unreadable_pages == ()
