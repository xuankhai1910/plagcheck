"""``make check FILE=`` (eval/check_live.py): demo-corpus check of one PDF, plain errors."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from eval.check_live import EXIT_INTERNAL, MESSAGES, main, run_check
from plagcheck import cli
from plagcheck.cli import EXIT_BAD_INPUT, EXIT_REJECTED


@pytest.fixture
def workspace(synthetic_pdfs: dict[str, Path], tmp_path: Path) -> Path:
    """A corpus of two synthetic samples, one of them held out by id (S25), and a checked file."""
    samples = tmp_path / "samples"
    samples.mkdir()
    shutil.copy(synthetic_pdfs["word_style"], samples / "Nguyen Van A.pdf")
    shutil.copy(synthetic_pdfs["blank_40"], samples / "held.pdf")
    (tmp_path / "ids.tsv").write_text("S05\tNguyen Van A.pdf\nS25\theld.pdf\n", encoding="utf-8")
    (tmp_path / "check").mkdir()
    shutil.copy(synthetic_pdfs["latex_style"], tmp_path / "check" / "bai.pdf")
    return tmp_path


def _run(ws: Path, file: Path | str) -> tuple[int, str]:
    return run_check(
        str(file),
        samples=ws / "samples",
        out_base=ws / "live",
        ids=ws / "ids.tsv",
        new_ids=ws / "new_ids.tsv",
        cache=ws / "cache",
    )


@pytest.mark.docker  # report.pdf needs WeasyPrint
def test_a_valid_pdf_gives_three_files_and_a_summary(workspace: Path) -> None:
    out = workspace / "live" / "bai"
    out.mkdir(parents=True)
    (out / "result.json").write_text("{}", encoding="utf-8")  # a previous run: replaced
    code, text = _run(workspace, workspace / "check" / "bai.pdf")
    assert code == 0, text
    for name in ("result.json", "report.pdf", "highlight.pdf"):
        assert (out / name).stat().st_size > 0
    data = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert data["corpus"]["documents_compared"] == 1  # S25 is held out, like in make demo
    assert data["report_passages"] > 0 and data["summary"]["word_coverage"] > 0
    assert text.startswith("bai: ") and "% trùng · mức " in text and " đoạn" in text
    assert str(out / "report.pdf") in text
    # only the corpus file is cached: the checked file is never indexed into the corpus
    assert len(list((workspace / "cache").glob("*.json"))) == 1


def test_broken_files_give_a_vietnamese_error_and_a_nonzero_code(
    workspace: Path, synthetic_pdfs: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    fake = workspace / "check" / "fake.pdf"
    fake.write_bytes(b"<html>not a pdf</html>")
    stale = workspace / "live" / "fake" / "result.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")
    code, text = _run(workspace, fake)
    assert code == EXIT_BAD_INPUT and text.startswith("LỖI NOT_PDF: ")
    assert not stale.exists()  # a failed run leaves no stale result

    code, text = _run(workspace, workspace / "check" / "missing.pdf")
    assert code == EXIT_BAD_INPUT and text.startswith("LỖI FILE_NOT_FOUND: ")

    shutil.copy(synthetic_pdfs["scanned"], workspace / "check" / "scan.pdf")
    code, text = _run(workspace, workspace / "check" / "scan.pdf")
    assert code == EXIT_REJECTED
    assert text == f"LỖI SCANNED_PDF: {MESSAGES['SCANNED_PDF']} (image_pages)"

    # through main: the error goes to stderr, nothing on stdout, no traceback
    code = main(
        [str(fake), "--samples", str(workspace / "samples"), "--out", str(workspace / "live")]
    )
    captured = capsys.readouterr()
    assert code == EXIT_BAD_INPUT
    assert captured.out == "" and captured.err.startswith("LỖI NOT_PDF: ")
    assert "Traceback" not in captured.err


def test_a_run_that_fails_while_writing_leaves_no_result(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def half_written(out: Path, *args: object, **kwargs: object) -> None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "result.json").write_text("{}", encoding="utf-8")
        raise RuntimeError("report failed")

    monkeypatch.setattr(cli, "write_outputs", half_written)
    code, text = _run(workspace, workspace / "check" / "bai.pdf")
    assert code == EXIT_INTERNAL and text == f"LỖI INTERNAL: {MESSAGES['INTERNAL']} (RuntimeError)"
    assert not list((workspace / "live" / "bai").iterdir())


def test_no_corpus_also_clears_the_previous_result(workspace: Path) -> None:
    stale = workspace / "live" / "bai" / "result.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")
    shutil.rmtree(workspace / "samples")
    code, text = _run(workspace, workspace / "check" / "bai.pdf")
    assert code == EXIT_BAD_INPUT and text.startswith("LỖI NO_CORPUS: ")
    assert not stale.exists()
