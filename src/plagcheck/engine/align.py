"""Anchor pairs with +-N neighbour sentences, LCS similarity (rapidfuzz Indel), passage merging
(ARCHITECTURE.md §4.3).

Every shared fingerprint gives an anchor: the sentence holding its position in the check
document and in the source. Pairs ``(check + a, source + b)`` for ``a, b`` in ``-N..N`` around
each anchor are scored, so a sentence edited too much to share a fingerprint is still found next
to a copied one. Score: ``2 * LCS / (|a| + |b|)`` over the token sequences. Each check sentence
keeps its best source sentence per document (ties: the earlier source sentence).

Windows: when one sentence is much longer than the other (``window_length_ratio``), a heading or
a line without final punctuation was probably glued onto a copied sentence on one side. The
longer sentence is then also scored by its best window of the shorter one's length (+-
``window_slack_tokens``), and only the window's LCS tokens are matched (highlighted, counted).
With ``window_needs_fingerprint`` a window must hold the start of a fingerprint shared by the
two sentences: a copied run of >= 12 tokens always has one, scattered common syllables do not.
Still one match per check sentence and source document: a long check sentence holding two copied
source sentences gets one of them.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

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


def source_offsets(
    match: Match, check_tokens: Sequence[str], source_tokens: Sequence[str]
) -> tuple[int, ...]:
    """Offsets of the source sentence's tokens matched by ``match.matched``, looked up only inside
    ``match.source_span``: outside a scored window, a repeated word ("đảm bảo" at the start of a
    long source sentence) must not take the highlight."""
    start, end = match.source_span or (0, len(source_tokens))
    matched = [check_tokens[k] for k in match.matched]
    return tuple(start + o for o in matched_offsets(source_tokens[start:end], matched))


@dataclass(frozen=True, slots=True)
class Scored:
    """Similarity of two sentences, over the spans ``[start, end)`` of each that were compared."""

    sim: float
    check_span: tuple[int, int]
    source_span: tuple[int, int]


def _best_window(
    short: Sequence[str], long: Sequence[str], sizes: range, seeds: Sequence[int] | None
) -> tuple[float, int, int]:
    """(sim, start, end) of the window of ``long`` most similar to ``short``, among windows
    holding one of the ``seeds`` offsets (any window when None); ties: the shorter window, then
    the earlier one. (-1, 0, 0) when no window qualifies."""
    best = (-1.0, 0, 0)
    for size in sizes:
        for start in range(len(long) - size + 1):
            if seeds is not None and not any(start <= o < start + size for o in seeds):
                continue
            sim = similarity(short, long[start : start + size])
            if sim > best[0]:
                best = (sim, start, start + size)
    return best


def score_pair(
    q: Sequence[str],
    s: Sequence[str],
    settings: AlignSettings,
    seeds: Sequence[tuple[int, int]] = (),
) -> Scored | None:
    """Best of the whole-sentence score and, when one side is much longer, the score of its best
    window; None when neither can reach ``sim_near_verbatim``. ``seeds``: (q offset, s offset) of
    the fingerprints the two sentences share."""
    floor = settings.sim_near_verbatim
    short, long = sorted((len(q), len(s)))
    whole_possible = 2 * short / (short + long) >= floor
    windows = long >= settings.window_length_ratio * short and short >= settings.window_min_tokens
    if settings.window_needs_fingerprint and not seeds:
        windows = False
    if not whole_possible and not windows:
        return None  # lengths alone keep the score under the floor
    sim = similarity(q, s)
    best = Scored(sim, (0, len(q)), (0, len(s)))
    if windows:
        lcs = sim * (len(q) + len(s)) / 2
        smallest = max(1, short - settings.window_slack_tokens)
        if 2 * lcs / (short + smallest) >= floor:  # an upper bound of every window's score
            sizes = range(smallest, min(long, short + settings.window_slack_tokens) + 1)
            need = settings.window_needs_fingerprint
            if len(q) >= len(s):
                w_sim, start, end = _best_window(
                    s, q, sizes, [a for a, _ in seeds] if need else None
                )
                window = Scored(w_sim, (start, end), (0, len(s)))
            else:
                w_sim, start, end = _best_window(
                    q, s, sizes, [b for _, b in seeds] if need else None
                )
                window = Scored(w_sim, (0, len(q)), (start, end))
            if w_sim > sim:
                best = window
    return best if best.sim >= floor else None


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


def fingerprint_offsets(
    check: IndexedDocument, source: IndexedDocument, pairs: Iterable[tuple[int, int]]
) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """Shared fingerprints per sentence pair: (check offset, source offset) in the sentences."""
    out: defaultdict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for q, s in pairs:
        qi, si = check.sentence_at[q], source.sentence_at[s]
        qo = check.sentences[qi].positions.index(q)
        so = source.sentences[si].positions.index(s)
        out[(qi, si)].append((qo, so))
    return out


def align_candidate(
    check: IndexedDocument,
    source: IndexedDocument,
    candidate: Candidate,
    settings: AlignSettings,
) -> list[Match]:
    """Matches of ``check`` with one candidate document, in check sentence order."""
    best: dict[int, tuple[Scored, int]] = {}
    seeds = fingerprint_offsets(check, source, candidate.pairs)
    for qi, si in anchor_pairs(check, source, candidate.pairs, settings.anchor_neighbors):
        q = check.sentences[qi].tokens
        if len(q) < settings.min_sentence_tokens:
            continue
        scored = score_pair(q, source.sentences[si].tokens, settings, seeds.get((qi, si), ()))
        if scored is None:
            continue
        current = best.get(qi)
        if current is None or (scored.sim, -si) > (current[0].sim, -current[1]):
            best[qi] = (scored, si)
    matches = []
    for qi in sorted(best):
        scored, si = best[qi]
        kind = label(scored.sim, settings)
        assert kind is not None
        (qa, qb), (sa, sb) = scored.check_span, scored.source_span
        q, s = check.sentences[qi].tokens, source.sentences[si].tokens
        offsets = tuple(qa + k for k in matched_offsets(q[qa:qb], s[sa:sb]))
        matches.append(Match(qi, source.doc_id, si, scored.sim, kind, offsets, (sa, sb)))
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
