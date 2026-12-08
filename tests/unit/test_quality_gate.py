"""Quality gate of ARCHITECTURE.md §5.2 (engine/extract/quality.py): steps 2, 4 and 5."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from plagcheck.config import QualitySettings, Settings
from plagcheck.engine.extract import plumber, poppler
from plagcheck.engine.extract.quality import (
    TokenCounts,
    choose_extraction,
    extract_checked,
    judge,
    measure,
    needs_fallback,
    quality_warnings,
    scan_verdict,
)
from plagcheck.engine.models import (
    BBox,
    Branch,
    ErrorCode,
    Extractor,
    Line,
    Page,
    PlagcheckError,
    QualityReport,
    TextQuality,
    Word,
)
from tests.fixtures.make_pdfs import ENCRYPTED_USER_PASSWORD

SETTINGS = Settings(_env_file=None)
QUALITY = SETTINGS.quality
PLUMBER, PDFTOTEXT = Extractor.PDFPLUMBER, Extractor.PDFTOTEXT

VIETNAMESE = ["hệ", "thống", "quản", "lý", "thư", "viện", "cho", "trường"] * 50
ENGLISH = ["the", "system", "stores", "documents", "and", "fingerprints", "of", "a", "school"] * 60
GARBAGE = ["#$%&", "Wk3!", "q[pz", "zx&c", "lmn", "Wkh", "vbvwhp"] * 100
TCVN3 = ["qu\xb6n", "H\xb5", "N\xe9i", "th\xf8", "vi\xd6n"] * 100
LEGACY = TCVN3 + VIETNAMESE[:120]  # legacy-font body, a few lines in a Unicode font: branch vi


def judged(tokens: Sequence[str], extractor: Extractor = PLUMBER) -> TextQuality:
    return judge(TokenCounts.of(tokens), extractor, QUALITY)


def _shown(q: TextQuality) -> str:
    return f"UNREADABLE_TEXT ({q.failure})" if q.failure else "OK"


# ----------------------------------------------------------------------------- counts


def test_token_counts() -> None:
    counts = TokenCounts.of(["hệ", "thống", "the", "database", "thểnhầm", "2026", "ﬁle", "(cid:3)"])
    assert counts == TokenCounts(
        letter_tokens=6,
        valid=3,
        ascii_other=1,
        glued=1,
        accented=2,
        function_words=1,
        invalid_syllables=1,
    )  # "the" is a valid syllable and a function word; "ﬁle" (ligature) is invalid
    assert counts.denominator == 5
    assert counts + counts == TokenCounts(12, 6, 2, 2, 4, 2, 2)
    assert TokenCounts.of([]) == TokenCounts()


# ----------------------------------------------------------------------------- step 5


@pytest.mark.parametrize(
    ("tokens", "branch", "shown"),
    [
        (VIETNAMESE + ["database", "server"] * 100, "vi", "OK"),
        (VIETNAMESE + ["CSDL", "ASP.NET", "a[i]", "printf"] * 100, "vi", "OK"),  # code, acronyms
        (ENGLISH + VIETNAMESE[:40], "other", "OK"),
        (VIETNAMESE[:40] + GARBAGE, "other", "UNREADABLE_TEXT (not_vietnamese_or_english)"),
        (TCVN3 + VIETNAMESE[:120], "vi", "UNREADABLE_TEXT (low_syllable_ratio)"),  # 17% accented
        (TCVN3 + VIETNAMESE[:40], "other", "UNREADABLE_TEXT (not_vietnamese_or_english)"),
        (VIETNAMESE + ["thểnhầm"] * 10, "vi", "UNREADABLE_TEXT (glued_tokens)"),  # 2.4% glued
        (VIETNAMESE + ["thểnhầm"] * 8, "vi", "OK"),  # 1.96% glued
        (["(cid:12)"] * 100, "other", "UNREADABLE_TEXT (not_vietnamese_or_english)"),
        ([], "other", "UNREADABLE_TEXT (not_vietnamese_or_english)"),
    ],
)  # fmt: skip
def test_judge(tokens: list[str], branch: str, shown: str) -> None:
    result = judged(tokens)
    assert (result.branch.value, _shown(result)) == (branch, shown)
    assert result.passed is (result.failure is None)


def test_judge_keeps_code_heavy_vietnamese_text() -> None:
    """Half code tokens: retired rule 5.2(a) rejected it; P1 judges only the Vietnamese part."""
    result = judged(VIETNAMESE + ["a[i]", "x=y+1", "CSDL", "std::cout"] * 100)
    assert (result.passed, result.branch) == (True, Branch.VIETNAMESE)
    assert result.raw_valid == pytest.approx(400 / 700)  # "x=y+1" has a digit: not counted
    assert result.valid_share == pytest.approx(1.0)


def test_judge_rejects_unaccented_syllables_that_are_not_english() -> None:
    """Glyphs remapped to ASCII letters: many tokens are valid unaccented syllables by chance."""
    result = judged(["ca", "ba", "la", "ta", "mi", "ma", "Qz", "kx"] * 100)
    assert (result.branch, result.passed) == (Branch.OTHER, False)
    assert (result.denominator_share or 0.0) > QUALITY.min_syllable_denominator_ratio


def test_function_words_count_garbage_in_the_denominator() -> None:
    """English abstract + references around an ASCII-garbage body must not pass (Q1, point 4)."""
    english = ENGLISH[:90]  # 10 x "the system ... school": 40 function words (44%)
    garbage = ["xqzt", "Wkh", "vbvwhp", "q[pz", "lmn"] * 72  # 360 tokens: 80% of the document
    result = judged(english + garbage)
    assert result.branch is Branch.OTHER
    assert result.function_word_share == pytest.approx(40 / 450)
    assert result.failure == "not_vietnamese_or_english"
    assert judged(english).passed  # over ASCII-looking tokens only, it would have passed


def test_judge_survives_zero_thresholds() -> None:
    lax = QUALITY.model_copy(
        update={"min_accented_syllable_ratio": 0.0, "min_syllable_denominator_ratio": 0.0}
    )
    result = judge(TokenCounts.of(["database"] * 10), PLUMBER, lax)  # D = 0
    assert (result.branch, result.failure) == (Branch.VIETNAMESE, "low_syllable_ratio")


# ----------------------------------------------------------------------------- step 4


def test_needs_fallback() -> None:
    assert not needs_fallback(judged(VIETNAMESE), QUALITY)
    assert needs_fallback(judged(VIETNAMESE + ["database"] * 200), QUALITY)  # raw 67%
    assert needs_fallback(judged(VIETNAMESE + ["thểnhầm"] * 10), QUALITY)  # glued 2.4%
    assert needs_fallback(judged([]), QUALITY)


def test_choose_extraction_takes_the_only_extraction_that_passes() -> None:
    kept, other = choose_extraction(judged(TCVN3), judged(VIETNAMESE, PDFTOTEXT), QUALITY)
    assert (kept.extractor, other and other.extractor) == (PDFTOTEXT, PLUMBER)
    weak_but_ok = judged(VIETNAMESE + ["database"] * 200)  # raw 67%, passes
    poppler_fails = judged(TCVN3 + ["hệ"] * 10, PDFTOTEXT)
    assert choose_extraction(weak_but_ok, poppler_fails, QUALITY)[0].extractor is PLUMBER


@pytest.mark.parametrize(
    ("poppler_extra_valid", "extractor"),
    [(0, PLUMBER), (30, PLUMBER), (40, PDFTOTEXT)],  # +1.6 / +2.1 points
)
def test_choose_extraction_needs_a_clear_raw_gain_when_both_pass(
    poppler_extra_valid: int, extractor: Extractor
) -> None:
    first = judged(VIETNAMESE + ["database"] * 200)  # raw 400 / 600 = 66.7%
    second = judged(VIETNAMESE + ["hệ"] * poppler_extra_valid + ["database"] * 200, PDFTOTEXT)
    kept, other = choose_extraction(first, second, QUALITY)
    assert (kept.passed, kept.extractor) == (True, extractor)
    assert other is not None and other.extractor is not extractor


def test_choose_extraction_needs_a_clear_raw_gain_when_both_fail() -> None:
    first = judged(TCVN3 + VIETNAMESE[:40])
    second = judged(TCVN3 + VIETNAMESE[:40] + ["hệ"] * 5, PDFTOTEXT)
    assert choose_extraction(first, second, QUALITY)[0].extractor is PLUMBER
    second = judged(TCVN3 + VIETNAMESE[:40] + ["hệ"] * 100, PDFTOTEXT)
    assert choose_extraction(first, second, QUALITY)[0].extractor is PDFTOTEXT


def test_choose_extraction_without_pdftotext_keeps_pdfplumber() -> None:
    first = judged(TCVN3)
    assert choose_extraction(first, None, QUALITY) == (first, None)


# ----------------------------------------------------------------------------- step 2


@pytest.mark.parametrize(
    ("pages", "near_empty", "scan_like", "reason"),
    [
        (100, 40, 0, None),  # many figure or blank pages: still checked
        (100, 70, 30, None),  # exactly at both limits
        (100, 40, 31, "image_pages"),
        (100, 71, 0, "no_text_layer"),  # e.g. text drawn as vector paths
        (0, 0, 0, "no_text_layer"),
    ],
)
def test_scan_verdict(pages: int, near_empty: int, scan_like: int, reason: str | None) -> None:
    assert scan_verdict(pages, near_empty, scan_like, QUALITY) == reason


# ----------------------------------------------------------------------------- measure on pages


def _page(number: int, tokens: Sequence[str], *, image_coverage: float | None = 0.0) -> Page:
    words = [Word(t, number, BBox(10.0 * i, 100, 10.0 * i + 8, 112)) for i, t in enumerate(tokens)]
    lines = (Line(tuple(words)),) if words else ()
    chars = sum(len(t) for t in tokens)
    return Page(
        number=number,
        width=595,
        height=842,
        lines=lines,
        chars=chars,
        near_empty=chars < QUALITY.near_empty_page_chars,
        image_coverage=image_coverage,
    )


def test_measure_sums_pages_and_counts_low_valid_text_pages() -> None:
    pages = [
        _page(1, VIETNAMESE[:40]),
        _page(2, TCVN3[:40]),  # D > 0, valid / D = 0: counted
        _page(3, ["database", "server"] * 20),  # D = 0: not counted
        _page(4, ["qu\xb6n"]),  # near-empty: not counted
        _page(5, []),
    ]
    result = measure(pages, PLUMBER, QUALITY)
    assert result.letter_tokens == 40 + 40 + 40 + 1
    assert result.low_valid_pages == 1
    tokens = [w.text for p in pages for w in p.words]
    assert result == judge(TokenCounts.of(tokens), PLUMBER, QUALITY, low_valid_pages=1)


# ----------------------------------------------------------------------------- extract_checked


class FakeExtractors:
    """pdfplumber and pdftotext answering with pages built from token lists."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        plumber_pages: Sequence[Page],
        poppler_pages: Sequence[Page] | None = None,
    ) -> None:
        self.poppler_calls = 0
        self._poppler_pages = poppler_pages
        monkeypatch.setattr(plumber, "extract", lambda *_a, **_k: tuple(plumber_pages))
        monkeypatch.setattr(poppler, "extract", self._poppler)

    def _poppler(self, *_args: Any, **_kwargs: Any) -> tuple[Page, ...] | None:
        self.poppler_calls += 1
        return None if self._poppler_pages is None else tuple(self._poppler_pages)


def _doc(tokens: Sequence[str], pages: int = 4, **kw: Any) -> list[Page]:
    per_page = max(len(tokens) // pages, 1)
    return [_page(n + 1, tokens[n * per_page : (n + 1) * per_page], **kw) for n in range(pages)]


def test_gate_keeps_a_good_pdfplumber_extraction(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeExtractors(monkeypatch, _doc(VIETNAMESE))
    result = extract_checked(Path("x.pdf"), SETTINGS)
    assert result.extractor is PLUMBER and fake.poppler_calls == 0
    assert result.report.kept is not None and result.report.kept.branch is Branch.VIETNAMESE
    assert result.report.other is None
    assert (result.report.pages, result.pages_without_text) == (4, 0)
    assert len(result.words) == len(VIETNAMESE)
    assert not result.code_rule_disabled


def test_gate_switches_to_pdftotext_when_only_it_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeExtractors(monkeypatch, _doc(LEGACY), _doc(VIETNAMESE))
    result = extract_checked(Path("x.pdf"), SETTINGS)
    assert fake.poppler_calls == 1
    assert result.extractor is PDFTOTEXT and result.code_rule_disabled
    assert [w.text for w in result.words] == VIETNAMESE  # the pdftotext pages are kept
    other = result.report.other
    assert other is not None and (other.extractor, other.failure) == (PLUMBER, "low_syllable_ratio")


@pytest.mark.parametrize("poppler_pages", [None, _doc(TCVN3)])  # pdftotext failed / garbled too
def test_gate_rejects_unreadable_text_with_its_report(
    monkeypatch: pytest.MonkeyPatch, poppler_pages: list[Page] | None
) -> None:
    FakeExtractors(monkeypatch, _doc(LEGACY), poppler_pages)
    with pytest.raises(PlagcheckError) as caught:
        extract_checked(Path("x.pdf"), SETTINGS)
    error = caught.value
    assert (error.error_code, error.reason) == (ErrorCode.UNREADABLE_TEXT, "low_syllable_ratio")
    assert error.report is not None and error.report.kept is not None
    assert error.report.extractor is PLUMBER
    assert (error.report.other is None) is (poppler_pages is None)


@pytest.mark.parametrize(("coverage", "reason"), [(0.9, "image_pages"), (0.0, "no_text_layer")])
def test_gate_rejects_scans_before_reading_text(
    monkeypatch: pytest.MonkeyPatch, coverage: float, reason: str
) -> None:
    pages = [_page(1, VIETNAMESE[:40])] + [_page(n, [], image_coverage=coverage) for n in (2, 3, 4)]
    fake = FakeExtractors(monkeypatch, pages)
    with pytest.raises(PlagcheckError) as caught:
        extract_checked(Path("x.pdf"), SETTINGS)
    assert (caught.value.error_code, caught.value.reason) == (ErrorCode.SCANNED_PDF, reason)
    report = caught.value.report
    assert report is not None and (report.pages, report.pages_without_text) == (4, 3)
    assert report.scan_like_pages == (3 if coverage else 0)
    assert report.kept is None and fake.poppler_calls == 0


def test_gate_logs_numbers_but_no_text(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeExtractors(monkeypatch, _doc(LEGACY), _doc(VIETNAMESE))
    with capture_logs() as logs:
        extract_checked(Path("secret-name.pdf"), SETTINGS)
    (entry,) = [e for e in logs if e["event"] == "quality_gate"]
    assert entry["kept_extractor"] == "pdftotext" and entry["other_failure"] == "low_syllable_ratio"
    assert entry["kept_valid"] == 1.0 and entry["error_code"] is None
    assert entry["code_detection"] == "content"  # DECISIONS 2026-12-04 (M2 task 11)
    dumped = json.dumps(logs, ensure_ascii=False, default=str)
    assert not any(t in dumped for t in {*VIETNAMESE, *TCVN3, "secret-name"})


# ----------------------------------------------------------------------------- synthetic PDFs

# Fixtures whose pdfplumber extraction is good enough never call pdftotext (xpdf on the host).
_HOST_FIXTURES = [
    "word_style",
    "latex_style",
    "figure_heavy",
    "blank_40",
    "blank_pages",
    "scanned",
    "vector_text",
    "encrypted",
    "owner_password",
]


def _truth(pdf: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    return data


def _check_fixture(pdf: Path) -> None:
    """Verdict, reason and pages without text as the fixture's truth says."""
    expected = _truth(pdf)
    error: str | None = None
    reason: str | None = None
    report: QualityReport | None
    try:
        report = extract_checked(pdf, SETTINGS).report
    except PlagcheckError as exc:
        error, reason, report = exc.error_code.value, exc.reason, exc.report
    assert (error, reason) == (expected["expected_error"], expected["expected_reason"])
    if expected["pages_without_text"] is not None:
        assert report is not None and report.pages_without_text == expected["pages_without_text"]


@pytest.mark.parametrize("name", _HOST_FIXTURES)
def test_fixtures_without_fallback(synthetic_pdfs: dict[str, Path], name: str) -> None:
    _check_fixture(synthetic_pdfs[name])


def test_encrypted_fixture_passes_with_its_password(synthetic_pdfs: dict[str, Path]) -> None:
    result = extract_checked(synthetic_pdfs["encrypted"], SETTINGS, ENCRYPTED_USER_PASSWORD)
    assert result.extractor is PLUMBER


def test_too_large_before_any_measurement(synthetic_pdfs: dict[str, Path]) -> None:
    few_pages = Settings(_env_file=None, limits={"max_pages": 3})  # type: ignore[arg-type]
    with pytest.raises(PlagcheckError) as caught:
        extract_checked(synthetic_pdfs["word_style"], few_pages)
    assert (caught.value.error_code, caught.value.reason) == (ErrorCode.TOO_LARGE, "too_many_pages")
    assert caught.value.report is None


@pytest.mark.docker
def test_every_fixture_meets_its_truth(synthetic_pdfs: dict[str, Path]) -> None:
    for name, pdf in synthetic_pdfs.items():
        try:
            _check_fixture(pdf)
        except AssertionError as exc:
            raise AssertionError(name) from exc


@pytest.mark.docker
def test_q1_fixtures_take_the_expected_branch(synthetic_pdfs: dict[str, Path]) -> None:
    """Measured 2026-12-03 (findings 9.9); garbage_english has a thin margin, by design."""
    with pytest.raises(PlagcheckError) as caught:
        extract_checked(synthetic_pdfs["garbage_english"], SETTINGS)
    kept = caught.value.report.kept if caught.value.report else None
    assert kept is not None and kept.branch is Branch.OTHER
    assert (kept.function_word_share or 0.0) < QUALITY.min_function_word_ratio
    code = extract_checked(synthetic_pdfs["code_heavy"], SETTINGS).report.kept
    assert code is not None and code.branch is Branch.VIETNAMESE
    # ~13% Vietnamese summary: accented syllables reach 10% of L, so the vi branch judges it.
    english = extract_checked(synthetic_pdfs["english"], SETTINGS).report.kept
    assert english is not None and english.branch is Branch.VIETNAMESE


@pytest.mark.docker
def test_legacy_font_fixture_is_judged_on_both_extractions(
    synthetic_pdfs: dict[str, Path],
) -> None:
    with pytest.raises(PlagcheckError) as caught:
        extract_checked(synthetic_pdfs["legacy_tcvn3"], SETTINGS)
    report = caught.value.report
    assert report is not None and report.kept is not None and report.other is not None
    assert {report.kept.extractor, report.other.extractor} == {PLUMBER, PDFTOTEXT}
    assert not report.kept.passed and not report.other.passed


@pytest.mark.docker
def test_every_text_fixture_gets_its_verdict_from_either_extractor(
    synthetic_pdfs: dict[str, Path],
) -> None:
    """PLAN M1 criterion 2: step 5 gives the truth's verdict on pdfplumber and on pdftotext."""
    checked = []
    for name, pdf in synthetic_pdfs.items():
        truth = _truth(pdf)
        if truth["expected_error"] == ErrorCode.SCANNED_PDF.value:
            continue  # no text layer: decided at step 2, before any extractor is chosen
        password = truth.get("password")  # the encrypted fixture, opened with it, passes
        failure = truth["expected_reason"] if truth["expected_error"] == "UNREADABLE_TEXT" else None
        plumber_pages = plumber.extract(pdf, SETTINGS, password=password)
        poppler_pages = poppler.extract(pdf, SETTINGS, password=password)
        assert poppler_pages is not None, name
        for pages, extractor in ((plumber_pages, PLUMBER), (poppler_pages, PDFTOTEXT)):
            assert measure(pages, extractor, QUALITY).failure == failure, (name, extractor)
        checked.append(name)
    assert len(checked) == 12  # 15 fixtures minus 3 without a text layer


# ----------------------------------------------------------------------------- invalid syllables


def test_invalid_syllables_count_short_ascii_pieces_and_invalid_tokens() -> None:
    """Pieces of split syllables ("c", "ng") and broken tokens count; English words, code
    identifiers and valid syllables do not."""
    counts = TokenCounts.of(["c", "ần", "ng", "ười", "ﬁle", "database", "the", "hệ", "x"])
    assert counts.invalid_syllables == 4  # c, ng, ﬁle, x


@pytest.mark.parametrize(
    ("invalid", "branch", "warned"),
    [
        (3, Branch.VIETNAMESE, False),  # 3% <= 4%
        (5, Branch.VIETNAMESE, True),
        (50, Branch.OTHER, False),  # English text: the ratio means nothing there
    ],
)
def test_quality_warning_only_on_the_vietnamese_branch(
    invalid: int, branch: Branch, warned: bool
) -> None:
    kept = TextQuality(
        Extractor.PDFPLUMBER,
        letter_tokens=100,
        valid=90,
        ascii_other=5,
        glued=0,
        accented=60,
        function_words=1,
        low_valid_pages=0,
        branch=branch,
        failure=None,
        invalid_syllables=invalid,
    )
    got = quality_warnings(kept, QualitySettings())
    assert got == (("high_invalid_syllables",) if warned else ())
    assert kept.passed  # a warning never rejects
