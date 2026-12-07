"""Precision / recall of the synthetic set (eval/eval_plagiarism.py, M2 task 10)."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.eval_plagiarism import (
    DocResult,
    StaleSetError,
    all_seeds,
    criterion_6,
    evaluate,
    labels_from_unlabelled,
    original_label,
    render,
    render_seeds,
    render_unlabelled,
    seed_stats,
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
        truth = truth_of(spec, write_pdf(spec, pdf), split, SETTINGS, seed=3)
        assert truth["seed"] == 3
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


def _mixed(seed_recalls: dict[int, tuple[int, int]]) -> dict[int, list[DocResult]]:
    """Two mixed documents per seed sharing ``(detected, copied)``."""
    out = {}
    for seed, (detected, copied) in seed_recalls.items():
        first = DocResult("P07", "mixed", copied=copied // 2, detected=detected // 2)
        second = DocResult(
            "P08", "mixed", copied=copied - copied // 2, detected=detected - detected // 2
        )
        out[seed] = [first, second]
    return out


@pytest.mark.parametrize(
    ("recalls", "passed"),
    [
        ({1: (45, 50), 2: (46, 50), 3: (47, 50)}, True),  # mean 92%, lowest 90%
        ({1: (42, 50), 2: (50, 50), 3: (50, 50)}, False),  # mean 94.7%, lowest 84% < 85%
        ({1: (44, 50), 2: (44, 50), 3: (46, 50)}, False),  # lowest 88%, mean 89.3% < 90%
        ({1: (45, 50), 2: (45, 50)}, True),  # exactly 90%: >= passes
    ],
)
def test_criterion_6_takes_the_mean_and_the_lowest_seed(
    recalls: dict[int, tuple[int, int]], passed: bool
) -> None:
    per_seed = _mixed(recalls)
    settings = _with_seeds(tuple(recalls))
    assert seed_stats(1, per_seed[1], "mixed").recall == recalls[1][0] / recalls[1][1]
    assert criterion_6(per_seed, settings) is passed
    table = render_seeds(per_seed, settings)
    assert ("ĐẠT" in table) is passed
    assert "## Seed 1" in table and "| mixed | " in table


def _with_seeds(seeds: tuple[int, ...]) -> Settings:
    return SETTINGS.model_copy(
        update={"evaluation": SETTINGS.evaluation.model_copy(update={"plag_seeds": seeds})}
    )


def test_a_run_on_some_seeds_gives_no_verdict_on_criterion_6() -> None:
    """make eval-plag SEED=…: one seed below the mean threshold is not a failure of criterion 6,
    which is defined on every seed of the config."""
    per_seed = _mixed({1: (44, 50)})  # 88% < 90% mean
    settings = _with_seeds((1, 2, 3))
    assert not all_seeds(per_seed, settings)
    table = render_seeds(per_seed, settings)
    assert "chưa xét (1 / 3 seed" in table
    assert "ĐẠT" not in table and "TRƯỢT" not in table
    assert all_seeds(_mixed({1: (44, 50), 2: (45, 50), 3: (46, 50)}), settings)
