"""Joining the pieces of syllables split by pdfplumber ("c ần", "hi ển"): join_split_syllables.

Words are built by hand: the real cause (stacked marks drawn as separate glyphs, findings
split-syllables.md) cannot be reproduced with ReportLab, which pdfplumber reads back whole.
"""

from __future__ import annotations

import unicodedata

import pytest

from plagcheck.config import ExtractionSettings
from plagcheck.engine.extract.quality import join_split_syllables, joinable, split_pairs
from plagcheck.engine.models import BBox, Line, Page, Word

ON = ExtractionSettings(split_join=True)
SIZE = 12.0
SPACE = 0.22 * SIZE  # a word space on the samples (findings: median gap ~0.2 of the size)


def row(*pieces: tuple[str, float] | tuple[str, float, float]) -> list[Word]:
    """Words left to right: (text, gap before it as a share of SIZE[, font size])."""
    words: list[Word] = []
    x = 10.0
    for piece in pieces:
        text, gap = piece[0], piece[1]
        size = piece[2] if len(piece) == 3 else SIZE
        x += gap * SIZE
        width = 6.0 * len(text)
        words.append(Word(text, 1, BBox(x, 100.0, x + width, 100.0 + size), "Font", size))
        x += width
    return words


def page_of(words: list[Word]) -> Page:
    return Page(1, 600.0, 800.0, (Line(tuple(words)),), chars=50, near_empty=False)


def texts(page: Page) -> list[str]:
    return [w.text for w in page.words]


@pytest.mark.parametrize(
    ("pieces", "expected"),
    [
        ([("c", 0), ("ần", 0.0)], ["cần"]),
        ([("hi", 0), ("ển", 0.02)], ["hiển"]),  # both pieces are valid syllables
        ([("th", 0), ("ống", -0.01)], ["thống"]),  # slight overlap
        ([("Th", 0), ("ống", 0.0)], ["Thống"]),
        ([("h", 0), ("ệ", 0.0), ("t", 0.0)], ["hệt"]),  # split in three
        ([("(c", 0), ("ần)", 0.0)], ["(cần)"]),  # punctuation outside the junction is kept
        ([("hệ", 0), ("th", 0.22), ("ống", 0.0), ("này", 0.22)], ["hệ", "thống", "này"]),
    ],
)
def test_split_pieces_are_joined(pieces: list[tuple[str, float]], expected: list[str]) -> None:
    pages, joins = join_split_syllables((page_of(row(*pieces)),), ON)
    assert texts(pages[0]) == expected
    assert joins == len(pieces) - len(expected)


@pytest.mark.parametrize(
    "pieces",
    [
        [("và", 0), ("C", 0.22)],  # the C language after a word space
        [("ngôn", 0), ("ngữ", 0.22), ("c", 0.22)],
        [("c", 0), ("a", 0.6)],  # a missing glyph ("của" without "ủ"): wide gap
        [("kho", 0), ("n", 0.5)],
        [("đ", 0), ("án", -0.5)],  # overprinted / overlapping words
        [("c,", 0), ("ần", 0.0)],  # punctuation at the junction
        [("c", 0), ("-ần", 0.0)],
        [("thông", 0), ("tin", 0.0)],  # together not one syllable
        [("c", 0), ("3", 0.0)],
    ],
)
def test_other_neighbours_are_kept(pieces: list[tuple[str, float]]) -> None:
    words = row(*pieces)
    pages, joins = join_split_syllables((page_of(words),), ON)
    assert texts(pages[0]) == [w.text for w in words]
    assert joins == 0


def test_a_subscript_is_not_joined() -> None:
    """``a`` followed by a smaller ``i`` (a_i in a formula) touches it but is not one syllable."""
    words = row(("a", 0), ("i", 0.0, 8.0))
    assert not joinable(words[0], words[1], ON)


def test_on_by_default_and_off_leaves_pages_unchanged() -> None:
    assert ExtractionSettings().split_join  # PIPELINE_VERSION m2.11
    page = page_of(row(("c", 0), ("ần", 0.0)))
    pages, joins = join_split_syllables((page,), ExtractionSettings(split_join=False))
    assert pages == (page,) and joins == 0


def test_joined_word_keeps_page_font_and_union_bbox() -> None:
    words = row(("hi", 0), ("ển", 0.0), ("thị", 0.22))
    (page,), _ = join_split_syllables((page_of(words),), ON)
    joined = next(page.words)
    assert joined.bbox == words[0].bbox.union(words[1].bbox)
    assert (joined.page, joined.font, joined.size) == (1, "Font", SIZE)
    assert joined.bbox.within(page.width, page.height)
    assert len(page.lines) == 1


def test_size_falls_back_to_bbox_height() -> None:
    """pdftotext words carry no font size: the bbox height stands in."""
    a, b = row(("c", 0), ("ần", 0.0))
    assert joinable(Word(a.text, 1, a.bbox), Word(b.text, 1, b.bbox), ON)


def test_nfd_pieces_are_judged_as_nfc() -> None:
    a, b = row(("c", 0), (unicodedata.normalize("NFD", "ần"), 0.0))
    assert joinable(a, b, ON)


def test_gap_bounds_come_from_settings() -> None:
    a, b = row(("c", 0), ("ần", 0.15))
    assert not joinable(a, b, ON)
    assert joinable(a, b, ExtractionSettings(split_join=True, split_join_max_gap=0.2))


def test_split_pairs_is_the_text_only_signature() -> None:
    assert split_pairs(["hệ", "th", "ống", "c", "ần"]) == 2
    assert split_pairs(["hệ", "thống", "cần"]) == 0
    assert split_pairs(["c,", "ần"]) == 0  # punctuation at the junction
