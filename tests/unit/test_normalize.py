"""Word -> token normalization with the token -> source word map (engine/normalize.py)."""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from plagcheck.config import Settings
from plagcheck.engine.extract import poppler
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.models import (
    BBox,
    ExtractionResult,
    Extractor,
    Line,
    QualityReport,
    Token,
    Word,
    Zone,
)
from plagcheck.engine.normalize import (
    NUM_TOKEN,
    NormalizeStats,
    clean_word,
    normalize,
    token_text,
    unify_tone,
)

SETTINGS = Settings(_env_file=None)


@pytest.mark.parametrize(
    ("word", "unified"),
    [
        ("hoà", "hòa"), ("hòa", "hòa"), ("thuỷ", "thủy"), ("thủy", "thủy"), ("khoẻ", "khỏe"),
        ("uỷ", "ủy"), ("hoàng", "hoàng"), ("hòang", "hoàng"), ("toán", "toán"),
        ("người", "người"), ("ngừơi", "người"), ("giữa", "giữa"), ("của", "của"), ("quả", "quả"),
        ("chuyện", "chuyện"), ("gì", "gì"), ("đoàn", "đoàn"), ("huýt", "huýt"), ("hoài", "hoài"),
        ("thuở", "thuở"), ("rượu", "rượu"), ("kìa", "kìa"), ("thuế", "thuế"),
        ("a", "a"), ("database", "database"), ("hoàà", "hoàà"), ("x", "x"), ("fà", "fà"),
    ],
)  # fmt: skip
def test_unify_tone(word: str, unified: str) -> None:
    assert unify_tone(word) == unified
    nfd = unicodedata.normalize("NFD", word)
    assert unify_tone(unicodedata.normalize("NFC", nfd)) == unified


def test_clean_word_counts_what_it_removes() -> None:
    stats = NormalizeStats()
    assert clean_word("\ufb01le", stats) == "file"
    assert clean_word("e\ufb03cient", stats) == "efficient"
    assert clean_word("(cid:12)(cid:7)", stats) == ""
    assert clean_word("\ue000Việt", stats) == "Việt"  # private-use bullet glyph
    assert clean_word("Vi\u200bệt\ufeff", stats) == "Việt"  # zero-width space, BOM: not counted
    assert clean_word(unicodedata.normalize("NFD", "Hướng"), stats) == "Hướng"
    assert (stats.ligatures, stats.cid_tokens, stats.private_use_chars) == (2, 2, 1)


@pytest.mark.parametrize(
    ("cleaned", "token"),
    [
        ("(Hoà),", "hòa"),
        ("THUỶ", "thủy"),
        ("2026", NUM_TOKEN),
        ("2.1:", NUM_TOKEN),
        ("12/2024", NUM_TOKEN),
        ("3,5%", NUM_TOKEN),
        ("v1.2", "v1.2"),
        ("ASP.NET", "asp.net"),
        ("và/hoặc", "và/hoặc"),
        ("infor\u00admation", "information"),  # soft hyphen inside a word
        ("...", None),
        ("___", None),
        ("\u2013", None),
    ],
)
def test_token_text(cleaned: str, token: str | None) -> None:
    assert token_text(cleaned) == token


# ----------------------------------------------------------------------------- lines


def _lines(*rows: Sequence[str], page: int = 1) -> list[Line]:
    lines = []
    for n, row in enumerate(rows):
        top = 100.0 + 20 * n
        words = [
            Word(t, page, BBox(50.0 * i, top, 50.0 * i + 40, top + 12)) for i, t in enumerate(row)
        ]
        lines.append(Line(tuple(words)))
    return lines


def _texts(tokens: Sequence[Token]) -> list[str]:
    return [t.text for t in tokens]


def test_normalize_keeps_word_indices() -> None:
    lines = _lines(["Hệ", "thống", "\u2014", "hoà", "hợp."], ["Năm", "2026", "(cid:3)"])
    tokens, stats = normalize(lines)
    assert _texts(tokens) == ["hệ", "thống", "hòa", "hợp", "năm", NUM_TOKEN]
    assert [t.words for t in tokens] == [(0,), (1,), (3,), (4,), (5,), (6,)]
    assert (stats.words, stats.tokens, stats.cid_tokens) == (8, 6, 1)


def test_line_end_hyphen_joins_the_next_line() -> None:
    lines = _lines(["cơ", "sở", "(rela-"], ["tional", "database)", "gồm"])
    tokens, stats = normalize(lines)
    assert _texts(tokens) == ["cơ", "sở", "relational", "database", "gồm"]
    assert tokens[2].words == (2, 3)  # two source words, two bboxes for the highlight
    assert stats.hyphen_joins == 1


@pytest.mark.parametrize(
    ("first", "second", "texts"),
    [
        (["kinh-"], ["tế", "xã", "hội"], ["kinh", "tế", "xã", "hội"]),  # two syllables: compound
        (["Hà-"], ["Nội"], ["hà", "nội"]),  # next line starts with a capital
        (["COVID-"], ["19"], ["covid", NUM_TOKEN]),
        (["e\u00ad"], ["mail"], ["email"]),  # soft hyphen
        (["infor\u2010"], ["mation"], ["information"]),  # U+2010 hyphen
        (["-"], ["tế"], ["tế"]),  # a lone dash is not a broken word
    ],
)
def test_line_end_hyphen_rules(first: list[str], second: list[str], texts: list[str]) -> None:
    assert _texts(normalize(_lines(first, second))[0]) == texts


def test_hyphen_join_skips_running_headers_but_not_zone_changes() -> None:
    lines = _lines(["broken", "algo-"], ["Đồ", "án", "tốt", "nghiệp"], ["rithm", "đúng"])
    body, header = Zone.BODY, Zone.HEADER_FOOTER
    tokens, _ = normalize(lines, [body, header, body])
    assert _texts(tokens) == ["broken", "algorithm", "đồ", "án", "tốt", "nghiệp", "đúng"]
    assert tokens[1].words == (1, 6)
    tokens, _ = normalize(lines, [body, header, Zone.REFERENCES])
    assert "algorithm" not in _texts(tokens)


def test_hyphen_at_the_end_of_the_document() -> None:
    assert _texts(normalize(_lines(["cuối", "trang-"]))[0]) == ["cuối", "trang"]


# ----------------------------------------------------------------------------- fixtures


def _truth(pdf: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    return data


def _truth_tokens(pdf: Path) -> Counter[str]:
    """Tokens of the drawn lines, through the same per-word rules (hyphen join aside)."""
    texts = (
        token_text(clean_word(w)) for line in _truth(pdf)["lines"] for w in line["text"].split()
    )
    return Counter(t for t in texts if t is not None)


def _check_traceable(result: ExtractionResult, tokens: Sequence[Token]) -> None:
    pages = {p.number: p for p in result.pages}
    for token in tokens:
        for index in token.words:
            word = result.words[index]
            page = pages[word.page]
            assert word.bbox.within(page.width, page.height), (token, word)


def _check_fixture_tokens(result: ExtractionResult, pdf: Path) -> list[Token]:
    tokens, stats = normalize(result.lines)
    _check_traceable(result, tokens)
    found, expected = Counter(_texts(tokens)), _truth_tokens(pdf)
    expected["rela"] -= 1  # "(rela-" / "tional" is one token in the extraction
    expected["tional"] -= 1
    expected["relational"] += 1
    assert sum((found & expected).values()) / expected.total() >= 0.99
    assert stats.hyphen_joins == 1
    joined = next(t for t in tokens if t.text == "relational")
    first, second = (result.words[i] for i in joined.words)
    assert second.bbox.top > first.bbox.bottom  # the two halves sit on consecutive lines
    texts = _texts(tokens)
    assert "hòa" in texts and "hoà" not in texts  # "hoà hợp" in the fixture, old tone placement
    assert texts.count("thủy") == 2 and "thuỷ" not in texts  # "Thuỷ lợi" and "Thủy văn"
    assert "file" in texts and "hướng" in texts  # ligature, NFD paragraph
    return tokens


@pytest.mark.parametrize("name", ["word_style", "latex_style"])
def test_fixture_tokens_trace_back_to_words(synthetic_pdfs: dict[str, Path], name: str) -> None:
    pdf = synthetic_pdfs[name]
    result = extract_checked(pdf, SETTINGS)
    _check_fixture_tokens(result, pdf)


@pytest.mark.docker
@pytest.mark.parametrize("name", ["word_style", "latex_style"])
def test_pdftotext_tokens_trace_back_to_words(synthetic_pdfs: dict[str, Path], name: str) -> None:
    pdf = synthetic_pdfs[name]
    pages = poppler.extract(pdf, SETTINGS)
    assert pages is not None
    report = QualityReport(len(pages), 0, 0)
    result = ExtractionResult(pages, report, Extractor.PDFTOTEXT)
    _check_fixture_tokens(result, pdf)
    assert normalize(result.lines)[1].ligatures == 1  # pdftotext keeps U+FB01


OI, CAP_OI = chr(0x01A3), chr(0x01A2)  # legacy-font look-alikes of ư / Ư (S21, findings)


def test_legacy_look_alikes_become_vietnamese_letters() -> None:
    assert token_text(clean_word("đ" + OI + "ợc")) == "được"
    assert token_text(clean_word(CAP_OI + "u tiên")) is not None
    assert clean_word(CAP_OI + "U") == "ƯU"
    # NFD tone mark after the look-alike: composed after the replacement.
    assert clean_word("tr" + OI + "\u0300" + "ng") == "trừng"


def test_gate_and_normalize_share_one_table() -> None:
    from plagcheck.engine.extract import quality

    for wrong, right in quality.LEGACY_CHARS.items():
        assert clean_word(wrong) == right
        assert quality.clean(wrong) == right
    assert quality.classify("đ" + OI + "ợc") is quality.TokenKind.VALID


ETH, CAP_ETH = chr(0x00F0), chr(0x00D0)  # look-alikes of đ / Đ (S21, char-scan)


def test_eth_becomes_d_with_stroke() -> None:
    from plagcheck.engine.extract import quality

    assert clean_word(CAP_ETH + "ại học") == "Đại học"
    assert clean_word(ETH + "ường") == "đường"
    assert quality.classify(ETH + "ường") is quality.TokenKind.VALID
