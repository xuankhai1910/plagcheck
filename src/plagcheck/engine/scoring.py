"""word_coverage, sentence_ratio, per-source shares that sum to the total, alert level
(ARCHITECTURE.md §4.5).

Eligible: matched-zone sentences of at least ``min_sentence_tokens`` tokens. A word (token) of
an eligible sentence is covered when it lies in the LCS of a counted match; it is attributed to
the covering match with the highest similarity (ties: the smaller source id), so the per-source
word counts add up exactly to the covered words. Matches on ``common`` sentences (sentence DF at
or above ``filters.sentence_df_common_min``) and ``boilerplate`` matches (``engine.boilerplate``)
are listed but not counted. Their sentences stay in the denominators.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Sequence

from plagcheck.config import Settings
from plagcheck.engine.models import (
    CheckStats,
    IndexedDocument,
    Level,
    Match,
    MatchLabel,
    Passage,
    SourceShare,
    Zone,
)


def level(coverage: float, settings: Settings) -> Level:
    if coverage < settings.scoring.level_low_below:
        return Level.LOW
    if coverage > settings.scoring.level_high_above:
        return Level.HIGH
    return Level.MEDIUM


def counted(
    matches: Sequence[Match],
    common: Collection[int],
    boilerplate: Collection[tuple[int, str]] = (),
) -> list[Match]:
    """Matches that count toward the scores: not on a common sentence, not boilerplate
    (``(check sentence, source id)`` of ``boilerplate.boilerplate_matches``)."""
    return [
        m
        for m in matches
        if m.check_sentence not in common and (m.check_sentence, m.source_id) not in boilerplate
    ]


def attribution(
    check: IndexedDocument,
    matches: Sequence[Match],
    common: Collection[int],
    settings: Settings,
    boilerplate: Collection[tuple[int, str]] = (),
) -> dict[tuple[int, int], Match]:
    """``(check sentence, token offset) -> match`` of every covered word of an eligible
    sentence: the counted match with the highest similarity (ties: the smaller source id). The
    words to highlight, and the words each source is credited with."""
    minimum = settings.align.min_sentence_tokens
    owner: dict[tuple[int, int], Match] = {}
    for m in sorted(counted(matches, common, boilerplate), key=lambda m: (-m.sim, m.source_id)):
        if len(check.sentences[m.check_sentence].tokens) < minimum:
            continue
        for offset in m.matched:
            owner.setdefault((m.check_sentence, offset), m)
    return owner


def score(
    check: IndexedDocument,
    matches: Sequence[Match],
    passages: Sequence[Passage],
    common: Collection[int],
    matched_zones: Collection[Zone],
    settings: Settings,
    boilerplate: Collection[tuple[int, str]] = (),
) -> CheckStats:
    minimum = settings.align.min_sentence_tokens
    eligible = [i for i, s in enumerate(check.sentences) if len(s.tokens) >= minimum]
    eligible_set = set(eligible)
    eligible_words = sum(len(check.sentences[i].tokens) for i in eligible)

    owner = attribution(check, matches, common, settings, boilerplate)

    words: Counter[str] = Counter()
    sentences: defaultdict[str, set[int]] = defaultdict(set)
    by_label: Counter[MatchLabel] = Counter()
    for (sentence, _), m in owner.items():
        words[m.source_id] += 1
        sentences[m.source_id].add(sentence)
        by_label[m.label] += 1
    passage_count: Counter[str] = Counter()
    for p in passages:
        if counted(p.matches, common, boilerplate):
            passage_count[p.source_id] += 1

    def share(n: int) -> float:
        return n / eligible_words if eligible_words else 0.0

    sources = tuple(
        SourceShare(s, n, share(n), len(sentences[s]), passage_count[s])
        for s, n in sorted(words.items(), key=lambda item: (-item[1], item[0]))
    )
    matched_sentences = len({sentence for sentence, _ in owner})
    common_ids = tuple(sorted(set(common) & eligible_set))
    excluded = {
        z.value: n for z, n in check.stats.tokens_by_zone.items() if z not in matched_zones and n
    }
    excluded["short_sentences"] = sum(
        len(s.tokens) for i, s in enumerate(check.sentences) if i not in eligible_set
    )
    excluded["common_sentences"] = sum(len(check.sentences[i].tokens) for i in common_ids)
    with_counted = {m.check_sentence for m in counted(matches, common, boilerplate)}
    only_boilerplate = {i for i, _ in boilerplate} - with_counted - set(common_ids)
    excluded["boilerplate_sentences"] = sum(
        len(check.sentences[i].tokens) for i in only_boilerplate & eligible_set
    )
    total = check.stats.tokens
    excluded_ratio = {
        z.value: n / total
        for z, n in check.stats.tokens_by_zone.items()
        if z not in matched_zones and n and total
    }
    coverage = share(len(owner))
    return CheckStats(
        eligible_sentences=len(eligible),
        eligible_words=eligible_words,
        matched_sentences=matched_sentences,
        matched_words=len(owner),
        verbatim_words=by_label[MatchLabel.VERBATIM],
        near_verbatim_words=by_label[MatchLabel.NEAR_VERBATIM],
        word_coverage=coverage,
        sentence_ratio=matched_sentences / len(eligible) if eligible else 0.0,
        level=level(coverage, settings),
        sources=sources,
        common_sentences=common_ids,
        excluded=excluded,
        excluded_ratio=excluded_ratio,
        high_exclusion=sum(excluded_ratio.values()) > settings.scoring.high_exclusion_above,
        boilerplate_matches=tuple(sorted(boilerplate)),
    )
