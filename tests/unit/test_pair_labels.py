"""Owner labels per sentence pair (eval/pair_labels.py) and their conversion from passages."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.cross_check import (
    HEADING,
    PLAIN,
    ConflictingLabelsError,
    LabelPassage,
    Pair,
    Run,
    StalePassagesError,
    drafts_from,
    label_disagreements,
    label_passages,
    labels_from_passages,
    passage_draft,
    read_passage_labels,
    render_by_label,
    render_passages,
    review_order,
)
from eval.pair_labels import (
    CHEP,
    KHUON,
    Draft,
    Drafts,
    PairLabel,
    PairLabels,
    Side,
    merge_drafts,
    read_drafts,
    read_labels,
    write_drafts,
    write_labels,
)
from plagcheck.config import Settings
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


def test_passages_are_matched_by_id_in_any_order() -> None:
    found = [
        LabelPassage("S01", "S02", ((0, 1), (2, 3))),
        LabelPassage("S02", "S01", ((1, 0),)),
    ]
    labelled = [("D002", "S02", "S01", 1, CHEP), ("D001", "S01", "S02", 2, CHEP)]
    rows = labels_from_passages(found, labelled, DOCS)
    assert [(r.passage, r.label) for r in rows] == [("D001", CHEP), ("D001", CHEP), ("D002", CHEP)]
    with pytest.raises(StalePassagesError):  # an id twice
        labels_from_passages(found, [labelled[1], labelled[1]], DOCS)


def test_opposite_labels_on_one_sentence_pair_are_refused() -> None:
    """The two directions of a pair of samples are two passages: a sentence pair in both must
    not get chep from one and khuon from the other (the lookup would pick one by file order)."""
    found = [
        LabelPassage("S01", "S02", ((0, 1), (2, 3))),
        LabelPassage("S02", "S01", ((1, 0),)),  # the pair (S01 0, S02 1) again
    ]
    labelled = [("D001", "S01", "S02", 2, CHEP), ("D002", "S02", "S01", 1, KHUON)]
    with pytest.raises(ConflictingLabelsError, match="D001, D002"):
        labels_from_passages(found, labelled, DOCS)


def test_keep_existing_labels_only_new_pairs_and_lists_disagreements() -> None:
    """A filled cell over a pair that already has the opposite label: the old label stays, no
    ConflictingLabelsError, and the pair is listed with both labels."""
    found = [
        LabelPassage("S01", "S02", ((0, 1), (2, 3))),
        LabelPassage("S02", "S01", ((1, 0),)),  # the pair (S01 0, S02 1) again
    ]
    a, b = DOCS["S01"].sentences, DOCS["S02"].sentences
    old = PairLabels([PairLabel(Side.of("S01", 0, a[0]), Side.of("S02", 1, b[1]), KHUON, "X")], "m")
    labelled = [("D001", "S01", "S02", 2, CHEP), ("D002", "S02", "S01", 1, KHUON)]
    rows = labels_from_passages(found, labelled, DOCS, old, keep_existing=True)
    assert [(r.a.sentence, r.b.sentence, r.label) for r in rows] == [(2, 3, CHEP)]
    with pytest.raises(ConflictingLabelsError):  # the default refuses the same file
        labels_from_passages(found, labelled, DOCS, old)
    disagree = label_disagreements(found, labelled, DOCS, old)
    assert list(disagree.values()) == [{("", KHUON), ("D001", CHEP), ("D002", KHUON)}]
    agreeing = [("D001", "S01", "S02", 2, KHUON), ("D002", "S02", "S01", 1, KHUON)]
    assert label_disagreements(found, agreeing, DOCS, old) == {}


def test_drafts_round_trip_and_never_count_as_labels(tmp_path: Path) -> None:
    found = [LabelPassage("S01", "S02", ((0, 1), (2, 3))), LabelPassage("S01", "S02", ((1, 2),))]
    text = "# nháp\nD001\tchep\tthap\tĐoạn hai câu giống hệt.\nD002\tkhuon\tcao\tTiêu đề mục.\n"
    rows = drafts_from(text, found, DOCS)
    assert [(r.passage, r.proposal, r.confidence) for r in rows] == [
        ("D001", CHEP, "thap"), ("D001", CHEP, "thap"), ("D002", KHUON, "cao"),
    ]  # fmt: skip
    path = tmp_path / "drafts.tsv"
    write_drafts(path, rows, "m9.9")
    drafts = read_drafts(path)
    assert drafts.version == "m9.9" and drafts.rows == tuple(rows)
    assert "đàn cò" not in path.read_text(encoding="utf-8")
    first = passage_draft(found[0], DOCS, drafts)
    assert first is not None and (first.proposal, first.confidence) == (CHEP, "thap")
    assert passage_draft(LabelPassage("S01", "S02", ((3, 0),)), DOCS, drafts) is None
    with pytest.raises(StalePassagesError):
        drafts_from("D009\tchep\tcao\tx\n", found, DOCS)
    with pytest.raises(ValueError):
        Draft(rows[0].a, rows[0].b, CHEP, "chac", "x", "D001")  # unknown confidence
    newer = [Draft(rows[2].a, rows[2].b, CHEP, "vua", "Đổi ý.", "D002")]
    merged = merge_drafts(drafts, newer)
    assert len(merged) == 3 and merged[0].proposal == CHEP


def test_empty_cells_come_first_least_sure_first() -> None:
    side = Side("S01", 0, 0, 3)
    sure = Draft(side, side, KHUON, "cao", "x", "D1")
    unsure = Draft(side, side, CHEP, "thap", "y", "D2")
    known = ["", CHEP, "", "", ""]
    assert review_order(known, [sure, None, unsure, None, sure]) == [3, 2, 0, 4, 1]


def test_rendered_drafts_are_not_read_as_labels() -> None:
    pairs = [_pair("S01", 0, "S02", 1), _pair("S01", 2, "S02", 3), _pair("S02", 0, "S01", 3)]
    r = Run(DOCS, {}, pairs, {"index": 0.0, "checks": 0.0})
    found = label_passages(pairs)
    drafts = Drafts(drafts_from("D001\tchep\tvua\tHai câu liền nhau.\n", found, DOCS), "m")
    text = render_passages(r, None, drafts)
    assert "de_xuat: chep · do_chac: vua · ly_do: Hai câu liền nhau." in text
    assert text.index("## D002") < text.index("## D001")  # no draft: least sure, first
    assert [label for *_, label in read_passage_labels(text)] == ["____", "____"]


def test_filters_are_scored_against_owner_labels() -> None:
    """A filter that drops a chep pair loses real copying; one that drops a khuon pair removes a
    false alarm. Counts per label, from the pair labels (not from the filter's own rules)."""
    a, b = DOCS["S01"].sentences, DOCS["S02"].sentences
    copied = _pair("S01", 0, "S02", 1)
    heading = Pair("S01", Match(1, "S02", 2, 1.0, MatchLabel.VERBATIM, (0,)), HEADING, 0, 1, 8)
    labels = PairLabels(
        [
            PairLabel(Side.of("S01", 0, a[0]), Side.of("S02", 1, b[1]), CHEP, "D001"),
            PairLabel(Side.of("S01", 1, a[1]), Side.of("S02", 2, b[2]), KHUON, "D002"),
        ],
        "m",
    )
    r = Run(DOCS, {}, [copied, heading], {})
    rows = {
        line.split(" | ")[0].lstrip("| "): line.split(" | ")[1:4]
        for line in render_by_label(r, labels, Settings(_env_file=None)).splitlines()
        if line.startswith("| ") and not line.startswith("| Bộ lọc")
    }
    assert "1 `chep`, 1 `khuon`, 0 chưa nhãn" in render_by_label(
        r, labels, Settings(_env_file=None)
    )
    assert rows["không lọc"] == ["0", "0", "0"]  # chep, khuon, unlabelled dropped
    assert rows["mục lục + tiêu đề"] == ["0", "1", "0"]
