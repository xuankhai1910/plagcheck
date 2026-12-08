"""Regression test of the demo of 2026-12-09 (tag ``demo-2026-12-09``, docs/DEMO.md).

Runs the three cases of ``make demo`` (seed 20261204, 22-document corpus) into ``tmp_path`` and
compares each case's score, level and passage count with ``demo_snapshot.json``; the same three
cases on the synthetic set of the current pipeline (``PLAG_SETS``) with
``demo_snapshot_m2.11.json``. Numbers may change only on purpose: bump ``PIPELINE_VERSION``,
rewrite the snapshot with ``UPDATE_DEMO_SNAPSHOT=1`` and record the reason in docs/DECISIONS.md.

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
from eval.make_plagiarism import PLAG_SETS
from plagcheck.cli import read_ids, resolve_file, sha256
from plagcheck.engine.pipeline import PIPELINE_VERSION

pytestmark = pytest.mark.docker

SEED = 20261204
SAMPLES = Path("data/samples")
# (synthetic sets, snapshot): the frozen demo set of m2.10 (never regenerated, DECISIONS
# 2026-12-08) and the set of the current pipeline, each with its own snapshot.
SETS = {
    "demo": (Path("eval/datasets/plag"), Path(__file__).with_name("demo_snapshot.json")),
    "current": (PLAG_SETS, Path(__file__).with_name("demo_snapshot_m2.11.json")),
}
IDS = Path("eval/out/sample_ids.tsv")
HELD_OUT_SAMPLE = "S25"
UPDATE = os.environ.get("UPDATE_DEMO_SNAPSHOT") == "1"


def corpus_sha256(folder: Path) -> str:
    """One hash over the content hashes of every PDF of the folder (names left out)."""
    digests = sorted(sha256(p) for p in folder.glob("*.pdf"))
    return hashlib.sha256("\n".join(digests).encode()).hexdigest()


def inputs(plag_set: Path) -> dict[str, dict[str, str]]:
    """Input id and sha256 of each case, plus the corpus."""
    sample = resolve_file(Path(HELD_OUT_SAMPLE), SAMPLES, read_ids(IDS))
    files = {
        "a_tron_nguon": first_of(plag_set, "mixed"),
        "b_nguyen_doan": first_of(plag_set, "verbatim"),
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


@pytest.mark.parametrize("which", sorted(SETS))
def test_demo_cases_match_snapshot(tmp_path: Path, which: str) -> None:
    plag, snapshot = SETS[which]
    plag_set = plag / str(SEED)
    missing = [p for p in (SAMPLES, plag_set, IDS) if not p.exists()]
    if missing or not any(SAMPLES.glob("*.pdf")):
        pytest.skip(f"demo inputs missing: {', '.join(map(str, missing)) or SAMPLES}")

    args = ["--seed", str(SEED), "--plag", str(plag), "--out", str(tmp_path)]
    assert demo_main(args) == 0
    got_inputs = inputs(plag_set)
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
        snapshot.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", "utf-8")
        return

    snap = json.loads(snapshot.read_text(encoding="utf-8"))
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
