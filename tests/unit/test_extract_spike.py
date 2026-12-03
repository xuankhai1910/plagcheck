"""Metric helpers of the extraction spike (eval/vn_syllable.py, eval/extract_spike.py)."""

from __future__ import annotations

import json
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from eval import extract_spike
from eval.extract_spike import (
    PLUMBER_VARIANTS,
    ExtractorResult,
    PopplerMissingError,
    TextStats,
    _repeated_lines,
    analyse,
    dice,
    fixture_runs,
    recall,
    render_tables,
    require_poppler,
    run_pdfplumber,
    run_poppler,
    sample_pdfs,
)
from eval.vn_syllable import TokenKind, classify, is_syllable, split_glued
from plagcheck.config import Settings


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
    stats = TextStats.of(["hệ", "thống", "database", "thểnhầm", "2026", "\ufb01le"])
    assert stats.tokens == 6
    assert stats.letter_tokens == 5
    assert stats.ratio(TokenKind.VALID) == pytest.approx(2 / 5)
    assert stats.ratio(TokenKind.VALID, exclude_ascii=True) == pytest.approx(2 / 4)
    assert stats.ratio(TokenKind.GLUED) == pytest.approx(1 / 5)
    assert stats.ligature_chars == 1
    assert stats.short_ratio == pytest.approx(1 / 5)  # "hệ"; "2026" is not a letter token


def test_text_stats_of_nothing() -> None:
    assert TextStats.of([]).ratio(TokenKind.VALID) is None
    assert TextStats.of([]).short_ratio is None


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

    tables = render_tables(docs, settings, "pdftotext version test")
    assert "| S01 | 9 |" in tables
    assert "Real samples with a text layer (1/1)" in tables
    assert "| encrypted+pw | OK | OK / OK |" in tables
