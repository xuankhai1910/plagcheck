"""make gate-check (eval/gate_check.py): expected table, id refusal, comparison, fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest
from structlog.testing import capture_logs

from eval import gate_check
from eval.gate_check import (
    ANY,
    OK,
    Expected,
    Outcome,
    Row,
    UnknownSamplesError,
    check_fixtures,
    check_samples,
    fixture_expectations,
    load_expected,
    problems,
    render,
    sample_files,
)
from plagcheck.config import Settings

SETTINGS = Settings(_env_file=None)
COMMITTED = Path(__file__).resolve().parents[2] / "eval" / "expected_gates.tsv"
HEADER = "id\tverdict\treason\textractor\trequired\n"


def test_committed_table_holds_criterion_3_of_plan_m1() -> None:
    rows = load_expected(COMMITTED)
    assert list(rows) == [f"S{n:02d}" for n in range(1, 34)]
    required = {i for i, r in rows.items() if r.required}
    assert required == {
        "S01", "S04", "S19", "S20", "S22", "S23", "S26", "S28", "S29", "S30", "S31", "S32", "S33",
    }  # fmt: skip
    for doc_id in ("S20", "S30", "S31", "S32", "S33"):
        assert rows[doc_id].verdict == OK
    assert rows["S30"].extractor == "pdftotext"
    assert rows["S20"].extractor == rows["S32"].extractor == "pdfplumber"
    assert {i for i, r in rows.items() if r.extractor != ANY} == {"S20", "S30", "S32"}
    assert (rows["S28"].verdict, rows["S28"].reason) == ("UNREADABLE_TEXT", "low_syllable_ratio")
    for doc_id in ("S01", "S22"):
        assert (rows[doc_id].verdict, rows[doc_id].reason) == ("SCANNED_PDF", "image_pages")
    for doc_id in ("S04", "S19", "S23", "S29"):
        assert (rows[doc_id].verdict, rows[doc_id].reason) == ("SCANNED_PDF", "no_text_layer")
    assert rows["S26"].verdict == "TOO_LARGE"
    assert all(r.verdict == OK for r in rows.values() if not r.required)


@pytest.mark.parametrize(
    "body",
    [
        "id\tverdict\n",  # header
        HEADER + "S01\tOK\t-\t-\n",  # cells
        HEADER + "X1\tOK\t-\t-\tyes\n",  # id
        HEADER + "S01\tOK\t-\t-\tyes\nS01\tOK\t-\t-\tno\n",  # repeated id
        HEADER + "S01\tFINE\t-\t-\tyes\n",  # verdict
        HEADER + "S01\tOK\t-\tpymupdf\tyes\n",  # extractor
        HEADER + "S01\tOK\t\t-\tyes\n",  # empty reason
        HEADER + "S01\tOK\t-\t-\tmaybe\n",  # required
    ],
)
def test_malformed_tables_are_refused(tmp_path: Path, body: str) -> None:
    path = tmp_path / "expected.tsv"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError):
        load_expected(path)


def _samples(tmp_path: Path, names: list[str], ids: dict[str, str]) -> tuple[Path, Path]:
    folder = tmp_path / "samples"
    folder.mkdir()
    for name in names:
        (folder / name).write_bytes(b"%PDF-1.4\n")
    ids_file = tmp_path / "sample_ids.tsv"
    ids_file.write_text("".join(f"{i}\t{n}\n" for n, i in ids.items()), encoding="utf-8")
    return folder, ids_file


def test_sample_files_by_id(tmp_path: Path) -> None:
    folder, ids_file = _samples(tmp_path, ["b.pdf", "a.PDF"], {"a.PDF": "S02", "b.pdf": "S01"})
    assert sample_files(folder, ids_file) == {"S01": folder / "b.pdf", "S02": folder / "a.PDF"}


def test_a_sample_without_id_stops_the_run_and_ids_are_not_written(tmp_path: Path) -> None:
    secret = "Nguyen Van A 20201234.pdf"
    folder, ids_file = _samples(tmp_path, ["a.pdf", secret], {"a.pdf": "S01"})
    before = ids_file.read_text(encoding="utf-8")
    with pytest.raises(UnknownSamplesError) as error:
        sample_files(folder, ids_file)
    assert error.value.count == 1

    argv = ["--samples", str(folder), "--ids", str(ids_file), "--out", str(tmp_path / "out")]
    with capture_logs() as logs:
        assert gate_check.main(argv) == gate_check.EXIT_UNKNOWN_SAMPLES
    assert ids_file.read_text(encoding="utf-8") == before
    assert logs and secret not in repr(logs) and "20201234" not in repr(logs)
    assert not (tmp_path / "out").exists()


def _outcome(**kw: object) -> Outcome:
    base: dict[str, object] = {
        "doc_id": "S01",
        "verdict": OK,
        "reason": ANY,
        "extractor": "pdfplumber",
        "branch": "vi",
        "ratios": {"raw_valid": 0.9},
        "pages": 10,
        "pages_without_text": 1,
        "low_valid_pages": 0,
        "other_raw_valid": None,
        "seconds": 1.0,
    }
    base.update(kw)
    return Outcome(**base)  # type: ignore[arg-type]


def test_problems_compare_only_what_is_expected() -> None:
    got = _outcome()
    assert problems(got, Expected("S01", OK)) == ()
    assert problems(got, Expected("S01", OK, extractor="pdftotext")) == ("extractor",)
    assert problems(got, Expected("S01", "SCANNED_PDF", "image_pages")) == ("verdict", "reason")
    assert problems(got, Expected("S01", OK, pages_without_text=2)) == ("pages_without_text",)


def test_missing_and_unlisted_samples() -> None:
    expected = {
        "S98": Expected("S98", OK, required=True),
        "S99": Expected("S99", OK, required=False),
    }
    rows = check_samples({}, expected, SETTINGS)
    assert [(r.expected.doc_id if r.expected else None, r.problems) for r in rows] == [
        ("S98", ("missing",)),
        ("S99", ("missing",)),
    ]
    assert [r.failed_required for r in rows] == [True, False]


def test_fixture_expectations_add_a_password_run() -> None:
    truth = {
        "expected_error": "ENCRYPTED_PDF",
        "expected_reason": "password_required",
        "password": "pw",
        "pages_without_text": None,
    }
    runs = fixture_expectations(truth, "encrypted")
    assert runs == [
        (Expected("encrypted", "ENCRYPTED_PDF", "password_required"), None),
        (Expected("encrypted+pw", OK), "pw"),
    ]
    ok = {"expected_error": None, "pages_without_text": 4}
    assert fixture_expectations(ok, "blank_40") == [
        (Expected("blank_40", OK, pages_without_text=4), None)
    ]


def test_render_has_no_text_and_marks_failures() -> None:
    rows = [
        Row("sample", Expected("S30", OK, extractor="pdftotext"), _outcome(doc_id="S30"), ("x",)),
        Row("sample", Expected("S02", OK, required=False), _outcome(doc_id="S02"), ("verdict",)),
        Row("sample", Expected("S03", OK), None, ("missing",)),
        Row("fixture", Expected("word_style", OK), _outcome(doc_id="word_style")),
    ]
    table = render(rows)
    assert "FAIL: x" in table and "differs: verdict" in table and "missing" in table
    assert "| word_style |" in table and "| ok |" in table
    assert table.count("\n| S") == 3


def test_pdftotext_rows_say_how_code_was_found() -> None:
    """DECISIONS 2026-12-04: results on the pdftotext path say code was found by content."""
    assert _outcome(extractor="pdftotext").code_detection == "content"
    assert _outcome(extractor="pdfplumber").code_detection == "font"
    assert _outcome(verdict="SCANNED_PDF", extractor=ANY).code_detection == ANY
    row = Row("sample", Expected("S30", OK), _outcome(doc_id="S30", extractor="pdftotext"))
    assert "| pdftotext | content |" in render([row])


@pytest.mark.docker
def test_every_fixture_meets_its_truth(synthetic_pdfs: dict[str, Path]) -> None:
    folder = next(iter(synthetic_pdfs.values())).parent
    rows = check_fixtures(folder, SETTINGS)
    assert len(rows) == len(synthetic_pdfs) + 1  # + the encrypted fixture opened with its password
    assert [(r.outcome.doc_id if r.outcome else "", r.problems) for r in rows if r.problems] == []
