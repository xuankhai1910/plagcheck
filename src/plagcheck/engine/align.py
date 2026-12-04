"""Anchor pairs with +-N neighbour sentences, LCS similarity (rapidfuzz Indel), passage merging
(ARCHITECTURE.md §4.3).

Every shared fingerprint gives an anchor: the sentence holding its position in the check
document and in the source. Pairs ``(check + a, source + b)`` for ``a, b`` in ``-N..N`` around
each anchor are scored, so a sentence edited too much to share a fingerprint is still found next
to a copied one. Score: ``2 * LCS / (|a| + |b|)`` over the token sequences. Each check sentence
keeps its best source sentence per document (ties: the earlier source sentence).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from rapidfuzz.distance import Indel

from plagcheck.config import AlignSettings
from plagcheck.engine.models import IndexedDocument, Match, MatchLabel, Passage
from plagcheck.engine.retrieval import Candidate


def similarity(a: Sequence[str], b: Sequence[str]) -> float:
    """``2 * LCS(a, b) / (|a| + |b|)`` on token sequences."""
    return float(Indel.normalized_similarity(a, b))


def matched_offsets(a: Sequence[str], b: Sequence[str]) -> tuple[int, ...]:
    """Offsets of ``a``'s tokens in one longest common subsequence of ``a`` and ``b``."""
    offsets: list[int] = []
    for op in Indel.opcodes(a, b):
        if op.tag == "equal":
            offsets.extend(range(op.src_start, op.src_end))
    return tuple(offsets)


def label(sim: float, settings: AlignSettings) -> MatchLabel | None:
    if sim >= settings.sim_verbatim:
        return MatchLabel.VERBATIM
    if sim >= settings.sim_near_verbatim:
        return MatchLabel.NEAR_VERBATIM
    return None


def anchor_pairs(
    check: IndexedDocument, source: IndexedDocument, pairs: Iterable[tuple[int, int]], n: int
) -> set[tuple[int, int]]:
    """Sentence pairs to score: anchors and their neighbours within ``n`` sentences."""
    anchors = {(check.sentence_at[q], source.sentence_at[s]) for q, s in pairs}
    last_q, last_s = len(check.sentences) - 1, len(source.sentences) - 1
    out: set[tuple[int, int]] = set()
    for qi, si in anchors:
        for a in range(max(0, qi - n), min(last_q, qi + n) + 1):
            for b in range(max(0, si - n), min(last_s, si + n) + 1):
                out.add((a, b))
    return out


def align_candidate(
    check: IndexedDocument,
    source: IndexedDocument,
    candidate: Candidate,
    settings: AlignSettings,
) -> list[Match]:
    """Matches of ``check`` with one candidate document, in check sentence order."""
    best: dict[int, tuple[float, int]] = {}
    floor = settings.sim_near_verbatim
    for qi, si in anchor_pairs(check, source, candidate.pairs, settings.anchor_neighbors):
        q = check.sentences[qi].tokens
        if len(q) < settings.min_sentence_tokens:
            continue
        s = source.sentences[si].tokens
        if 2 * min(len(q), len(s)) / (len(q) + len(s)) < floor:
            continue  # lengths alone keep the score under the floor
        sim = similarity(q, s)
        if sim < floor:
            continue
        current = best.get(qi)
        if current is None or (sim, -si) > (current[0], -current[1]):
            best[qi] = (sim, si)
    matches = []
    for qi in sorted(best):
        sim, si = best[qi]
        kind = label(sim, settings)
        assert kind is not None
        offsets = matched_offsets(check.sentences[qi].tokens, source.sentences[si].tokens)
        matches.append(Match(qi, source.doc_id, si, sim, kind, offsets))
    return matches


def merge_passages(matches: Iterable[Match], settings: AlignSettings) -> list[Passage]:
    """Group matches into passages: per source, consecutive check sentences (at most
    ``merge_max_gap_sentences`` between them) matching source sentences that follow each other
    with at most the same gap. Sorted by first check sentence, then source id."""
    step = 1 + settings.merge_max_gap_sentences
    by_source: defaultdict[str, list[Match]] = defaultdict(list)
    for m in matches:
        by_source[m.source_id].append(m)
    passages: list[Passage] = []
    for source_id, group in by_source.items():
        group.sort(key=lambda m: m.check_sentence)
        current: list[Match] = []
        for m in group:
            if current:
                prev = current[-1]
                dq = m.check_sentence - prev.check_sentence
                ds = m.source_sentence - prev.source_sentence
                if not (0 < dq <= step and 0 < ds <= step):
                    passages.append(Passage(source_id, tuple(current)))
                    current = []
            current.append(m)
        if current:
            passages.append(Passage(source_id, tuple(current)))
    passages.sort(key=lambda p: (p.matches[0].check_sentence, p.source_id))
    return passages
