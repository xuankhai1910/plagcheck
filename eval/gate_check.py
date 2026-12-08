"""The engine's quality gate on real samples and synthetic fixtures (PLAN M1 task 10).

``make gate-check``, inside the project Docker image only (poppler; DECISIONS.md), i.e.
``python -m eval.gate_check`` from the repository root.

Never outputs document text or file names. Real samples are known by the anonymous ids of
``eval/out/sample_ids.tsv`` (git-ignored), which this script reads and never writes: a PDF in
``--samples`` without an id stops the run before anything is extracted (ids are given by hand,
in the order the samples arrived).

Expected verdicts of the real samples: ``eval/expected_gates.tsv`` (committed; ids only), with
columns ``id verdict reason extractor required``; ``-`` means "not checked". Fixtures are checked
against their truth JSON (verdict, reason, pages without text) and are all required. A mismatch on
a required row makes the exit code 1; other mismatches are reported only.

Outputs: one log event per document (counts and ratios only) and ``--out/gate_check.md``, the
table pasted into docs/findings/extraction.md.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog

from eval.extract_spike import load_sample_ids, sample_pdfs
from plagcheck.config import Settings
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.models import (
    CodeDetection,
    ErrorCode,
    Extractor,
    PlagcheckError,
    QualityReport,
)
from tests.fixtures.make_pdfs import build_all

log = structlog.get_logger()

OK = "OK"
ANY = "-"  # not checked / not available
EXPECTED_COLUMNS = ("id", "verdict", "reason", "extractor", "required")
VERDICTS = frozenset({OK, *(code.value for code in ErrorCode)})
EXTRACTORS = frozenset({ANY, *(e.value for e in Extractor)})
_SAMPLE_ID = re.compile(r"S\d{2,}")
EXIT_OK, EXIT_MISMATCH, EXIT_UNKNOWN_SAMPLES = 0, 1, 2


class UnknownSamplesError(Exception):
    """PDFs without an anonymous id: the run stops (ids are never assigned here)."""

    def __init__(self, count: int) -> None:
        super().__init__(f"{count} sample file(s) without an id in sample_ids.tsv")
        self.count = count


@dataclass(frozen=True, slots=True)
class Expected:
    doc_id: str
    verdict: str
    reason: str = ANY
    extractor: str = ANY
    required: bool = True
    pages_without_text: int | None = None  # fixtures only


@dataclass(frozen=True, slots=True)
class Outcome:
    """What the gate said about one document: counts and ratios, no text."""

    doc_id: str
    verdict: str
    reason: str
    extractor: str
    branch: str
    ratios: dict[str, float | None]
    pages: int | None
    pages_without_text: int | None
    low_valid_pages: int | None
    other_raw_valid: float | None  # the extraction not kept, when pdftotext ran
    seconds: float

    @property
    def code_detection(self) -> str:
        """``content`` on the pdftotext path (no font names: code by content only); ``-`` if
        rejected."""
        if self.extractor == ANY:
            return ANY
        return CodeDetection.of(Extractor(self.extractor)).value


@dataclass(frozen=True, slots=True)
class Row:
    kind: str  # "sample" or "fixture"
    expected: Expected | None
    outcome: Outcome | None  # None: the sample file is missing
    problems: tuple[str, ...] = field(default=())

    @property
    def failed_required(self) -> bool:
        return bool(self.problems) and self.expected is not None and self.expected.required


# ----------------------------------------------------------------------------- inputs


def load_expected(path: Path) -> dict[str, Expected]:
    """Rows of ``eval/expected_gates.tsv``; ValueError on a malformed file."""
    rows: dict[str, Expected] = {}
    lines = [
        line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("#")
    ]
    if not lines or tuple(lines[0].split("\t")) != EXPECTED_COLUMNS:
        raise ValueError(f"{path}: header must be {' '.join(EXPECTED_COLUMNS)} (tab-separated)")
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        cells = line.split("\t")
        if len(cells) != len(EXPECTED_COLUMNS):
            raise ValueError(f"{path}: row {number} has {len(cells)} cells")
        doc_id, verdict, reason, extractor, required = cells
        if not _SAMPLE_ID.fullmatch(doc_id) or doc_id in rows:
            raise ValueError(f"{path}: row {number}: bad or repeated id")
        if verdict not in VERDICTS or extractor not in EXTRACTORS or not reason:
            raise ValueError(f"{path}: row {number}: bad verdict, reason or extractor")
        if required not in ("yes", "no"):
            raise ValueError(f"{path}: row {number}: required is yes or no")
        rows[doc_id] = Expected(doc_id, verdict, reason, extractor, required == "yes")
    return rows


def sample_files(samples: Path, ids_file: Path) -> dict[str, Path]:
    """Anonymous id -> PDF path. Raises UnknownSamplesError if a PDF has no id."""
    names = load_sample_ids(ids_file)  # file name -> id
    files = sample_pdfs(samples) if samples.is_dir() else []
    unknown = [pdf for pdf in files if pdf.name not in names]
    if unknown:
        raise UnknownSamplesError(len(unknown))
    return {names[pdf.name]: pdf for pdf in files}


# ----------------------------------------------------------------------------- running the gate


def run_gate(pdf: Path, doc_id: str, settings: Settings, password: str | None = None) -> Outcome:
    start = time.perf_counter()
    report: QualityReport | None
    try:
        result = extract_checked(pdf, settings, password=password)
        verdict, reason, report = OK, ANY, result.report
    except PlagcheckError as exc:
        verdict, reason, report = exc.error_code.value, exc.reason, exc.report
    seconds = time.perf_counter() - start
    kept = report.kept if report else None
    other = report.other if report else None
    return Outcome(
        doc_id=doc_id,
        verdict=verdict,
        reason=reason,
        extractor=kept.extractor.value if kept else ANY,
        branch=kept.branch.value if kept else ANY,
        ratios=kept.ratios() if kept else {},
        pages=report.pages if report else None,
        pages_without_text=report.pages_without_text if report else None,
        low_valid_pages=kept.low_valid_pages if kept else None,
        other_raw_valid=other.raw_valid if other else None,
        seconds=seconds,
    )


def problems(outcome: Outcome, expected: Expected) -> tuple[str, ...]:
    """Names of the expected fields the outcome does not meet."""
    found = []
    if outcome.verdict != expected.verdict:
        found.append("verdict")
    if expected.reason != ANY and outcome.reason != expected.reason:
        found.append("reason")
    if expected.extractor != ANY and outcome.extractor != expected.extractor:
        found.append("extractor")
    if (
        expected.pages_without_text is not None
        and outcome.pages_without_text != expected.pages_without_text
    ):
        found.append("pages_without_text")
    return tuple(found)


def check_samples(
    files: dict[str, Path], expected: dict[str, Expected], settings: Settings
) -> list[Row]:
    """Every expected id (a missing file is a problem) and every other sample with an id."""
    rows = []
    for doc_id in sorted(set(files) | set(expected), key=lambda i: int(i[1:])):
        want = expected.get(doc_id)
        if doc_id not in files:
            rows.append(Row("sample", want, None, ("missing",)))
            continue
        outcome = run_gate(files[doc_id], doc_id, settings)
        rows.append(Row("sample", want, outcome, problems(outcome, want) if want else ()))
    return rows


def fixture_expectations(truth: dict[str, Any], name: str) -> list[tuple[Expected, str | None]]:
    """(expectation, password) per run: an encrypted fixture is also opened with its password."""
    first = Expected(
        name,
        truth["expected_error"] or OK,
        truth.get("expected_reason") or ANY,
        pages_without_text=truth.get("pages_without_text"),
    )
    runs: list[tuple[Expected, str | None]] = [(first, None)]
    if password := truth.get("password"):
        runs.append((Expected(f"{name}+pw", OK), password))
    return runs


def check_fixtures(fixtures: Path, settings: Settings) -> list[Row]:
    rows = []
    for pdf in sample_pdfs(fixtures):
        truth = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
        for want, password in fixture_expectations(truth, pdf.stem):
            outcome = run_gate(pdf, want.doc_id, settings, password=password)
            rows.append(Row("fixture", want, outcome, problems(outcome, want)))
    return rows


# ----------------------------------------------------------------------------- output


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{100 * value:.1f}%"


def _num(value: int | None) -> str:
    return "-" if value is None else str(value)


def _status(row: Row) -> str:
    if row.expected is None:
        return "not listed"
    if not row.problems:
        return "ok"
    label = "FAIL" if row.expected.required else "differs"
    return f"{label}: {', '.join(row.problems)}"


def _expected_text(want: Expected | None) -> str:
    if want is None:
        return "-"
    parts = [want.verdict]
    if want.reason != ANY:
        parts.append(f"({want.reason})")
    if want.extractor != ANY:
        parts.append(want.extractor)
    return " ".join(parts)


TABLE_HEADER = (
    "| ID | Bắt buộc | Mong đợi | Verdict | Lý do | Nhánh | Extractor (bản kia: thô) "
    "| code_detection | Thô | D/L | Có dấu/L | Hợp lệ/D | Dính/L | Hư từ/L | Âm tiết lỗi/L "
    "| Trang | Trang không chữ | Trang hợp lệ < 80% | s | Kết quả |\n" + "|---" * 20 + "|\n"
)


def render(rows: Sequence[Row]) -> str:
    out = []
    for kind, title in (("sample", "Mẫu thật"), ("fixture", "Fixture tổng hợp")):
        out.append(f"### {title}\n\n{TABLE_HEADER}")
        for row in (r for r in rows if r.kind == kind):
            want, got = row.expected, row.outcome
            doc_id = got.doc_id if got else (want.doc_id if want else "?")
            required = "có" if want and want.required else ""
            if got is None:
                cells = ["missing"] + ["-"] * 15
            else:
                r = got.ratios
                extractor = got.extractor
                if got.other_raw_valid is not None:
                    extractor += f" ({_pct(got.other_raw_valid)})"
                cells = [
                    got.verdict,
                    got.reason,
                    got.branch,
                    extractor,
                    got.code_detection,
                    _pct(r.get("raw_valid")),
                    _pct(r.get("denominator")),
                    _pct(r.get("accented")),
                    _pct(r.get("valid")),
                    _pct(r.get("glued")),
                    _pct(r.get("function_words")),
                    _pct(r.get("invalid_syllables")),
                    _num(got.pages),
                    _num(got.pages_without_text),
                    _num(got.low_valid_pages),
                    f"{got.seconds:.1f}",
                ]
            line = [doc_id, required, _expected_text(want), *cells, _status(row)]
            out.append("| " + " | ".join(line) + " |\n")
        out.append("\n")
    return "".join(out)


def _log_row(row: Row) -> None:
    got = row.outcome
    event: dict[str, Any] = {
        "kind": row.kind,
        "required": bool(row.expected and row.expected.required),
        "status": _status(row),
    }
    if got is not None:
        event.update(
            doc=got.doc_id,
            verdict=got.verdict,
            reason=got.reason,
            branch=got.branch,
            extractor=got.extractor,
            code_detection=got.code_detection,
            pages=got.pages,
            pages_without_text=got.pages_without_text,
            low_valid_pages=got.low_valid_pages,
            seconds=round(got.seconds, 2),
            **{k: (round(v, 4) if v is not None else None) for k, v in got.ratios.items()},
        )
    elif row.expected is not None:
        event["doc"] = row.expected.doc_id
    log.info("gate_check", **event)


# ----------------------------------------------------------------------------- main


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="the engine's quality gate on samples + fixtures")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--expected", type=Path, default=Path("eval/expected_gates.tsv"))
    parser.add_argument("--fixtures", type=Path, default=Path("tests/fixtures/out"))
    parser.add_argument("--out", type=Path, default=Path("eval/out"))
    args = parser.parse_args(argv)

    try:
        files = sample_files(args.samples, args.ids)
    except UnknownSamplesError as exc:
        log.error(
            "samples_without_id",
            count=exc.count,
            hint="add them to the ids file by hand; file names are not printed (AGENTS.md 2.6)",
        )
        return EXIT_UNKNOWN_SAMPLES
    settings = Settings()
    build_all(args.fixtures)  # always fresh: the truth follows make_pdfs.py
    rows = check_samples(files, load_expected(args.expected), settings)
    rows += check_fixtures(args.fixtures, settings)
    for row in rows:
        _log_row(row)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "gate_check.md").write_text(render(rows), encoding="utf-8")
    failed = [r for r in rows if r.failed_required]
    differs = [r for r in rows if r.problems and not r.failed_required]
    log.info(
        "gate_check_done",
        documents=len(rows),
        required_failures=len(failed),
        other_differences=len(differs),
        table=str(args.out / "gate_check.md"),
    )
    return EXIT_MISMATCH if failed else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
