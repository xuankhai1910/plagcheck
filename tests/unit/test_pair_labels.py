"""Owner labels per sentence pair (eval/pair_labels.py) and their conversion from passages."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.cross_check import (
    PLAIN,
    LabelPassage,
    Pair,
    StalePassagesError,
    label_passages,
    labels_from_passages,
    read_passage_labels,
)
from eval.pair_labels import CHEP, KHUON, PairLabel, PairLabels, Side, read_labels, write_labels
from plagcheck.engine.models import Match, MatchLabel
from tests.fixtures.indexed import make_doc

# Invented sentences: distinct vocabulary, never sample text.
A_TEXT = [
    "đàn cò trắng bay qua cánh đồng lúa chín vàng buổi chiều .",
    "mục 3 1 2 lựa chọn giống cây",
    "nông dân gieo hạt giống mới vào luống đất vừa cày xong .",
    "trời nắng hanh khô suốt tuần nên ruộng cần tưới thêm nước .",
]
B_TEXT = [
    "thuyền chài neo sát bến chờ con nước lên lúc rạng sáng .",
    "đàn cò trắng bay qua cánh đồng lúa chín vàng buổi chiều .",
    "mục 3 1 2 lựa chọn giống cây",
    "nông dân gieo hạt giống mới vào luống đất vừa cày xong .",
]
DOCS = {"S01": make_doc("S01", A_TEXT), "S02": make_doc("S02", B_TEXT)}


def _pair(check: str, i: int, source: str, j: int) -> Pair:
    return Pair(check, Match(i, source, j, 1.0, MatchLabel.VERBATIM, (0,)), PLAIN, 0, 1, 8)


def test_lookup_is_unordered_and_survives_resegmentation(tmp_path: Path) -> None:
    a, b = DOCS["S01"].sentences, DOCS["S02"].sentences
    rows = [
        PairLabel(Side.of("S01", 0, a[0]), Side.of("S02", 1, b[1]), CHEP, "D001"),
        PairLabel(Side.of("S01", 1, a[1]), Side.of("S02", 2, b[2]), KHUON, "D002"),
    ]
    path = tmp_path / "labels.tsv"
    write_labels(path, rows, "m9.9")
    labels = read_labels(path)
    assert labels.version == "m9.9" and labels.rows == tuple(rows)
    assert labels.label_of("S01", a[0], "S02", b[1]) == CHEP
    assert labels.label_of("S02", b[2], "S01", a[1]) == KHUON  # other direction
    assert labels.label_of("S01", a[2], "S02", b[3]) is None  # not labelled
    assert labels.label_of("S01", a[0], "S02", b[2]) is None  # one side only
    # segmentation glues the heading onto the next sentence: positions are unchanged, so the
    # merged sentence still finds a label; the side it overlaps most wins
    glued = make_doc("S01", [A_TEXT[0], A_TEXT[1] + " " + A_TEXT[2], A_TEXT[3]]).sentences
    assert labels.label_of("S01", glued[1], "S02", b[2]) == KHUON
    assert "đàn cò" not in path.read_text(encoding="utf-8")  # ids and positions only


def test_bad_label_is_rejected() -> None:
    side = Side("S01", 0, 0, 3)
    with pytest.raises(ValueError):
        PairLabel(side, side, "maybe", "D001")
    assert len(PairLabels([], "m0")) == 0


def test_passage_labels_move_onto_every_sentence_pair() -> None:
    found = label_passages([_pair("S01", 0, "S02", 1), _pair("S01", 2, "S02", 3)])
    assert [p.links for p in found] == [((0, 1), (2, 3))]
    text = (
        "# x\n\n## D001 · S01 tr. 1 ↔ S02 tr. 1 · 2 câu · câu thường 2\n\n"
        "nhãn (chep / khuon): chep\n\n**S01:**\n\n- …\n"
    )
    labelled = read_passage_labels(text)
    assert labelled == [("D001", "S01", "S02", 2, CHEP)]
    rows = labels_from_passages(found, labelled, DOCS)
    assert [(r.a.sentence, r.b.sentence, r.label) for r in rows] == [(0, 1, CHEP), (2, 3, CHEP)]
    assert rows[0].a.first == DOCS["S01"].sentences[0].positions[0]


@pytest.mark.parametrize(
    "labelled",
    [
        [],  # count differs
        [("D001", "S01", "S03", 2, CHEP)],  # another pair of samples
        [("D001", "S01", "S02", 3, CHEP)],  # size differs
        [("D001", "S01", "S02", 2, "")],  # not labelled
    ],
)
def test_stale_or_unlabelled_passages_are_refused(
    labelled: list[tuple[str, str, str, int, str]],
) -> None:
    found = [LabelPassage("S01", "S02", ((0, 1), (2, 3)))]
    with pytest.raises(StalePassagesError):
        labels_from_passages(found, labelled, DOCS)


def test_empty_cell_keeps_pair_labels_of_a_mixed_passage() -> None:
    found = [LabelPassage("S01", "S02", ((0, 1), (2, 3)))]
    a, b = DOCS["S01"].sentences, DOCS["S02"].sentences
    mixed = PairLabels(
        [
            PairLabel(Side.of("S01", 0, a[0]), Side.of("S02", 1, b[1]), CHEP, "D1"),
            PairLabel(Side.of("S01", 2, a[2]), Side.of("S02", 3, b[3]), KHUON, "D2"),
        ],
        "m",
    )
    assert labels_from_passages(found, [("D001", "S01", "S02", 2, "")], DOCS, mixed) == []
    half = PairLabels(mixed.rows[:1], "m")
    with pytest.raises(StalePassagesError):
        labels_from_passages(found, [("D001", "S01", "S02", 2, "")], DOCS, half)
