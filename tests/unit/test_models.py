"""Engine data model: immutability, geometry invariants, derived ratios."""

from __future__ import annotations

import dataclasses

import pytest

from plagcheck.engine.models import (
    BBox,
    Branch,
    CodeDetection,
    ErrorCode,
    ExtractionResult,
    Extractor,
    Line,
    Page,
    PlagcheckError,
    QualityReport,
    Sentence,
    TextQuality,
    Token,
    Word,
    Zone,
)


def _word(text: str, page: int = 1, x0: float = 10.0) -> Word:
    return Word(text, page, BBox(x0, 20.0, x0 + 30.0, 32.0), "NotoSerif", 12.0)


def _quality(**counts: int) -> TextQuality:
    base = {
        "letter_tokens": 100,
        "valid": 80,
        "ascii_other": 20,
        "glued": 1,
        "accented": 60,
        "function_words": 2,
        "low_valid_pages": 0,
    }
    base.update(counts)
    return TextQuality(Extractor.PDFPLUMBER, branch=Branch.VIETNAMESE, failure=None, **base)


def test_models_are_frozen() -> None:
    word = _word("hệ")
    with pytest.raises(dataclasses.FrozenInstanceError):
        word.text = "x"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        Token("hệ", (0,)).text = "x"  # type: ignore[misc]


def test_models_use_slots() -> None:
    for cls in (BBox, Word, Line, Page, Token, Sentence, TextQuality, QualityReport):
        assert "__slots__" in vars(cls), cls.__name__


def test_bbox_rejects_inverted_boxes() -> None:
    with pytest.raises(ValueError, match="inverted"):
        BBox(10, 0, 5, 10)
    with pytest.raises(ValueError, match="inverted"):
        BBox(0, 10, 5, 0)


def test_bbox_within_page_and_union() -> None:
    box = BBox(10, 20, 40, 32)
    assert box.within(595, 842)
    assert BBox(-0.5, 0, 595.5, 842).within(595, 842)  # rounding noise is tolerated
    assert not BBox(0, 0, 600, 10).within(595, 842)
    assert box.union(BBox(5, 25, 20, 50)) == BBox(5, 20, 40, 50)
    assert box.height == 12


def test_line_text_bbox_and_page() -> None:
    line = Line((_word("hệ"), _word("thống", x0=45)))
    assert (line.text, line.page) == ("hệ thống", 1)
    assert line.bbox == BBox(10, 20, 75, 32)
    with pytest.raises(ValueError, match="at least one word"):
        Line(())
    with pytest.raises(ValueError, match="one page"):
        Line((_word("a", page=1), _word("b", page=2)))


def test_page_checks_geometry_and_page_numbers() -> None:
    line = Line((_word("hệ"),))
    page = Page(1, 595, 842, (line,), chars=2, near_empty=True, image_coverage=0.0)
    assert list(page.words) == list(line.words)
    with pytest.raises(ValueError, match="page number"):
        Page(2, 595, 842, (line,), chars=2, near_empty=True)
    with pytest.raises(ValueError, match="geometry"):
        Page(0, 595, 842, (), chars=0, near_empty=True)


def test_extraction_result_flattens_in_reading_order() -> None:
    p1 = Page(1, 595, 842, (Line((_word("a"), _word("b", x0=50))),), 2, True)
    p2 = Page(2, 595, 842, (Line((_word("c", page=2),)), Line((_word("d", page=2),))), 2, True)
    report = QualityReport(pages=2, pages_without_text=2, scan_like_pages=0)
    result = ExtractionResult((p1, p2), report, Extractor.PDFTOTEXT)
    assert [w.text for w in result.words] == ["a", "b", "c", "d"]
    assert len(result.lines) == 3
    assert result.pages_without_text == 2
    assert result.code_rule_disabled  # pdftotext has no font names: the font rule is off
    assert CodeDetection.of(Extractor.PDFTOTEXT) is CodeDetection.CONTENT
    assert CodeDetection.of(Extractor.PDFTOTEXT, content_rule=False) is CodeDetection.OFF
    assert CodeDetection.of(Extractor.PDFPLUMBER, content_rule=False) is CodeDetection.FONT


def test_text_quality_ratios_use_the_documented_denominators() -> None:
    q = _quality()
    assert q.denominator == 80  # L - ASCII non-syllables
    assert q.raw_valid == pytest.approx(0.80)
    assert q.valid_share == pytest.approx(1.0)
    assert q.denominator_share == pytest.approx(0.80)
    assert q.accented_share == pytest.approx(0.60)
    assert q.glued_share == pytest.approx(0.01)
    assert q.function_word_share == pytest.approx(0.02)
    assert q.passed
    assert set(q.ratios()) == {
        "raw_valid",
        "glued",
        "denominator",
        "accented",
        "valid",
        "function_words",
        "invalid_syllables",
    }


def test_text_quality_without_letters_has_no_ratios() -> None:
    q = _quality(letter_tokens=0, valid=0, ascii_other=0, glued=0, accented=0, function_words=0)
    assert all(v is None for v in q.ratios().values())


def test_quality_report_extractor_follows_the_kept_extraction() -> None:
    assert QualityReport(3, 0, 0).extractor is None
    assert QualityReport(3, 0, 0, kept=_quality()).extractor is Extractor.PDFPLUMBER


def test_plagcheck_error_carries_code_reason_and_report() -> None:
    report = QualityReport(10, 9, 0)
    error = PlagcheckError(ErrorCode.SCANNED_PDF, "no_text_layer", report)
    assert (error.error_code, error.reason, error.report) == (
        ErrorCode.SCANNED_PDF,
        "no_text_layer",
        report,
    )
    assert str(error) == "SCANNED_PDF: no_text_layer"


def test_token_and_sentence_need_content() -> None:
    joined = Token("relational", (4, 5))  # hyphenated across two lines: two source words
    assert joined.words == (4, 5)
    with pytest.raises(ValueError, match="source word"):
        Token("x", ())
    with pytest.raises(ValueError, match="at least one token"):
        Sentence(0, (), Zone.BODY)
    assert Sentence(3, (joined,), Zone.BODY).start == 3


def test_enums_match_the_api_contract() -> None:
    assert {c.value for c in ErrorCode} == {
        "SCANNED_PDF",
        "UNREADABLE_TEXT",
        "ENCRYPTED_PDF",
        "TOO_LARGE",
        "INTERNAL",
    }
    assert {e.value for e in Extractor} == {"pdfplumber", "pdftotext"}
    assert {z.value for z in Zone} == {
        "cover",
        "toc",
        "list_of_figures",
        "header_footer",
        "caption",
        "body",
        "references",
        "appendix",
        "code",
        "unreadable",  # M2 task 12, additive; the contract is settled at M4 (M2-Q3)
    }
