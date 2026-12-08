"""Anchors, LCS similarity, labels, passages (engine/align.py, ARCHITECTURE.md §4.3)."""

from __future__ import annotations

import random

import pytest

from plagcheck.engine.align import (
    align_candidate,
    anchor_pairs,
    label,
    matched_offsets,
    merge_passages,
    score_pair,
    similarity,
    source_offsets,
)
from plagcheck.engine.models import Match, MatchLabel
from plagcheck.engine.normalize import clean_word, token_text
from plagcheck.engine.retrieval import InMemoryRetriever
from tests.fixtures.indexed import SETTINGS, make_doc

AS = SETTINGS.align
MINUS = chr(0x2212)  # as printed in ARCHITECTURE §4.3
VOCAB = [f"w{i}" for i in range(3000)]


def _tokens(text: str) -> list[str]:
    out = (token_text(clean_word(w)) for w in text.split())
    return [t for t in out if t]


# ARCHITECTURE §4.3 table. Our tokenization gives 0.69 for the second pair (the table says 0.59:
# it was computed with other tokens); both are under 0.70, so the outcome is the same.
EXAMPLES = [
    (
        "Dưới đây là một số hình ảnh về các giao diện chức năng chính của hệ thống",
        "dưới đây là một số thiết kế sơ lược về giao diện của một vài chức năng trong hệ thống",
        0.65,
        None,
    ),
    (
        "Chương 2: Giới thiệu các cơ sở lý thuyết và công nghệ nền tảng…",
        "chương 2: cơ sở lý thuyết: giới thiệu ngắn gọn các công nghệ nền tảng…",
        0.69,
        None,
    ),
    (
        "Giá trị cosine nằm trong khoảng từ " + MINUS + "1 đến 1",
        "giá trị của cosine similarity nằm trong khoảng từ -1 đến 1",
        0.91,
        MatchLabel.VERBATIM,
    ),
    (
        "Hệ thống sử dụng thuật toán winnowing để phát hiện các đoạn văn bản bị sao chép",
        "Hệ thống dùng thuật toán winnowing nhằm phát hiện những đoạn văn bản sao chép",
        0.75,
        MatchLabel.NEAR_VERBATIM,
    ),
]


@pytest.mark.parametrize(("check", "source", "sim", "kind"), EXAMPLES)
def test_architecture_examples(check: str, source: str, sim: float, kind: MatchLabel) -> None:
    score = similarity(_tokens(check), _tokens(source))
    assert score == pytest.approx(sim, abs=0.01)
    assert label(score, AS) is kind


def test_matched_offsets_follow_the_lcs() -> None:
    a = ["hệ", "thống", "sử", "dụng", "thuật", "toán"]
    b = ["hệ", "thống", "dùng", "thuật", "toán"]
    assert matched_offsets(a, b) == (0, 1, 4, 5)
    assert matched_offsets(a, a) == tuple(range(len(a)))


def _sentences(rng: random.Random, n: int, length: int = 14) -> list[list[str]]:
    return [[rng.choice(VOCAB) for _ in range(length)] for _ in range(n)]


def _align(check_sents: list[list[str]], source_sents: list[list[str]]) -> list[Match]:
    check, source = make_doc("Q", check_sents), make_doc("S", source_sents)
    (candidate,) = InMemoryRetriever([source], SETTINGS.retrieval).candidates(check.fingerprints)
    return align_candidate(check, source, candidate, AS)


def test_neighbours_find_an_edited_sentence_next_to_a_copied_one() -> None:
    rng = random.Random(1)
    src = _sentences(rng, 10)
    edited = list(src[5])
    for i in (1, 4, 7, 10):  # 4 of 14 tokens replaced: no 5-token shingle in common
        edited[i] = f"new{i}"
    check = [*_sentences(rng, 3), src[4], edited, *_sentences(rng, 3)]
    matches = _align(check, src)
    assert [(m.check_sentence, m.source_sentence) for m in matches] == [(3, 4), (4, 5)]
    assert matches[0].label is MatchLabel.VERBATIM and matches[0].sim == 1.0
    assert matches[1].label is MatchLabel.NEAR_VERBATIM
    assert matches[1].matched == tuple(i for i in range(14) if i not in (1, 4, 7, 10))


def test_a_heading_glued_onto_a_copied_sentence_is_matched_by_a_window() -> None:
    rng = random.Random(4)
    src = _sentences(rng, 6, length=24)  # long enough to share 3 fingerprints
    heading = [rng.choice(VOCAB) for _ in range(26)]
    check = [*_sentences(rng, 2), heading + src[3], *_sentences(rng, 2)]  # 50 tokens
    assert similarity(check[2], src[3]) < AS.sim_near_verbatim  # whole sentences: 0.65
    (m,) = _align(check, src)
    assert (m.check_sentence, m.source_sentence, m.sim) == (2, 3, 1.0)
    assert m.matched == tuple(range(26, 50))  # the heading is neither highlighted nor counted


def test_a_short_check_sentence_inside_a_long_source_sentence() -> None:
    rng = random.Random(5)
    src = _sentences(rng, 6)
    copied = [rng.choice(VOCAB) for _ in range(30)]
    src[2] = [rng.choice(VOCAB) for _ in range(24)] + copied + [rng.choice(VOCAB) for _ in range(6)]
    check = [*_sentences(rng, 2), copied, *_sentences(rng, 2)]
    assert similarity(copied, src[2]) < AS.sim_near_verbatim  # whole sentences: 0.67
    (m,) = _align(check, src)
    assert (m.check_sentence, m.source_sentence, m.sim) == (2, 2, 1.0)
    assert m.matched == tuple(range(30))


def test_source_words_are_highlighted_only_inside_the_scored_window() -> None:
    # Report bug: the source side was re-aligned over the whole sentence, so a word repeated at
    # its start ("đảm bảo") took the highlight from the copy inside the window.
    rng = random.Random(7)
    copied = [rng.choice(VOCAB) for _ in range(24)]  # long enough to share 3 fingerprints
    src = _sentences(rng, 6)
    src[2] = [*copied[:2], *(rng.choice(VOCAB) for _ in range(24)), *copied, "tail"]
    check = [*_sentences(rng, 2), copied, *_sentences(rng, 2)]
    assert similarity(copied, src[2]) < AS.sim_near_verbatim  # only the window reaches it
    (m,) = _align(check, src)
    assert m.source_span == (26, 50) and m.sim == 1.0
    assert source_offsets(m, check[2], src[2]) == tuple(range(26, 50))
    whole = Match(m.check_sentence, "S", 2, m.sim, m.label, m.matched)  # no span: whole sentence
    assert source_offsets(whole, check[2], src[2])[:2] == (0, 1)


def test_windows_need_a_shared_fingerprint_a_long_enough_short_side_and_ordered_tokens() -> None:
    rng = random.Random(6)
    copied = [rng.choice(VOCAB) for _ in range(AS.window_min_tokens)]
    long = [rng.choice(VOCAB) for _ in range(20)] + copied + [rng.choice(VOCAB) for _ in range(20)]
    assert score_pair(long, copied, AS) is None  # no shared fingerprint: no window
    assert score_pair(long, copied, AS, [(5, 0)]) is None  # the fingerprint is elsewhere
    scored = score_pair(long, copied, AS, [(22, 2)])
    assert scored is not None and scored.sim == 1.0
    assert scored.check_span == (20, 32) and scored.source_span == (0, len(copied))
    short = copied[:-1]  # one token under window_min_tokens
    assert score_pair([*long[:20], *short, *long[32:]], short, AS, [(22, 2)]) is None
    scattered = []
    for t in copied:  # the copied tokens in order, three unrelated tokens between each
        scattered += [t, *(rng.choice(VOCAB) for _ in range(3))]
    assert score_pair(scattered, copied, AS, [(0, 0)]) is None
    near = copied[:]
    near[4] = "x"
    scored = score_pair(near, copied, AS)  # similar lengths: the whole sentences are compared
    assert (
        scored is not None and scored.check_span == (0, 12) and scored.sim == pytest.approx(11 / 12)
    )


def test_short_check_sentences_are_not_scored() -> None:
    rng = random.Random(2)
    src = _sentences(rng, 6, length=7)  # 7 < min_sentence_tokens (8)
    assert _align(src, src) == []


def test_anchor_pairs_stay_inside_both_documents() -> None:
    rng = random.Random(3)
    check, source = make_doc("Q", _sentences(rng, 3)), make_doc("S", _sentences(rng, 4))
    pairs = anchor_pairs(check, source, [(0, 0)], 2)
    assert pairs == {(a, b) for a in range(3) for b in range(3)}


def _m(q: int, s: int, source: str = "S") -> Match:
    return Match(q, source, s, 1.0, MatchLabel.VERBATIM, (0,))


def test_merge_passages() -> None:
    matches = [_m(1, 10), _m(2, 11), _m(4, 13), _m(8, 14), _m(9, 30), _m(2, 5, "T")]
    passages = merge_passages(matches, AS)
    shape = [(p.source_id, [m.check_sentence for m in p.matches]) for p in passages]
    # 2 -> 4 skips one check sentence and one source sentence: merged (gap <= 1).
    assert shape == [("S", [1, 2, 4]), ("T", [2]), ("S", [8]), ("S", [9])]
