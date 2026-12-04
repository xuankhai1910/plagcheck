"""Precision / recall of the synthetic set (eval/eval_plagiarism.py, M2 task 10)."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.eval_plagiarism import (
    DocResult,
    StaleSetError,
    evaluate,
    labels_from_unlabelled,
    original_label,
    render,
    render_unlabelled,
)
from eval.make_plagiarism import ORIGINAL, SpecSentence, Split, build_specs, truth_of, write_pdf
from eval.pair_labels import CHEP, KHUON, PairLabel, PairLabels, Side
from plagcheck.config import Settings
from plagcheck.engine.models import Match, MatchLabel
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


def test_reported_originals_use_the_owner_labels(split: Split) -> None:
    original = SpecSentence("x", ORIGINAL, held=("S15", 4))
    top = Match(0, "S03", 7, 0.95, MatchLabel.VERBATIM, (0, 1))
    held, src = split.held["S15"].sentences[4], split.corpus["S03"].sentences[7]
    pair = (("S15", 4), ("S03", 7))
    labels = PairLabels(
        [PairLabel(Side.of("S03", 7, src), Side.of("S15", 4, held), CHEP, "D1")], "m"
    )
    assert original_label(original, top, labels, split) == (CHEP, pair)
    assert original_label(original, top, PairLabels([], "m"), split) == (None, pair)

    r = DocResult("P01", "verbatim", originals=10, reported=3, correct=1, false_alarms=2)
    r.caught_originals, r.unlabelled = 1, [pair]
    table = render([r])
    assert "Nhãn `chep` (bắt đúng): 1" in table and "chưa có nhãn 1" in table
    assert "20.0% (2/10)" in table and "10.0% (1/10)" in table  # all / if unlabelled were chep
    filled = render_unlabelled([r], split).replace("khuon): ____", "khuon): khuon")
    assert "## U01 · S15 #4" in filled and held.text in filled  # text: git-ignored file only
    rows = labels_from_unlabelled(filled, split)
    assert [(x.a.doc_id, x.a.sentence, x.b.doc_id, x.b.sentence, x.label) for x in rows] == [
        ("S15", 4, "S03", 7, KHUON)
    ]
    assert labels_from_unlabelled(render_unlabelled([r], split), split) == []  # empty cell
