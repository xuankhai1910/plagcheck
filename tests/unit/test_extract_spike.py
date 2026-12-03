"""Metric helpers of the extraction spike (eval/vn_syllable.py, eval/extract_spike.py)."""

from __future__ import annotations

import json
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from eval import extract_spike
from eval.ascii_garbage import garbage_transforms, strip_marks
from eval.extract_spike import (
    ASCII_WORD_MAX_LEN,
    PLUMBER_VARIANTS,
    DocResult,
    ExtractorResult,
    GateResult,
    PopplerMissingError,
    TextStats,
    VariantResult,
    _repeated_lines,
    analyse,
    assign_sample_ids,
    choose_extraction,
    dice,
    fixture_runs,
    garbage_gates,
    gate,
    load_sample_ids,
    readable,
    recall,
    render_tables,
    require_poppler,
    run_pdfplumber,
    run_poppler,
    sample_pdfs,
)
from eval.vn_syllable import (
    ENGLISH_FUNCTION_WORDS,
    TokenKind,
    ascii_nonword_kind,
    classify,
    is_accented_syllable,
    is_ascii_wordlike,
    is_function_word,
    is_syllable,
    split_glued,
)
from plagcheck.config import Settings

SETTINGS = Settings(_env_file=None)
QUALITY = SETTINGS.quality
MAX_LEN = ASCII_WORD_MAX_LEN


def stats_of(tokens: list[str]) -> TextStats:
    return TextStats.of(tokens)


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


def test_text_stats_ratios() -> None:
    stats = stats_of(["hệ", "thống", "database", "thểnhầm", "2026", "\ufb01le", "(cid:12)"])
    assert stats.tokens == 7
    assert stats.letter_tokens == 5
    assert stats.ratio(TokenKind.VALID) == pytest.approx(2 / 5)
    assert stats.ratio(TokenKind.VALID, exclude_ascii=True) == pytest.approx(2 / 4)
    assert stats.ratio(TokenKind.GLUED) == pytest.approx(1 / 5)
    assert stats.ligature_chars == 1
    assert stats.short_ratio == pytest.approx(1 / 5)  # "hệ"; "2026" is not a letter token
    assert stats.ascii_wordlike == 1  # "database"
    assert stats.cid_tokens == 1
    assert stats.accented_valid == 2  # "hệ", "thống"
    assert stats.share(stats.accented_valid) == pytest.approx(2 / 5)


def test_function_words_are_counted_over_every_letter_token() -> None:
    stats = stats_of(["The", "system", "of,", "and", "xqzt", "Wk3!", "2026", "Hµ"])
    assert stats.letter_tokens == 6  # "Wk3!" has a digit, "2026" no letter: not counted
    assert stats.function_words == 3
    assert stats.share(stats.function_words) == pytest.approx(3 / 6)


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


def test_text_stats_of_nothing() -> None:
    assert stats_of([]).ratio(TokenKind.VALID) is None
    assert stats_of([]).short_ratio is None


@pytest.mark.parametrize(
    ("token", "wordlike"),
    [
        ("database", True),
        ("Hello,", True),  # edge punctuation is stripped
        ("(printf)", True),
        ("rhythm", True),  # "y" counts as a vowel
        ("bcd", False),  # no vowel
        ("a[i", False),  # inner punctuation
        ("x2", False),  # digit
        ("std::cout", False),
        ("a" * 20, True),
        ("a" * 21, False),  # longer than ascii_word_max_len
        ("thống", False),  # not ASCII
    ],
)
def test_is_ascii_wordlike(token: str, wordlike: bool) -> None:
    assert is_ascii_wordlike(token, MAX_LEN) is wordlike


@pytest.mark.parametrize(
    ("token", "kind"),
    [
        ("CSDL", "no_vowel"),  # Vietnamese acronyms have no vowel
        ("b)", "no_vowel"),  # list marker after edge stripping
        ("a" * 21, "too_long"),
        ("ASP.NET", "inner_punct"),
        ("user_id", "inner_punct"),
        ("a[i]", "symbol"),
        ("x=y+1", "symbol"),
    ],
)
def test_ascii_nonword_kind(token: str, kind: str) -> None:
    assert not is_ascii_wordlike(token, MAX_LEN)
    assert ascii_nonword_kind(token, MAX_LEN) == kind


def test_dice_and_recall_ignore_case_and_normalisation() -> None:
    nfd = unicodedata.normalize("NFD", "Hòa")
    assert dice(["hòa", "a"], [nfd, "a"]) == 1.0
    assert recall(["hòa"], ["hòa", "b"]) == 0.5
    assert dice([], []) is None


def test_repeated_lines_detects_running_footer() -> None:
    bodies = ["một hai ba", "bốn năm sáu", "bảy tám chín", "mười một", "mười hai", "mười ba"]
    pages = [f"{b}\nDownloaded by someone (x@y.com) page {i}" for i, b in enumerate(bodies, 1)]
    count, share, url = _repeated_lines(pages)
    assert count == 1  # the footer; page numbers are masked, body lines all differ
    assert share == 1.0
    assert url is True


def test_require_poppler_refuses_other_binaries() -> None:
    with pytest.raises((PopplerMissingError, FileNotFoundError)):
        require_poppler("definitely-not-a-pdftotext-binary")


def test_pdfplumber_on_synthetic_latex_has_no_glued_words(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["latex_style"]
    result, tokens = run_pdfplumber(pdf, Settings(_env_file=None))
    assert result.error is None
    assert result.near_empty_pages == 0
    assert result.stats.ratio(TokenKind.GLUED) == 0.0
    assert (result.stats.ratio(TokenKind.VALID) or 0) > 0.8
    truth = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    expected = [t for line in truth["lines"] for t in line["text"].split()]
    assert (recall(tokens, expected) or 0) >= 0.98


def test_pdfplumber_reports_encrypted(synthetic_pdfs: dict[str, Path]) -> None:
    result, _ = run_pdfplumber(synthetic_pdfs["encrypted"], Settings(_env_file=None))
    assert result.error is not None and "Password" in result.error


def test_pdfplumber_counts_image_only_pages(synthetic_pdfs: dict[str, Path]) -> None:
    result, _ = run_pdfplumber(synthetic_pdfs["scanned"], Settings(_env_file=None))
    assert (result.pages, result.near_empty_pages, result.image_only_pages) == (3, 3, 3)
    assert result.scan_like_pages == 3  # the fixture image covers ~84% of each page


def test_blank_pages_are_not_scan_like(synthetic_pdfs: dict[str, Path]) -> None:
    result, _ = run_pdfplumber(synthetic_pdfs["blank_pages"], Settings(_env_file=None))
    assert (result.near_empty_pages, result.image_only_pages, result.scan_like_pages) == (8, 0, 0)


@pytest.mark.docker
def test_poppler_available_in_image() -> None:
    assert "pdftotext" in require_poppler(Settings(_env_file=None).extraction.pdftotext_bin)


def test_sample_pdfs_ignores_extension_case_and_other_files(tmp_path: Path) -> None:
    for name in ["b.PDF", "a.pdf", "c.txt"]:
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "d.pdf").mkdir()
    assert [p.name for p in sample_pdfs(tmp_path)] == ["a.pdf", "b.PDF"]


def test_fixture_runs_open_protected_fixture_twice() -> None:
    plain = {"expected_error": None, "password": None}
    assert fixture_runs(Path("x/word_style.pdf"), plain) == [("word_style", "", plain)]
    protected = {"expected_error": "ENCRYPTED_PDF", "password": "pw"}
    runs = fixture_runs(Path("x/encrypted.pdf"), protected)
    assert [(doc_id, pw) for doc_id, pw, _ in runs] == [("encrypted", ""), ("encrypted+pw", "pw")]
    assert runs[0][2]["expected_error"] == "ENCRYPTED_PDF"
    assert runs[1][2]["expected_error"] is None  # opened with the password it must pass
    assert protected["expected_error"] == "ENCRYPTED_PDF"  # input left untouched


def _fake_pdftotext(monkeypatch: pytest.MonkeyPatch, **result: Any) -> None:
    def fake_run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        if "raise" in result:
            raise result["raise"]
        return subprocess.CompletedProcess(
            cmd, result.get("rc", 0), result.get("out", b""), result.get("err", b"")
        )

    monkeypatch.setattr(subprocess, "run", fake_run)  # the spike calls subprocess.run


def test_run_poppler_splits_pages(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    body = " ".join(["hệ thống quản lý thư viện"] * 12)
    _fake_pdftotext(monkeypatch, out=f"{body}\f\f{body}\f".encode())
    result, tokens = run_poppler(tmp_path / "x.pdf", Settings(_env_file=None))
    assert (result.pages, result.near_empty_pages, result.error) == (3, 1, None)
    assert len(tokens) == 2 * 12 * 6


def test_run_poppler_reports_timeout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _fake_pdftotext(monkeypatch, **{"raise": subprocess.TimeoutExpired("pdftotext", 1)})
    result, tokens = run_poppler(tmp_path / "x.pdf", Settings(_env_file=None))
    assert (result.error, tokens) == ("TIMEOUT", [])


def test_run_poppler_reports_wrong_password(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _fake_pdftotext(monkeypatch, rc=1, err=b"Command Line Error: Incorrect password\n")
    result, _ = run_poppler(tmp_path / "x.pdf", Settings(_env_file=None))
    assert result.error == "PasswordError"


def test_analyse_and_render_without_poppler(
    monkeypatch: pytest.MonkeyPatch, synthetic_pdfs: dict[str, Path]
) -> None:
    """End-to-end over the report code, with pdftotext replaced by pdfplumber itself."""

    def fake_poppler(
        pdf: Path, settings: Settings, password: str = ""
    ) -> tuple[ExtractorResult, list[str]]:
        result, tokens = run_pdfplumber(pdf, settings, password)
        result.extractor = "pdftotext"
        return result, tokens

    monkeypatch.setattr(extract_spike, "run_poppler", fake_poppler)
    settings = Settings(_env_file=None)
    docs = [analyse(synthetic_pdfs["word_style"], "S01", "sample", settings)]
    for doc_id, password, truth in fixture_runs(
        synthetic_pdfs["encrypted"],
        json.loads(synthetic_pdfs["encrypted"].with_suffix(".truth.json").read_text("utf-8")),
    ):
        docs.append(
            analyse(
                synthetic_pdfs["encrypted"],
                doc_id,
                "synthetic",
                settings,
                password=password,
                truth=truth,
            )
        )

    sample, locked, unlocked = docs
    assert sample.agreement == 1.0
    assert set(sample.variants) == set(PLUMBER_VARIANTS)
    assert (sample.verdict_strict, sample.verdict_poppler) == ("OK", "OK")
    assert (locked.expected_error, locked.verdict_strict) == ("ENCRYPTED_PDF", "ENCRYPTED_PDF")
    assert (unlocked.expected_error, unlocked.verdict_strict) == (None, "OK")
    assert not locked.variants  # no text layer to compare
    assert sample.gates is not None and locked.gates is not None
    assert (sample.gates.verdict, sample.gates.extractor) == ("OK", "pdfplumber")
    assert locked.gates.verdict == "ENCRYPTED_PDF"

    tables = render_tables(docs, settings, "pdftotext version test")
    assert "| S01 | 9 |" in tables
    assert "Real samples with a text layer (1/1)" in tables
    assert "| encrypted+pw | OK | OK / OK |" in tables
    assert "### Quality gates of ARCHITECTURE 5.2" in tables


# ----------------------------------------------------------------- stable sample ids


def test_sample_ids_are_stable_and_new_files_get_next_numbers(tmp_path: Path) -> None:
    id_file = tmp_path / "ids.tsv"
    id_file.write_text("S01\tb.pdf\nS02\ta.pdf\n", encoding="utf-8")
    known = load_sample_ids(id_file)
    files = [tmp_path / n for n in ["c.pdf", "a.pdf", "0.pdf", "b.pdf"]]
    assert assign_sample_ids(files, known) == {
        "b.pdf": "S01",
        "a.pdf": "S02",
        "0.pdf": "S03",
        "c.pdf": "S04",
    }
    assert load_sample_ids(tmp_path / "missing.tsv") == {}


# ----------------------------------------------------------------- ARCHITECTURE 5.2 gates (Q1/Q6)

VIETNAMESE = ["hệ", "thống", "quản", "lý", "thư", "viện", "cho", "trường"] * 50
ENGLISH = ["the", "system", "stores", "documents", "and", "fingerprints", "of", "a", "school"] * 60
GARBAGE = ["#$%&", "Wk3!", "q[pz", "zx&c", "lmn", "Wkh", "vbvwhp"] * 100
TCVN3 = ["qu\xb6n", "H\xb5", "N\xe9i", "th\xf8", "vi\xd6n"] * 100


def _shown(result: GateResult) -> str:
    return f"{result.verdict} ({result.reason})" if result.reason else result.verdict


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
    ],
)  # fmt: skip
def test_readable(tokens: list[str], branch: str, shown: str) -> None:
    result = readable(stats_of(tokens), QUALITY, "pdfplumber")
    assert (result.branch, _shown(result)) == (branch, shown)


def test_readable_keeps_code_heavy_vietnamese_text() -> None:
    """Half code tokens: retired rule 5.2(a) rejected it; P1 judges only the Vietnamese part."""
    result = readable(stats_of(VIETNAMESE + ["a[i]", "x=y+1", "CSDL", "std::cout"] * 100), QUALITY,
                      "pdfplumber")  # fmt: skip
    assert (result.verdict, result.branch) == ("OK", "vi")
    assert result.raw_valid == pytest.approx(400 / 700)  # "x=y+1" has a digit: not counted
    assert result.valid_share == pytest.approx(1.0)


def test_readable_rejects_unaccented_syllables_that_are_not_english() -> None:
    """Glyphs remapped to ASCII letters: many tokens are valid unaccented syllables by chance."""
    result = readable(stats_of(["ca", "ba", "la", "ta", "mi", "ma", "Qz", "kx"] * 100), QUALITY,
                      "pdfplumber")  # fmt: skip
    assert (result.branch, result.verdict) == ("other", "UNREADABLE_TEXT")
    assert (result.denominator_share or 0.0) > QUALITY.min_syllable_denominator_ratio


def test_function_words_count_garbage_in_the_denominator() -> None:
    """English abstract + references around an ASCII-garbage body must not pass (Q1, point 4)."""
    english = ENGLISH[:90]  # 10 x "the system ... school": 40 function words (44%)
    garbage = ["xqzt", "Wkh", "vbvwhp", "q[pz", "lmn"] * 72  # 360 tokens: 80% of the document
    result = readable(stats_of(english + garbage), QUALITY, "pdfplumber")
    assert result.branch == "other"
    assert result.function_word_share == pytest.approx(40 / 450)
    assert result.verdict == "UNREADABLE_TEXT"
    # Over ASCII-looking tokens only the English part would have passed:
    assert readable(stats_of(english), QUALITY, "pdfplumber").verdict == "OK"


def test_choose_extraction_keeps_pdfplumber_when_it_is_not_weak() -> None:
    fragmented = stats_of(["hệ", "th", "ống", "qu", "ản"] * 80)
    result = choose_extraction(stats_of(VIETNAMESE), fragmented, QUALITY)
    assert (result.extractor, result.other_raw_valid) == ("pdfplumber", None)


def test_choose_extraction_takes_the_only_extraction_that_passes() -> None:
    garbled = stats_of(TCVN3)  # weak, fails step 5
    assert choose_extraction(garbled, stats_of(VIETNAMESE), QUALITY).extractor == "pdftotext"
    weak_but_ok = stats_of(VIETNAMESE + ["database"] * 200)  # raw 67%, passes
    poppler_fails = stats_of(TCVN3 + ["hệ"] * 10)
    assert choose_extraction(weak_but_ok, poppler_fails, QUALITY).extractor == "pdfplumber"


@pytest.mark.parametrize(
    ("poppler_extra_valid", "extractor"),
    [(0, "pdfplumber"), (30, "pdfplumber"), (40, "pdftotext")],  # +1.6 / +2.1 points
)
def test_choose_extraction_needs_a_clear_raw_gain_when_both_pass(
    poppler_extra_valid: int, extractor: str
) -> None:
    plumber = stats_of(VIETNAMESE + ["database"] * 200)  # raw 400 / 600 = 66.7%
    poppler = stats_of(VIETNAMESE + ["hệ"] * poppler_extra_valid + ["database"] * 200)
    result = choose_extraction(plumber, poppler, QUALITY)
    assert (result.passed, result.extractor) == (True, extractor)
    assert result.other_raw_valid is not None  # pdftotext ran


def test_choose_extraction_needs_a_clear_raw_gain_when_both_fail() -> None:
    plumber = stats_of(TCVN3 + VIETNAMESE[:40])
    poppler = stats_of(TCVN3 + VIETNAMESE[:40] + ["hệ"] * 5)
    assert choose_extraction(plumber, poppler, QUALITY).extractor == "pdfplumber"
    poppler = stats_of(TCVN3 + VIETNAMESE[:40] + ["hệ"] * 100)
    assert choose_extraction(plumber, poppler, QUALITY).extractor == "pdftotext"


def test_choose_extraction_without_pdftotext_keeps_pdfplumber() -> None:
    assert choose_extraction(stats_of(TCVN3), None, QUALITY).extractor == "pdfplumber"


def _doc(pages: int, near_empty: int, scan_like: int, tokens: list[str]) -> DocResult:
    stats = stats_of(tokens)
    plumber = ExtractorResult(
        "pdfplumber", pages=pages, near_empty_pages=near_empty, scan_like_pages=scan_like,
        stats=stats,
    )  # fmt: skip
    poppler = ExtractorResult("pdftotext", pages=pages, stats=stats)
    doc = DocResult("S99", "sample", 1000, "test", None, plumber, poppler)
    doc.variants["text_flow"] = VariantResult(stats.tokens, None, None, None, stats)
    return doc


@pytest.mark.parametrize(
    ("pages", "near_empty", "scan_like", "verdict"),
    [
        (100, 40, 0, "OK"),  # many figure or blank pages: still checked
        (100, 69, 30, "OK"),  # exactly at both limits
        (100, 40, 31, "SCANNED_PDF (image_pages)"),
        (100, 71, 0, "SCANNED_PDF (no_text_layer)"),  # e.g. text drawn as vector paths
    ],
)
def test_scanned_rule(pages: int, near_empty: int, scan_like: int, verdict: str) -> None:
    assert _shown(gate(_doc(pages, near_empty, scan_like, VIETNAMESE), SETTINGS)) == verdict


# ----------------------------------------------------------------- broken-font garbage


def test_garbage_transforms_give_ascii_and_are_seeded() -> None:
    words = ["Việt", "đường", "hoà", "thuỷ", "Hệ", "thống."]
    assert strip_marks("đường") == "duong"
    first, again = garbage_transforms(words), garbage_transforms(words)
    assert len(first) == 4
    for name, transform in first.items():
        assert all(transform(w).isascii() for w in words), name
        assert [transform(w) for w in words] == [again[name](w) for w in words]


def test_garbage_gates_reject_every_fully_garbled_transform() -> None:
    results = garbage_gates(VIETNAMESE, SETTINGS)
    assert len(results) == 4 * 4  # every transform, fully garbled and with some intact text
    full = [r for r in results if r.intact_share == 0.0]
    assert [r.gates.verdict for r in full] == ["UNREADABLE_TEXT"] * 4
    assert "### Broken-font ASCII garbage" in render_tables([], SETTINGS, "pdftotext 0", results)
