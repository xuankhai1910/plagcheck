"""Precision / recall of the synthetic set (eval/eval_plagiarism.py, M2 task 10)."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.eval_plagiarism import StaleSetError, evaluate, render
from eval.make_plagiarism import Split, build_specs, truth_of, write_pdf
from plagcheck.config import Settings
from tests.fixtures.plag import synthetic_split

SETTINGS = Settings(_env_file=None)


@pytest.fixture(scope="module")
def split() -> Split:
    return synthetic_split(SETTINGS)


def test_verbatim_and_mixed_documents(split: Split, tmp_path: Path) -> None:
    specs = build_specs(split, SETTINGS, seed=3)
    results = []
    for spec in (specs[0], specs[6]):  # verbatim, mixed
        pdf = tmp_path / f"{spec.doc_id}.pdf"
        truth = truth_of(spec, write_pdf(spec, pdf), split, SETTINGS)
        r = evaluate(spec, truth, pdf, split, SETTINGS)
        results.append(r)
        assert r.copied > 0 and r.originals > 0
        assert r.false_alarms == 0 and r.unlabelled_reported == 0  # invented text: no common
        assert r.correct == r.reported  # every report is a copied sentence, right source
        assert r.page_ok == r.detected
    verbatim = results[0]
    assert verbatim.detected == verbatim.copied
    assert abs(verbatim.coverage_error) < 0.01
    table = render(results)
    assert "| verbatim | " in table and "Báo oan" in table


def test_a_stale_truth_is_refused(split: Split, tmp_path: Path) -> None:
    spec = build_specs(split, SETTINGS, seed=3)[0]
    pdf = tmp_path / "P01.pdf"
    truth = truth_of(spec, write_pdf(spec, pdf), split, SETTINGS)
    with pytest.raises(StaleSetError):
        evaluate(spec, {**truth, "token_sha256": "0" * 64}, pdf, split, SETTINGS)
    with pytest.raises(StaleSetError):
        evaluate(spec, {**truth, "pipeline_version": "m0"}, pdf, split, SETTINGS)
