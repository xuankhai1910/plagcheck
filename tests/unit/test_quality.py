"""Vietnamese syllable classifier of the quality gate (engine/extract/quality.py)."""

from __future__ import annotations

import unicodedata

import pytest

from plagcheck.config import QualitySettings
from plagcheck.engine.extract.quality import (
    ENGLISH_FUNCTION_WORDS,
    TokenCounts,
    TokenKind,
    classify,
    is_accented_syllable,
    is_function_word,
    is_syllable,
    is_vietnamese_prose,
    page_readable,
    split_glued,
)


@pytest.mark.parametrize(
    "word",
    [
        "hoà", "hòa", "thuỷ", "thủy", "nghiêng", "người", "khuya", "quả", "gì", "giữa",
        "đường", "Việt", "ĐẠI", "uỷ", "ủy", "yêu", "oanh", "chuyện", "a",
    ],
)  # fmt: skip
def test_valid_syllables(word: str) -> None:
    assert is_syllable(word)
    assert is_syllable(unicodedata.normalize("NFD", word))


@pytest.mark.parametrize(
    "word", ["thểnhầm", "database", "file", "Hµ", "Néi", "hoàà", "xyz", "", "nghiêngg"]
)
def test_invalid_syllables(word: str) -> None:
    assert not is_syllable(word)


def test_two_tone_marks_are_invalid() -> None:
    assert not is_syllable("a\u0300\u0301")


@pytest.mark.parametrize(
    ("token", "pieces"),
    [("thểnhầm", ["thể", "nhầm"]), ("chỉđo", ["chỉ", "đo"]), ("ngữnghĩa", ["ngữ", "nghĩa"])],
)
def test_split_glued(token: str, pieces: list[str]) -> None:
    assert split_glued(token) == pieces


def test_split_glued_rejects_single_syllable_and_garbage() -> None:
    assert split_glued("nhầm") is None
    assert split_glued("qu¶n") is None


@pytest.mark.parametrize(
    ("token", "kind"),
    [
        ("hệ", TokenKind.VALID),
        ("thống,", TokenKind.VALID),  # edge punctuation is stripped
        ("(rela-", TokenKind.ASCII_OTHER),
        ("và/hoặc", TokenKind.VALID),
        ("ASP.NET", TokenKind.ASCII_OTHER),
        ("thểnhầm", TokenKind.GLUED),
        ("qu\xb6n", TokenKind.INVALID),  # TCVN3 "quản"
        ("H\xb5", TokenKind.INVALID),  # TCVN3 "Hà"
        ("2026", TokenKind.SKIP),
        ("...", TokenKind.SKIP),
        ("v1.2", TokenKind.SKIP),
    ],
)
def test_classify(token: str, kind: TokenKind) -> None:
    assert classify(token) is kind


def test_function_word_list_is_fixed_lowercase_english() -> None:
    assert len(ENGLISH_FUNCTION_WORDS) == 50
    assert all(w.isascii() and w.isalpha() and w.islower() for w in ENGLISH_FUNCTION_WORDS)
    assert {"the", "of", "and", "is", "which"} <= ENGLISH_FUNCTION_WORDS
    assert is_function_word("(The") and is_function_word("of,")
    assert not is_function_word("database") and not is_function_word("và")


def test_accented_syllable() -> None:
    assert is_accented_syllable("đường") and is_accented_syllable("Việt,")
    assert not is_accented_syllable("ca")  # valid but ASCII
    assert not is_accented_syllable("thểnhầm")  # glued, not a syllable


@pytest.mark.parametrize(
    ("text", "prose"),
    [
        ("Trường này lưu mã sách và mỗi cuốn sách có một mã riêng", True),
        ("mã sách", False),  # fewer than 8 letter tokens
        ("book_id int(11) Not Null primary key auto increment value", False),  # no accent
        ("The library opens at eight in the morning every day", False),  # English
        ("Xq7 trb ùzk plw mñò qyt vvb hhk jjr ttq", False),  # garbage: valid / D too low
    ],
)
def test_is_vietnamese_prose(text: str, prose: bool) -> None:
    assert is_vietnamese_prose(text.split(), QualitySettings(), 8) is prose


UNACCENTED = "he thong quan ly thu vien giup sinh vien tra cuu va muon sach tai truong"
GARBAGE = "Xqz trbk uzk plw mno qyt vvb hhk jjr ttq zzk wqp"


@pytest.mark.parametrize(
    ("text", "readable"),
    [
        ("Hệ thống quản lý thư viện giúp sinh viên tra cứu và mượn sách", True),  # accented
        (UNACCENTED, True),  # raw valid / L high, no accent (S25 p78-81)
        ("The library opens at eight in the morning every day of the week", True),  # English
        ("thểnhầm thốngquản lýthư việngiúp sinhviên tracứu vàmượn sách", True),  # glued (S06)
        (GARBAGE, False),
        ("Xqz trbk uzk", True),  # fewer letter tokens than page_min_letters: not judged
    ],
)
def test_page_readable(text: str, readable: bool) -> None:
    assert page_readable(TokenCounts.of(text.split()), QualitySettings()) is readable
