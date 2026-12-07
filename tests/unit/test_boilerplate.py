"""Boilerplate sentences (engine/boilerplate.py, M2 task 13): tags, switches, gap filling."""

from __future__ import annotations

import unicodedata
from pathlib import Path

import pytest

from plagcheck.config import BoilerplateSettings, GapFill, Settings
from plagcheck.engine.boilerplate import Rules, boilerplate_matches, is_boilerplate, tags
from plagcheck.engine.models import Boilerplate, Match, MatchLabel
from plagcheck.engine.pipeline import (
    check_document,
    document_from_dict,
    document_to_dict,
    index_key,
)
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.engine.scoring import score
from tests.fixtures.indexed import SETTINGS, make_doc

RULES = Rules.of(SETTINGS.boilerplate)
B = Boilerplate


def _tags(text: str) -> frozenset[Boilerplate]:
    return tags(text, len(text.split()), RULES)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.2 Phạm vi đề tài . . . . . . . 12", {B.TOC, B.HEADING}),
        ("2.1.3. Phạm vi dự án được ứng dụng", {B.HEADING}),
        ("CHƯƠNG 2 CƠ SỞ LÝ THUYẾT", {B.HEADING}),
        ("Chương 3 Thiết kế hệ thống", {B.HEADING}),
        ("3. Hệ thống hiển thị kiểm tra thông tin đăng nhập", {B.USE_CASE, B.HEADING}),
        ("Hệ thống sẽ kiểm tra tính hợp lệ của các thông tin.", {B.USE_CASE}),
        ("Ngược lại trạng thái của hệ thống không thay đổi.", {B.USE_CASE}),
        ("Mô tả các use cases của hệ thống quản lý.", {B.USE_CASE}),  # no word boundary
        ("Em xin chân thành cảm ơn thầy hướng dẫn đã tận tình chỉ bảo.", {B.THANKS}),
        ("Tôi xin cam đoan đây là công trình nghiên cứu của riêng tôi.", {B.THANKS}),
        ("Hệ thống quản lý thư viện giúp thủ thư theo dõi sách mượn.", set()),  # verb missing
        ("Người dùng hiểu rõ hơn về quy trình mượn trả sách.", set()),  # "hiểu" is not "hiện"
        ("Đây là câu văn bình thường, kết thúc bằng dấu chấm.", set()),
    ],
)
def test_sentence_tags(text: str, expected: set[Boilerplate]) -> None:
    assert _tags(text) == expected


def test_tags_are_nfc_and_case_insensitive() -> None:
    nfd = unicodedata.normalize("NFD", "HỆ THỐNG HIỂN THỊ danh sách sản phẩm cho khách.")
    assert B.USE_CASE in _tags(nfd)
    assert B.THANKS in _tags(unicodedata.normalize("NFD", "Lời CẢM ƠN chân thành nhất."))


def test_length_limits_come_from_the_settings() -> None:
    step = "Hệ thống hiển thị " + " ".join(["mục"] * 30) + "."
    assert B.USE_CASE not in _tags(step)  # longer than use_case_max_tokens (25)
    wide = Rules.of(BoilerplateSettings(use_case_max_tokens=40))
    assert B.USE_CASE in tags(step, len(step.split()), wide)


def test_an_empty_phrase_list_matches_nothing() -> None:
    rules = Rules.of(BoilerplateSettings(use_case_actors=(), use_case_fields=(), thanks_phrases=()))
    text = "Hệ thống hiển thị danh sách, cảm ơn use case."
    assert tags(text, len(text.split()), rules) == frozenset()


# ----------------------------------------------------------------------------- switches


def _settings(**changes: bool | GapFill) -> Settings:
    return SETTINGS.model_copy(
        update={"boilerplate": SETTINGS.boilerplate.model_copy(update=changes)}
    )


PLAIN = "đàn cò trắng bay qua cánh đồng lúa chín vàng buổi chiều ."
HEADING = "2.1.3. Phạm vi dự án được ứng dụng"
STEP = "Hệ thống sẽ kiểm tra tính hợp lệ của các thông tin ."


def test_heading_counts_on_either_side_use_case_on_the_check_side_only() -> None:
    plain, heading, step = make_doc("X", [PLAIN, HEADING, STEP]).sentences
    assert is_boilerplate(plain, heading, SETTINGS)  # heading on the source side
    assert is_boilerplate(step, plain, SETTINGS)
    assert not is_boilerplate(plain, step, SETTINGS)  # use-case step on the source side only
    assert not is_boilerplate(heading, plain, _settings(heading=False))
    assert not is_boilerplate(step, plain, _settings(use_case=False))


# ----------------------------------------------------------------------------- gap filling


def _match(q: int, source: str = "S") -> Match:
    return Match(q, source, q, 1.0, MatchLabel.VERBATIM, (0,))


def _flagged(
    check_tags: list[str],
    matches: list[Match],
    settings: Settings = SETTINGS,
    common: tuple[int, ...] = (),
) -> set[tuple[int, str]]:
    sentences = [STEP if t == "b" else PLAIN for t in check_tags]
    check = make_doc("Q", sentences)
    sources = {m.source_id: make_doc(m.source_id, [PLAIN] * len(sentences)) for m in matches}
    return boilerplate_matches(check, matches, sources.__getitem__, set(common), settings)


SANDWICH = _settings(gap_fill=GapFill.SANDWICH)


def test_sandwich_counts_a_boilerplate_match_inside_a_copied_run() -> None:
    # p b p: the step lies between two counted matches of S
    assert _flagged(list("pbp"), [_match(0), _match(1), _match(2)], SANDWICH) == set()
    # align.merge_max_gap_sentences (1) unmatched sentence between two matches: still one run
    assert _flagged(list("pxbxp"), [_match(0), _match(2), _match(4)], SANDWICH) == set()


@pytest.mark.parametrize(
    ("layout", "matched", "flagged"),
    [
        ("bpp", (0, 1, 2), {0}),  # at the edge of the run: no counted match before it
        ("ppb", (0, 1, 2), {2}),
        ("pxxbxp", (0, 3, 5), {3}),  # 2 sentences between p and b: not the same run
        ("bb", (0, 1), {0, 1}),
    ],
)
def test_sandwich_leaves_a_boilerplate_match_outside_a_run_filtered(
    layout: str, matched: tuple[int, ...], flagged: set[int]
) -> None:
    got = _flagged(list(layout), [_match(i) for i in matched], SANDWICH)
    assert got == {(i, "S") for i in flagged}


def test_only_the_same_source_and_counted_matches_anchor_a_gap() -> None:
    other = [_match(0, "A"), _match(1, "S"), _match(2, "A")]
    assert _flagged(list("pbp"), other, SANDWICH) == {(1, "S")}
    common = [_match(0), _match(1), _match(2)]
    assert _flagged(list("pbp"), common, SANDWICH, common=(0,)) == {(1, "S")}


ADJACENT = SETTINGS.model_copy(
    update={
        "boilerplate": SETTINGS.boilerplate.model_copy(
            update={"gap_fill": GapFill.ADJACENT, "gap_fill_min_counted": 1}
        )
    }
)


@pytest.mark.parametrize(
    ("layout", "matched", "flagged"),
    [
        ("pbp", (0, 1, 2), set()),
        ("bpp", (0, 1, 2), set()),  # edge of the run: a counted match on one side is enough
        ("ppb", (0, 1, 2), set()),
        ("bbp", (0, 1, 2), set()),  # through boilerplate matches next to each other
        ("pbbp", (0, 1, 2, 3), set()),
        ("bxbxp", (0, 2, 4), set()),  # one unmatched sentence between: same run
        ("bb", (0, 1), {0, 1}),  # no counted match in the run
        ("b", (0,), {0}),  # a lone match
        ("pxxbxb", (0, 3, 5), {3, 5}),  # 2 sentences between p and b: not the same run
    ],
)
def test_adjacent_counts_a_boilerplate_match_next_to_a_counted_one(
    layout: str, matched: tuple[int, ...], flagged: set[int]
) -> None:
    got = _flagged(list(layout), [_match(i) for i in matched], ADJACENT)
    assert got == {(i, "S") for i in flagged}


ADJACENT_2 = SETTINGS.model_copy(
    update={
        "boilerplate": SETTINGS.boilerplate.model_copy(
            update={"gap_fill": GapFill.ADJACENT, "gap_fill_min_counted": 2}
        )
    }
)


@pytest.mark.parametrize(
    ("layout", "flagged"),
    [
        ("pb", {1}),  # a lone counted match does not anchor
        ("bp", {0}),
        ("pbp", {1}),  # two lone counted matches neither
        ("ppb", set()),
        ("bbpp", set()),  # through boilerplate matches next to each other
        ("ppbbp", set()),
        ("ppbpb", {4}),  # the last step first reaches a lone counted match
        ("pbpp", set()),  # right side is a block of 2
    ],
)
def test_adjacent_with_a_minimum_block_of_counted_matches(layout: str, flagged: set[int]) -> None:
    got = _flagged(list(layout), [_match(i) for i in range(len(layout))], ADJACENT_2)
    assert got == {(i, "S") for i in flagged}


def test_adjacent_is_anchored_by_the_same_source_and_counted_matches_only() -> None:
    assert _flagged(list("pb"), [_match(0, "A"), _match(1, "S")], ADJACENT) == {(1, "S")}
    assert _flagged(list("pb"), [_match(0), _match(1)], ADJACENT, common=(0,)) == {(1, "S")}


@pytest.mark.parametrize(
    ("value", "mode"),
    [
        (True, GapFill.SANDWICH),  # gap_fill was a bool before m2.10
        (False, GapFill.OFF),
        ("true", GapFill.SANDWICH),
        ("False", GapFill.OFF),
        ("1", GapFill.SANDWICH),
        ("0", GapFill.OFF),
        ("off", GapFill.OFF),
        ("sandwich", GapFill.SANDWICH),
        ("adjacent", GapFill.ADJACENT),
    ],
)
def test_gap_fill_reads_modes_and_old_bools(value: bool | str, mode: GapFill) -> None:
    assert BoilerplateSettings(gap_fill=value).gap_fill is mode  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("env", "mode"),
    [("true", GapFill.SANDWICH), ("false", GapFill.OFF), ("adjacent", GapFill.ADJACENT)],
)
def test_gap_fill_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, env: str, mode: GapFill
) -> None:
    monkeypatch.setenv("PLAGCHECK_BOILERPLATE__GAP_FILL", env)
    assert Settings(_env_file=None).boilerplate.gap_fill is mode


def test_gap_fill_default_and_unknown_mode() -> None:
    default = BoilerplateSettings()  # task 13 approved by the owner, 2026-12-07
    assert default.gap_fill is GapFill.ADJACENT and default.gap_fill_min_counted == 2
    with pytest.raises(ValueError, match="gap_fill"):
        BoilerplateSettings(gap_fill="both")  # type: ignore[arg-type]


def test_gap_fill_has_its_own_switch() -> None:
    matches = [_match(0), _match(1), _match(2)]
    assert _flagged(list("pbp"), matches, _settings(gap_fill=GapFill.OFF)) == {(1, "S")}


# ----------------------------------------------------------------------------- end to end


def test_boilerplate_matches_are_listed_not_counted() -> None:
    body = [
        "trời nắng hanh khô suốt tuần nên ruộng cần tưới thêm nước sạch .",
        "chợ quê họp từ sớm tinh mơ với rau tươi cá đồng và gạo mới .",
        STEP,
        "nông dân gieo hạt giống mới vào luống đất vừa cày xong hôm qua .",
    ]
    source = make_doc("S", ["thuyền chài neo sát bến chờ con nước lên lúc rạng sáng .", STEP])
    check = make_doc("Q", ["đàn cò trắng bay qua cánh đồng lúa chín vàng buổi chiều .", STEP])
    # a single shared sentence gives fewer than retrieval.min_shared_hashes fingerprints
    short = SETTINGS.retrieval.model_copy(update={"min_shared_hashes": 1})
    retriever = InMemoryRetriever([source], short)
    result = check_document(check, retriever, SETTINGS)
    assert [m.check_sentence for m in result.matches] == [1]  # matched, listed
    assert result.stats.boilerplate_matches == ((1, "S"),)
    assert result.stats.word_coverage == 0.0
    assert result.stats.excluded["boilerplate_sentences"] == len(check.sentences[1].tokens)
    off = check_document(check, retriever, _settings(use_case=False))
    assert off.stats.boilerplate_matches == () and off.stats.word_coverage > 0
    # next to a block of 2 copied sentences the step counts again (default: adjacent, 2)
    copied = make_doc("C", body)
    whole = check_document(
        make_doc("Q", body), InMemoryRetriever([copied], SETTINGS.retrieval), SETTINGS
    )
    assert whole.stats.boilerplate_matches == () and whole.stats.word_coverage == 1.0


def test_score_without_boilerplate_is_unchanged() -> None:
    doc = make_doc("Q", [PLAIN, PLAIN])
    m = [Match(0, "S", 0, 1.0, MatchLabel.VERBATIM, tuple(range(len(doc.sentences[0].tokens))))]
    st = score(doc, m, [], (), {doc.sentences[0].zone}, SETTINGS)
    assert st.boilerplate_matches == () and st.excluded["boilerplate_sentences"] == 0
    assert st.word_coverage == 0.5


def test_tags_survive_the_cache_and_the_lists_are_part_of_the_index_key(tmp_path: Path) -> None:
    doc = make_doc("Q", [PLAIN, HEADING, STEP])
    back = document_from_dict(document_to_dict(doc))
    assert [s.boilerplate for s in back.sentences] == [s.boilerplate for s in doc.sentences]
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    key = index_key(pdf, SETTINGS)
    switches = _settings(use_case=False, gap_fill=GapFill.SANDWICH)
    assert index_key(pdf, switches) == key  # switches apply when scoring
    min_counted = SETTINGS.boilerplate.model_copy(update={"gap_fill_min_counted": 3})
    assert index_key(pdf, SETTINGS.model_copy(update={"boilerplate": min_counted})) == key
    lists = SETTINGS.boilerplate.model_copy(update={"thanks_phrases": ("cảm tạ",)})
    assert index_key(pdf, SETTINGS.model_copy(update={"boilerplate": lists})) != key
