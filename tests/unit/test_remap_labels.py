"""Moving label token positions across a re-extraction that joins split syllables."""

from __future__ import annotations

import pytest

from eval.pair_labels import CHEP, PairLabel, Side
from eval.remap_labels import Spans, move, remap

# "hệ th ống này" before, "hệ thống này" after: tokens 1 and 2 join into token 1.
OLD = Spans.of(["hệ", "th", "ống", "này"], [[0], [1], [2], [3]])
NEW = Spans.of(["hệ", "thống", "này"], [[0], [1], [2]])


@pytest.mark.parametrize(
    ("first", "last", "expected"),
    [
        ((0), (0), (0, 0)),
        ((1), (3), (1, 2)),  # starts on the first piece, ends after the joined word
        ((0), (3), (0, 2)),
        ((3), (3), (2, 2)),  # after the join: shifted by one
    ],
)
def test_sides_move_to_the_same_characters(
    first: int, last: int, expected: tuple[int, int]
) -> None:
    moved = move(OLD, NEW, first, last)
    assert moved == expected
    assert NEW.text(*expected) == OLD.text(first, last)


@pytest.mark.parametrize(
    ("first", "last", "reason"),
    [
        (2, 3, "start_inside_joined_word"),  # "ống này": starts inside "thống"
        (0, 1, "end_inside_joined_word"),  # "hệ th": ends inside "thống"
        (0, 9, "position_out_of_range"),
    ],
)
def test_sides_inside_a_joined_word_are_not_guessed(first: int, last: int, reason: str) -> None:
    assert move(OLD, NEW, first, last) == reason


def test_unchanged_document_maps_every_token_to_itself() -> None:
    words = ["một", "hai", "ba", "bốn"]
    spans = Spans.of(words, [[i] for i in range(len(words))])
    for p in range(len(words)):
        for q in range(p, len(words)):
            assert move(spans, spans, p, q) == (p, q)


def test_a_word_with_two_tokens_keeps_its_rank() -> None:
    """``và/hoặc`` gives two tokens from one word: the second stays the second."""
    old = Spans.of(["và/hoặc", "c", "ần"], [[0], [0], [1], [2]])
    new = Spans.of(["và/hoặc", "cần"], [[0], [0], [1]])
    assert move(old, new, 1, 3) == (1, 2)
    assert move(old, new, 0, 0) == (0, 0)


def test_a_token_over_two_words_moves_whole() -> None:
    """A word broken by a line-end hyphen is one token with two source words."""
    old = Spans.of(["infor-", "mation", "c", "ần"], [[0, 1], [2], [3]])
    new = Spans.of(["infor-", "mation", "cần"], [[0, 1], [2]])
    assert move(old, new, 0, 2) == (0, 1)
    assert new.text(0, 1) == old.text(0, 2) == "infor-mationcần"


def test_remap_lists_unmapped_rows_and_counts_moves() -> None:
    old, new = {"S01": OLD, "S02": OLD}, {"S01": NEW, "S02": NEW}
    good = PairLabel(Side("S01", 0, 1, 3), Side("S02", 0, 0, 0), CHEP, "P1")
    bad = PairLabel(Side("S01", 0, 2, 3), Side("S02", 0, 0, 0), CHEP, "P2")
    out = remap([good, bad], [], old, new)
    assert [(r.a.first, r.a.last, r.b.first, r.b.last) for r in out.labels] == [(1, 2, 0, 0)]
    assert [(u.row, u.passage, u.side, u.reason) for u in out.unmapped] == [
        (1, "P2", "a", "start_inside_joined_word")
    ]
    assert out.sides == 4 and out.moved == 1 and out.moved_by_doc == {"S01": 1}
