"""Regression test of the demo of 2026-12-09 (tag ``demo-2026-12-09``, docs/DEMO.md).

Runs the three cases of ``make demo`` (seed 20261204, 22-document corpus) into ``tmp_path`` and
compares each case's score, level and passage count with ``demo_snapshot.json``. Numbers may
change only on purpose: bump ``PIPELINE_VERSION``, rewrite the snapshot with
``UPDATE_DEMO_SNAPSHOT=1`` and record the reason in docs/DECISIONS.md.

The snapshot also holds the sha256 of every input (the two synthetic PDFs, the held-out sample and
the corpus), so a failure tells "the inputs changed" (e.g. the synthetic sets were regenerated)
apart from "the engine changed". Ids and numbers only, never file names or text (AGENTS 2.6).

Needs the git-ignored inputs (data/samples, eval/datasets/plag/20261204, eval/out/sample_ids.tsv)
and the Docker image (WeasyPrint, poppler): ``make test-docker``. Skipped with a reason otherwise.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from eval.demo import first_of
from eval.demo import main as demo_main
from plagcheck.cli import read_ids, resolve_file, sha256
from plagcheck.engine.pipeline import PIPELINE_VERSION

pytestmark = pytest.mark.docker

SNAPSHOT = Path(__file__).with_name("demo_snapshot.json")
SEED = 20261204
SAMPLES = Path("data/samples")
PLAG_SET = Path("eval/datasets/plag") / str(SEED)
IDS = Path("eval/out/sample_ids.tsv")
HELD_OUT_SAMPLE = "S25"
UPDATE = os.environ.get("UPDATE_DEMO_SNAPSHOT") == "1"


def corpus_sha256(folder: Path) -> str:
    """One hash over the content hashes of every PDF of the folder (names left out)."""
    digests = sorted(sha256(p) for p in folder.glob("*.pdf"))
    return hashlib.sha256("\n".join(digests).encode()).hexdigest()


def inputs() -> dict[str, dict[str, str]]:
    """Input id and sha256 of each case, plus the corpus."""
    sample = resolve_file(Path(HELD_OUT_SAMPLE), SAMPLES, read_ids(IDS))
    files = {
        "a_tron_nguon": first_of(PLAG_SET, "mixed"),
        "b_nguyen_doan": first_of(PLAG_SET, "verbatim"),
        f"c_ngoai_kho_{HELD_OUT_SAMPLE}": sample,
    }
    out = {
        case: {"input": HELD_OUT_SAMPLE if f == sample else f.stem, "sha256": sha256(f)}
        for case, f in files.items()
    }
    out["corpus"] = {"input": str(SAMPLES), "sha256": corpus_sha256(SAMPLES)}
    return out


def case_numbers(result: dict[str, Any]) -> dict[str, Any]:
    s = result["summary"]
    return {
        "word_coverage": s["word_coverage"],
        "sentence_ratio": s["sentence_ratio"],
        "level": s["level"],
        "report_passages": result["report_passages"],
        "documents_compared": result["corpus"]["documents_compared"],
    }


def test_demo_cases_match_snapshot(tmp_path: Path) -> None:
    missing = [p for p in (SAMPLES, PLAG_SET, IDS) if not p.exists()]
    if missing or not any(SAMPLES.glob("*.pdf")):
        pytest.skip(f"demo inputs missing: {', '.join(map(str, missing)) or SAMPLES}")

    assert demo_main(["--seed", str(SEED), "--out", str(tmp_path)]) == 0
    got_inputs = inputs()
    cases = {
        case: case_numbers(json.loads((tmp_path / case / "result.json").read_text("utf-8")))
        for case in got_inputs
        if case != "corpus"
    }
    current = {
        "pipeline_version": PIPELINE_VERSION,
        "seed": SEED,
        "inputs": got_inputs,
        "cases": cases,
    }
    if UPDATE:
        SNAPSHOT.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", "utf-8")
        return

    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert snap["pipeline_version"] == PIPELINE_VERSION, (
        "PIPELINE_VERSION changed: rerun with UPDATE_DEMO_SNAPSHOT=1 and record the new demo "
        "numbers and the reason in docs/DECISIONS.md"
    )
    assert snap["inputs"] == got_inputs, (
        "demo inputs changed (synthetic set, held-out sample or corpus), not the engine: "
        "check why, then rerun with UPDATE_DEMO_SNAPSHOT=1 and note it in docs/DECISIONS.md"
    )
    for case, numbers in cases.items():
        expected = snap["cases"][case]
        assert numbers["level"] == expected["level"], case
        assert numbers["report_passages"] == expected["report_passages"], case
        assert numbers["documents_compared"] == expected["documents_compared"], case
        for key in ("word_coverage", "sentence_ratio"):
            assert numbers[key] == pytest.approx(expected[key], abs=1e-4), (case, key)
