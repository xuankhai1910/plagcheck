"""make zone-ranges (eval/zone_ranges.py): page ranges and speed, never text."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from eval import gate_check, zone_ranges
from eval.zone_ranges import SampleZones, format_runs, render
from plagcheck.engine.models import Zone


def test_format_runs() -> None:
    dash = chr(0x2013)
    assert format_runs([(1, 3), (5, 5), (7, 8)]) == f"1{dash}3, 5, 7{dash}8"
    assert format_runs([]) == ""


def test_render_lists_ranges_speed_and_rejections() -> None:
    done = SampleZones(
        "S31",
        "OK",
        pages=4,
        extractor="pdfplumber",
        ranges={Zone.BODY: [(1, 4)], Zone.CODE: [(2, 2)]},
        lines={Zone.BODY: 30, Zone.CODE: 5},
        words={Zone.BODY: 300, Zone.CODE: 20},
        tokens=280,
        sentences=20,
        seconds={"extract_gate": 1.0, "zones": 0.5, "normalize": 0.3, "segment": 0.2},
    )
    table = render([done, SampleZones("S01", "SCANNED_PDF")])
    assert "| S31 | pdfplumber | 4 | 1.00 | 0.50 | 0.30 | 0.20 | 2.00 | 2.0 | 280 | 20 |" in table
    assert "| body | 30 | 300 | 1" + chr(0x2013) + "4 |" in table
    assert "| code | 5 | 20 | 2 |" in table
    assert "S01 (SCANNED_PDF)" in table
    assert "2.0 trang/s" in table


def test_render_says_how_code_was_found_on_pdftotext() -> None:
    content = SampleZones("S30", "OK", pages=1, extractor="pdftotext", code_detection="content")
    content.seconds.update({"extract_gate": 1.0, "zones": 0.0, "normalize": 0.0, "segment": 0.0})
    assert "**S30** (1 trang, pdftotext, `code_detection: content`)" in render([content])


def _samples(tmp_path: Path, names: list[str]) -> tuple[Path, Path]:
    ids_file = tmp_path / "sample_ids.tsv"
    ids_file.write_text(
        "".join(f"S{n:02d}\t{name}\n" for n, name in enumerate(names, start=1)), encoding="utf-8"
    )
    return tmp_path, ids_file


def test_unknown_ids_stop_the_run(tmp_path: Path) -> None:
    folder = tmp_path / "samples"
    folder.mkdir()
    (folder / "a.pdf").write_bytes(b"%PDF-1.4\n")
    _, ids_file = _samples(tmp_path, ["a.pdf"])
    argv = ["S07", "--samples", str(folder), "--ids", str(ids_file), "--out", str(tmp_path)]
    assert zone_ranges.main(argv) == zone_ranges.EXIT_NO_SUCH_ID
    (folder / "b.pdf").write_bytes(b"%PDF-1.4\n")  # no id
    assert zone_ranges.main(argv) == gate_check.EXIT_UNKNOWN_SAMPLES


@pytest.mark.docker
def test_fixtures_end_to_end_without_text(synthetic_pdfs: dict[str, Path], tmp_path: Path) -> None:
    folder = tmp_path / "samples"
    folder.mkdir()
    names = ["word_style.pdf", "code_heavy.pdf", "scanned.pdf"]
    for name in names:
        shutil.copy(synthetic_pdfs[name.removesuffix(".pdf")], folder / name)
    _, ids_file = _samples(tmp_path, names)
    argv = ["--all", "--samples", str(folder), "--ids", str(ids_file), "--out", str(tmp_path)]
    assert zone_ranges.main(argv) == zone_ranges.EXIT_OK

    table = (tmp_path / "zone_ranges.md").read_text(encoding="utf-8")
    assert "**S01** (9 trang, pdfplumber)" in table
    assert "| toc |" in table and "| code |" in table
    assert "S03 (SCANNED_PDF)" in table
    for name in names[:2]:
        truth = json.loads(
            synthetic_pdfs[name.removesuffix(".pdf")].with_suffix(".truth.json").read_text("utf-8")
        )
        for line in truth["lines"]:
            if len(line["text"].split()) >= 4:
                assert line["text"] not in table
