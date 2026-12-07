"""CLI check-local (src/plagcheck/cli.py, M2 task 7): ids, output, the checked file stays out."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from plagcheck.cli import EXIT_BAD_INPUT, EXIT_REJECTED, app, assign_ids, read_ids

RUNNER = CliRunner()


@pytest.fixture
def workspace(synthetic_pdfs: dict[str, Path], tmp_path: Path) -> Path:
    """A corpus folder with secret-looking file names, one of them known by id."""
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    shutil.copy(synthetic_pdfs["word_style"], corpus / "Nguyen Van A 2012345.pdf")
    shutil.copy(synthetic_pdfs["scanned"], corpus / "Tran Thi B 2054321.pdf")
    shutil.copy(synthetic_pdfs["blank_40"], corpus / "Le C.pdf")
    (tmp_path / "ids.tsv").write_text("S05\tNguyen Van A 2012345.pdf\n", encoding="utf-8")
    shutil.copy(synthetic_pdfs["latex_style"], tmp_path / "check.pdf")
    return tmp_path


def _run(ws: Path, file: Path, *extra: str) -> tuple[int, str]:
    args = [
        "check-local",
        str(file),
        "--corpus",
        str(ws / "corpus"),
        "--ids",
        str(ws / "ids.tsv"),
        "--new-ids",
        str(ws / "out" / "corpus_ids.tsv"),
        "--cache",
        str(ws / "cache"),
        *extra,
    ]
    result = RUNNER.invoke(app, args)
    return result.exit_code, result.output


def test_ids_table_and_new_ids(tmp_path: Path) -> None:
    table = tmp_path / "ids.tsv"
    table.write_text("S01\tb.pdf\n# comment\nbroken\n", encoding="utf-8")
    known = read_ids(table)
    assert known == {"b.pdf": "S01"} and read_ids(tmp_path / "missing.tsv") == {}
    files = [tmp_path / n for n in ("z.pdf", "b.pdf", "a.pdf")]
    ids, new = assign_ids(files, known)
    assert {p.name: i for p, i in ids.items()} == {"a.pdf": "C01", "b.pdf": "S01", "z.pdf": "C02"}
    assert new == {"C01": "a.pdf", "C02": "z.pdf"}


def test_check_prints_scores_pairs_and_ids_only(workspace: Path) -> None:
    code, out = _run(workspace, workspace / "check.pdf", "--json", str(workspace / "r.json"))
    assert code == 0, out
    assert "Bài kiểm tra: CHECK" in out
    assert "Kho: 2 tài liệu được so" in out
    assert "C02 SCANNED_PDF" in out  # rejected corpus file, shown by id
    assert "word_coverage " in out
    assert "Câu khuôn mẫu, không tính vào %" in out  # the acknowledgement and headings
    assert "S05:" in out and "C01:" in out
    assert "Bài:" in out and "Nguồn:" in out  # sentence pairs, with text
    for secret in ("Nguyen", "Tran", "Le C", "2012345"):
        assert secret not in out
    new_ids = (workspace / "out" / "corpus_ids.tsv").read_text(encoding="utf-8")
    assert new_ids == "C01\tLe C.pdf\nC02\tTran Thi B 2054321.pdf\n"

    data = json.loads((workspace / "r.json").read_text(encoding="utf-8"))
    s = data["summary"]
    assert data["boilerplate"] and all(m["boilerplate"] for m in data["boilerplate"])
    # every eligible word is either counted or on a boilerplate sentence
    assert s["matched_words"] + s["excluded_tokens"]["boilerplate_sentences"] == s["eligible_words"]
    assert data["document"]["code_detection"] == "font"
    pair = data["passages"][0]["matches"][0]
    assert {"check_page", "source_id", "source_page", "sim", "label", "check_text"} <= set(pair)
    # The checked file is never cached: only the three corpus files are.
    assert len(list((workspace / "cache").glob("*.json"))) == 3


def test_a_check_file_inside_the_corpus_is_left_out(workspace: Path) -> None:
    code, out = _run(workspace, workspace / "corpus" / "Nguyen Van A 2012345.pdf")
    assert code == 0, out
    by_id = _run(workspace, Path("S05"))[1]  # the id names the same file
    assert "Bài kiểm tra: S05" in by_id and "Kho: 1 tài liệu được so" in by_id
    assert "Bài kiểm tra: S05" in out
    assert "bỏ (cùng file với bài kiểm tra): S05" in out
    assert "Kho: 1 tài liệu được so" in out
    assert "Nguyen" not in out


def test_rejected_check_file_and_bad_paths(
    workspace: Path, synthetic_pdfs: dict[str, Path]
) -> None:
    code, out = _run(workspace, synthetic_pdfs["scanned"], "--no-cache")
    assert code == EXIT_REJECTED and "SCANNED_PDF (image_pages)" in out
    code, out = _run(workspace, workspace / "missing.pdf")
    assert code == EXIT_BAD_INPUT and "make check FILE=" in out
