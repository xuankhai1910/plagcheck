"""Metric helpers and gate simulation of the extraction spike (eval/extract_spike.py)."""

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
    ascii_nonword_kind,
    assign_sample_ids,
    dice,
    fixture_runs,
    garbage_gates,
    gate,
    is_ascii_wordlike,
    load_sample_ids,
    readable,
    recall,
    render_tables,
    require_poppler,
    run_pdfplumber,
    run_poppler,
    sample_pdfs,
)
from plagcheck.config import Settings
from plagcheck.engine.extract.quality import TokenCounts, TokenKind, judge
from plagcheck.engine.models import Extractor

SETTINGS = Settings(_env_file=None)
QUALITY = SETTINGS.quality
MAX_LEN = ASCII_WORD_MAX_LEN


def stats_of(tokens: list[str]) -> TextStats:
    return TextStats.of(tokens)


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


def test_spike_gates_are_the_engine_gates() -> None:
    """The spike only formats the engine's step 4-5 outcome (cases: test_quality_gate.py)."""
    mixed = TCVN3 + VIETNAMESE[:120]
    shown = readable(stats_of(mixed), QUALITY, "pdfplumber")
    engine = judge(TokenCounts.of(mixed), Extractor.PDFPLUMBER, QUALITY)
    assert (shown.verdict, shown.reason, shown.branch) == ("UNREADABLE_TEXT", engine.failure, "vi")
    assert (shown.raw_valid, shown.valid_share) == (engine.raw_valid, engine.valid_share)
    assert readable(stats_of(ENGLISH), QUALITY, "pdftotext").extractor == "pdftotext"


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


def test_spike_gate_never_switches_to_pdftotext() -> None:
    """DECISIONS 2026-12-04: no pdftotext in the spike's gate; ``make gate-check`` is canonical."""
    doc = _doc(10, 0, 0, TCVN3 + VIETNAMESE[:120])
    doc.poppler.stats = stats_of(VIETNAMESE)  # pdftotext would pass: the spike does not look
    result = gate(doc, SETTINGS)
    assert (result.verdict, result.extractor, result.other_raw_valid) == (
        "UNREADABLE_TEXT",
        "pdfplumber",
        None,
    )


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


def test_page_gate_margin_on_simulated_garbage() -> None:
    """Task 12: chapter text through every broken-font transform of 20 seeds. Whole: never
    readable. Pages of 60 tokens: at most 1% read as readable (findings: the English function
    words of a repeated short garbage token are the weak signal)."""
    from plagcheck.engine.extract.quality import TokenCounts, page_readable
    from tests.fixtures.make_pdfs import _chapter_texts

    words = " ".join(_chapter_texts()).split()
    pages = passed = 0
    for seed in range(1, 21):
        for name, transform in garbage_transforms(words, seed).items():
            garbled = [transform(w) for w in words]
            assert not page_readable(TokenCounts.of(garbled), SETTINGS.quality), (seed, name)
            for i in range(0, len(garbled) - 59, 60):
                pages += 1
                passed += page_readable(TokenCounts.of(garbled[i : i + 60]), SETTINGS.quality)
    assert passed / pages <= 0.01, (passed, pages)
