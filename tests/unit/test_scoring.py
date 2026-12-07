"""Coverage, sentence ratio, per-source shares, common sentences, levels (engine/scoring.py)."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

from plagcheck.config import ScoringSettings
from plagcheck.engine.align import merge_passages
from plagcheck.engine.models import Level, Match, MatchLabel, Zone
from plagcheck.engine.scoring import level, score
from tests.fixtures.indexed import SETTINGS, make_doc

BODY = {Zone.BODY}


def _m(q: int, source: str, sim: float, matched: range | tuple[int, ...]) -> Match:
    kind = MatchLabel.VERBATIM if sim >= 0.9 else MatchLabel.NEAR_VERBATIM
    return Match(q, source, 0, sim, kind, tuple(matched))


def test_coverage_counts_each_word_once_and_gives_it_to_the_best_source() -> None:
    ten_a, ten_b = [f"a{j}" for j in range(10)], [f"b{j}" for j in range(10)]
    check = make_doc("Q", [ten_a, ten_b, ["c"] * 4])
    matches = [
        _m(0, "S1", 0.80, range(0, 8)),
        _m(0, "S2", 0.95, range(4, 10)),  # better: words 4-9 go to S2
        _m(1, "S1", 0.75, range(0, 5)),
    ]
    stats = score(check, matches, merge_passages(matches, SETTINGS.align), (), BODY, SETTINGS)
    assert (stats.eligible_sentences, stats.eligible_words) == (2, 20)
    assert stats.matched_words == 4 + 6 + 5
    assert {s.source_id: s.words for s in stats.sources} == {"S1": 9, "S2": 6}
    assert stats.verbatim_words == 6 and stats.near_verbatim_words == 9
    assert stats.word_coverage == pytest.approx(15 / 20)
    assert stats.sentence_ratio == 1.0
    assert stats.excluded["short_sentences"] == 4
    assert stats.level is Level.HIGH


def test_ties_go_to_the_smaller_source_id() -> None:
    check = make_doc("Q", [[f"a{j}" for j in range(10)]])
    matches = [_m(0, "S9", 0.9, range(10)), _m(0, "S1", 0.9, range(10))]
    stats = score(check, matches, [], (), BODY, SETTINGS)
    assert [s.source_id for s in stats.sources] == ["S1"]


def test_common_sentences_are_listed_but_not_counted() -> None:
    check = make_doc("Q", [[f"a{j}" for j in range(10)], [f"b{j}" for j in range(10)]])
    matches = [_m(0, "S1", 1.0, range(10)), _m(1, "S1", 1.0, range(10))]
    stats = score(check, matches, merge_passages(matches, SETTINGS.align), {0}, BODY, SETTINGS)
    assert stats.matched_words == 10 and stats.eligible_words == 20  # still in the denominator
    assert stats.common_sentences == (0,)
    assert stats.excluded["common_sentences"] == 10
    assert stats.sources[0].passages == 1


@pytest.mark.parametrize("seed", range(200))
def test_per_source_shares_add_up_to_the_total(seed: int) -> None:
    rng = random.Random(seed)
    lengths = [rng.randrange(3, 20) for _ in range(rng.randrange(1, 15))]
    check = make_doc("Q", [[f"x{i}_{j}" for j in range(n)] for i, n in enumerate(lengths)])
    matches = []
    for _ in range(rng.randrange(0, 30)):
        q = rng.randrange(len(lengths))
        n = lengths[q]
        offsets = tuple(sorted(rng.sample(range(n), rng.randrange(1, n + 1))))
        sim = rng.choice([0.7, 0.8, 0.9, 1.0])
        matches.append(_m(q, f"S{rng.randrange(5)}", sim, offsets))
    stats = score(check, matches, merge_passages(matches, SETTINGS.align), (), BODY, SETTINGS)
    assert sum(s.words for s in stats.sources) == stats.matched_words
    assert sum(s.coverage for s in stats.sources) == pytest.approx(stats.word_coverage)
    assert stats.verbatim_words + stats.near_verbatim_words == stats.matched_words
    assert stats.matched_words <= stats.eligible_words


def test_levels_at_the_boundaries() -> None:
    assert level(0.0199, SETTINGS) is Level.LOW
    assert level(0.02, SETTINGS) is Level.MEDIUM
    assert level(0.15, SETTINGS) is Level.MEDIUM
    assert level(0.1501, SETTINGS) is Level.HIGH
    assert ScoringSettings().level_low_below == 0.02


def test_empty_document_scores_zero() -> None:
    stats = score(make_doc("Q", ["a b c"]), [], [], (), BODY, SETTINGS)
    assert (stats.word_coverage, stats.sentence_ratio, stats.level) == (0.0, 0.0, Level.LOW)


@pytest.mark.parametrize(("code", "toc", "flag"), [(30, 10, False), (30, 11, True), (0, 0, False)])
def test_excluded_ratio_per_zone_and_high_exclusion(code: int, toc: int, flag: bool) -> None:
    body = make_doc("Q", [[f"a{j}" for j in range(60)]])
    by_zone = dict.fromkeys(Zone, 0) | {Zone.BODY: 60, Zone.CODE: code, Zone.TOC: toc}
    stats = replace(body.stats, tokens=60 + code + toc, tokens_by_zone=by_zone)
    check = replace(body, stats=stats)
    result = score(check, [], [], (), BODY, SETTINGS)
    expected = {z: n / (60 + code + toc) for z, n in (("code", code), ("toc", toc)) if n}
    assert result.excluded_ratio == pytest.approx(expected)
    assert result.high_exclusion is flag  # threshold 0.40: 40/100 is not above it, 41/101 is
