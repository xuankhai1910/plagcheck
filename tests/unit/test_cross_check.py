"""Cross-check (eval/cross_check.py, M2 task 8): leave-one-out, sentence kinds, filters."""

from __future__ import annotations

from pathlib import Path

from eval.cross_check import (
    HEADING,
    PLAIN,
    THANKS,
    TOC,
    USE_CASE,
    VARIANTS,
    Pair,
    Run,
    cross_pairs,
    is_heading_like,
    kind,
    known_label,
    label_passages,
    merge_labels,
    render,
    render_pairs,
    render_passages,
    scores,
)
from eval.pair_labels import CHEP, KHUON, PairLabel, PairLabels, Side
from plagcheck.config import Settings
from plagcheck.engine.models import IndexedDocument, IndexedSentence, Match, MatchLabel
from tests.fixtures.indexed import make_doc

SETTINGS = Settings(_env_file=None)
COPIED = "hệ thống quản lý thư viện cho phép sinh viên mượn sách trả sách trực tuyến dễ dàng ."
THANKS_TEXT = (
    "tôi gửi lời cảm ơn tới bộ môn mạng máy tính vì đã hỗ trợ phòng thí nghiệm cho đề tài này ."
)
TOPICS = {
    "S01": "mạng nơ ron tích chập nhận dạng biển số xe máy ảnh chụp ban đêm độ chính xác cao",
    "S02": "ứng dụng bán hàng điện thoại thanh toán ví điện tử giao hàng nhanh cửa hàng tạp hóa",
    "S03": "website đặt phòng khách sạn du lịch biển tra cứu giá phòng đánh giá dịch vụ lễ tân",
}


def _own(doc_id: str) -> list[str]:
    """Sentences found in one document only (distinct vocabulary per document)."""
    words = TOPICS[doc_id].split()
    return [" ".join(words[i:] + words[:i]) + " ." for i in range(0, 15, 3)]


def _sentence(doc_id: str, text: str) -> IndexedSentence:
    return make_doc(doc_id, [text]).sentences[0]


def test_sentence_kinds() -> None:
    def kind_of(text: str, source: str | None = None) -> str:
        return kind(_sentence("A", text), _sentence("B", source or text))

    assert is_heading_like(_sentence("A", "1.2 Tổng quan về hệ thống quản lý thư viện"))
    assert is_heading_like(_sentence("A", "CHƯƠNG 2 CƠ SỞ LÝ THUYẾT"))
    assert is_heading_like(_sentence("A", "Chương 3 Xây dựng mô hình dự báo"))
    assert not is_heading_like(_sentence("A", COPIED))  # ends with a full stop
    assert kind_of("Tổng quan về đề tài . . . . . . . 12") == TOC
    assert kind_of(COPIED, "Tổng quan . . . . . . . 12") == TOC  # source side
    assert kind_of("Tác giả trân trọng cảm ơn gia đình và bạn bè !") == THANKS
    assert kind_of("5. Hệ thống hiển thị bảng điểm của học phần đã chọn .") == USE_CASE
    assert kind_of("Admin chọn mục Duyệt bài đăng mới") == USE_CASE
    assert kind_of("Trạng thái của hệ thống quay về lúc trước khi đặt vé .") == USE_CASE
    assert kind_of("4.1.3 Sơ đồ khối bộ điều khiển PID") == HEADING
    assert kind_of("3.4.2 Biểu đồ Use Case đặt lịch khám") == HEADING  # heading before field
    assert kind_of("Luồng sự kiện phụ khi thẻ thanh toán bị từ chối :") == USE_CASE  # field
    assert kind_of(COPIED, "4.1.3 Sơ đồ khối bộ điều khiển PID") == HEADING  # source side
    assert kind_of(COPIED) == PLAIN
    long_step = "Hệ thống " + " ".join(["kiểm tra"] * 15) + " ."
    assert kind_of(long_step) == PLAIN  # too long for a use-case step


def _docs() -> dict[str, IndexedDocument]:
    def doc(doc_id: str, copied: bool) -> IndexedDocument:
        body = [*_own(doc_id), COPIED] if copied else _own(doc_id)
        return make_doc(doc_id, ["LỜI CẢM ƠN", THANKS_TEXT, "CHƯƠNG 1 TỔNG QUAN", *body])

    return {"S01": doc("S01", True), "S02": doc("S02", True), "S03": doc("S03", False)}


def test_leave_one_out_pairs_and_filters() -> None:
    docs = _docs()
    pairs = cross_pairs(docs, SETTINGS)
    assert all(p.match.source_id != p.check_id for p in pairs)  # never matched with itself
    thanks = [p for p in pairs if p.kind == THANKS]
    copied = [p for p in pairs if p.kind == PLAIN]
    assert {p.check_id for p in thanks} == {"S01", "S02", "S03"}
    assert {(p.sentence_df, p.match_df) for p in thanks} == {(2, 2)}  # the two other documents
    assert {(p.check_id, p.match.source_id) for p in copied} == {("S01", "S02"), ("S02", "S01")}
    assert {(p.sentence_df, p.match_df) for p in copied} == {(1, 1)}

    r = Run(docs, {}, pairs, {"index": 0.0, "checks": 0.0})
    raw = scores(r, VARIANTS["không lọc"], SETTINGS)
    current = scores(r, VARIANTS["df câu ≥ 5 (hiện tại)"], SETTINGS)
    no_thanks = scores(r, VARIANTS["cảm ơn / cam đoan"], SETTINGS)
    df2 = scores(r, VARIANTS["df khớp ≥ 2"], SETTINGS)
    assert current == raw  # three documents: nothing reaches df 5
    assert raw["S03"].word_coverage > 0 and no_thanks["S03"].word_coverage == 0
    assert df2["S03"].word_coverage == 0 and df2["S01"].word_coverage > 0
    assert no_thanks["S01"].sources[0].source_id == "S02"


def test_counts_file_has_ids_only_and_pairs_file_has_text(tmp_path: Path) -> None:
    docs = _docs()
    r = Run(
        docs, {"S04": "SCANNED_PDF"}, cross_pairs(docs, SETTINGS), {"index": 1.0, "checks": 0.1}
    )
    counts = render(r, SETTINGS)
    assert "S04 SCANNED_PDF" in counts and "| S01 |" in counts
    for word in ("thư viện", "cảm ơn tới bộ môn"):
        assert word not in counts
    assert "cảm ơn tới bộ môn" in render_pairs(r)


def test_passages_are_directed_and_chain_on_the_check_side() -> None:
    docs = _docs()
    pairs = cross_pairs(docs, SETTINGS)
    found = label_passages(pairs)
    links = {(x.a, x.b, link) for x in found for link in x.links}
    for p in pairs:  # every match is in the passage of its own direction
        m = p.match
        assert (p.check_id, m.source_id, (m.check_sentence, m.source_sentence)) in links
    # thanks sentence (index 1) and copied sentence (last) are 6+ sentences apart: two passages
    s01_s02 = [x for x in found if (x.a, x.b) == ("S01", "S02")]
    assert len(s01_s02) == 2 and {x.size for x in s01_s02} == {1}
    assert any((x.a, x.b) == ("S02", "S01") for x in found)  # the other direction too
    r = Run(docs, {}, pairs, {"index": 0.0, "checks": 0.0})
    text = render_passages(r)
    assert text.count("nhãn (chep / khuon): ____") == len(found)
    assert "D001" in text and "cảm ơn tới bộ môn" in text and "S01 tr. 1 → S02" in text
    # labels given per sentence pair are filled in, whatever the passage
    first = next(x for x in found if (x.a, x.b) == ("S01", "S02"))
    (i, j), a, b = first.links[0], docs["S01"].sentences, docs["S02"].sentences
    labels = PairLabels(
        [PairLabel(Side.of("S02", j, b[j]), Side.of("S01", i, a[i]), KHUON, "D9")], "m"
    )
    assert known_label(first, docs, labels) == KHUON
    assert render_passages(r, labels).count("nhãn (chep / khuon): khuon") >= 1


def test_chaining_rule() -> None:
    def pair(check: str, i: int, source: str, j: int) -> Pair:
        m = Match(i, source, j, 1.0, MatchLabel.VERBATIM, (0,))
        return Pair(check, m, PLAIN, 0, 1, 8)

    pairs = [pair("S01", 10, "S02", 40), pair("S01", 12, "S02", 42), pair("S02", 43, "S01", 13)]
    pairs += [pair("S01", 14, "S02", 90), pair("S01", 17, "S02", 46)]  # far source / check gap 3
    found = label_passages(pairs)
    assert [(x.a, x.links) for x in found] == [
        ("S01", ((10, 40), (12, 42), (14, 90))),
        ("S01", ((17, 46),)),
        ("S02", ((43, 13),)),
    ]
    assert found[0].size == 3


def test_merge_labels_keeps_old_pairs_and_lets_new_labels_win() -> None:
    a = Side("S01", 0, 0, 9)
    old = PairLabels(
        [
            PairLabel(a, Side("S02", 1, 10, 19), CHEP, "D1"),
            PairLabel(a, Side("S03", 0, 0, 9), KHUON, "D2"),
        ],
        "m",
    )
    new = [PairLabel(Side("S02", 1, 10, 19), a, KHUON, "D7")]  # same pair, other order
    merged = merge_labels(old, new)
    assert [(r.passage, r.label) for r in merged] == [("D7", KHUON), ("D2", KHUON)]
