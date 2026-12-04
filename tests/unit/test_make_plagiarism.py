"""Synthetic plagiarism set (eval/make_plagiarism.py, M2 task 9): edits, specs, truth, PDF."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest

from eval.make_plagiarism import (
    COPY_TYPES,
    DOCUMENTS,
    LIGHT_EDIT_BAND,
    LIGHT_SUBSTITUTIONS,
    MIN_ORIGINAL_SHARE,
    ORIGINAL,
    PARAPHRASE_BAND,
    Split,
    build_specs,
    crosses_page,
    edit_ratio,
    edit_to_band,
    extract,
    is_copy_source,
    round_trip,
    split_at_comma,
    split_samples,
    swap_clauses,
    tokens_of,
    truth_of,
    write_pdf,
)
from plagcheck.config import Settings
from plagcheck.engine.models import IndexedDocument
from tests.fixtures.indexed import make_doc

SETTINGS = Settings(_env_file=None)
# Invented vocabulary: random sentences of these syllables match nothing by chance.
_VOCABULARY = (
    "các những sử dụng nhằm rất nhiều giúp thực hiện cung cấp quản lý người dùng thông tin "
    "khi bảng ghi lưu trữ mạng lưới cảm biến nhiệt độ đo đạc vườn rau tưới nước tự động "
    "mùa khô sông ngòi bờ đê cánh đồng lúa giống mới năng suất cao thời tiết dự báo "
    "nông dân hợp tác xã máy cày kênh mương phân bón hữu cơ chim cá tôm cua"
)
SYLLABLES = _VOCABULARY.split()


def _sentences(rng: random.Random, n: int) -> list[str]:
    out = []
    for _ in range(n):
        words = [rng.choice(SYLLABLES) for _ in range(rng.randint(10, 16))]
        words[0] = words[0].capitalize()
        out.append(" ".join(words) + " .")
    return out


@pytest.fixture(scope="module")
def split() -> Split:
    rng = random.Random(7)
    docs = {f"S{n:02d}": make_doc(f"S{n:02d}", _sentences(rng, 30)) for n in range(1, 13)}
    # two sentences present in two corpus samples (one is too short to share 3 fingerprints)
    shared = [s.text for s in docs["S01"].sentences[3:5]]
    docs["S02"] = make_doc("S02", [*_sentences(rng, 10), *shared, *_sentences(rng, 18)])
    for held in ("S15", "S17", "S25"):
        docs[held] = make_doc(held, _sentences(rng, 90))
    return split_samples(docs, SETTINGS)


def test_tokens_and_edit_ratio() -> None:
    assert tokens_of("Hoà bình, 2026 .") == ["hòa", "bình", "<num>"]
    assert edit_ratio("các bạn đi học .", "những bạn đi học .") == 0.25
    assert edit_ratio("a b c d", "a b c d") == 0.0


def test_edits_land_in_their_band_and_are_deterministic() -> None:
    text = "Hệ thống cho phép người dùng sử dụng các chức năng quản lý thông tin rất nhanh chóng ."
    first = edit_to_band(text, LIGHT_EDIT_BAND, LIGHT_SUBSTITUTIONS, random.Random(1))
    again = edit_to_band(text, LIGHT_EDIT_BAND, LIGHT_SUBSTITUTIONS, random.Random(1))
    assert first is not None and first == again
    edited, ratio = first
    assert LIGHT_EDIT_BAND[0] <= ratio <= LIGHT_EDIT_BAND[1] and ratio == edit_ratio(text, edited)
    assert edit_to_band("một hai", PARAPHRASE_BAND, {}, random.Random(1)) is None  # too short


def test_clause_swap_and_split() -> None:
    swapped = swap_clauses("Khi trời mưa to kéo dài, nước sông dâng cao rất nhanh.")
    assert swapped == "Nước sông dâng cao rất nhanh, khi trời mưa to kéo dài."
    assert swap_clauses("Không có dấu phẩy nào ở đây.") is None
    halves = split_at_comma("Hợp tác xã mua thêm máy cày mới, nông dân đỡ vất vả hơn trước nhiều.")
    assert halves == ("Hợp tác xã mua thêm máy cày mới.", "Nông dân đỡ vất vả hơn trước nhiều.")


def test_split_marks_shared_sources_and_held_out(split: Split) -> None:
    assert set(split.held) == {"S15", "S17", "S25"} and "S15" not in split.corpus
    assert {("S01", 3), ("S01", 4), ("S02", 10), ("S02", 11)} <= split.shared
    minimum = SETTINGS.align.min_sentence_tokens
    assert not is_copy_source("S01", 3, split.corpus["S01"].sentences[3], split, minimum)
    assert is_copy_source("S01", 5, split.corpus["S01"].sentences[5], split, minimum)
    heading = make_doc("S01", ["CHƯƠNG 2 KẾT QUẢ ĐO ĐẠC NHIỆT ĐỘ VƯỜN RAU MÙA KHÔ"]).sentences[0]
    assert not is_copy_source("S01", 99, heading, split, minimum)


def test_specs(split: Split) -> None:
    specs = build_specs(split, SETTINGS, seed=3)
    again = build_specs(split, SETTINGS, seed=3)
    assert [s.token_hash() for s in specs] == [s.token_hash() for s in again]
    assert [s.token_hash() for s in build_specs(split, SETTINGS, seed=4)] != [
        s.token_hash() for s in specs
    ]
    assert [(s.doc_id, s.copy_type, s.style) for s in specs] == list(DOCUMENTS)
    assert {s.copy_type for s in specs} == set(COPY_TYPES)
    for spec in specs:
        sentences = spec.sentences
        originals = [s for s in sentences if s.kind == ORIGINAL]
        assert len(originals) >= MIN_ORIGINAL_SHARE * len(sentences)
        assert sentences[0].kind == ORIGINAL and sentences[-1].kind == ORIGINAL  # mid-document
        assert all(o.held and o.held[0] == spec.held_id for o in originals)
        copied = [s for s in sentences if s.kind != ORIGINAL]
        assert {s.kind for s in copied} == {spec.copy_type}
        for s in copied:
            assert all(src not in split.shared and src[0] in split.corpus for src in s.sources)
        if spec.copy_type == "light_edit":
            assert all(LIGHT_EDIT_BAND[0] <= s.edit_ratio <= LIGHT_EDIT_BAND[1] for s in copied)
        if spec.copy_type == "verbatim":
            assert all(s.edit_ratio == 0 and len(s.sources) == 1 for s in copied)
        if spec.copy_type == "mixed":
            paragraphs = [p for p in spec.paragraphs if p[0].kind != ORIGINAL]
            assert all(len({src[0] for s in p for src in s.sources}) >= 2 for p in paragraphs)


def _corpus_words(docs: dict[str, IndexedDocument]) -> set[str]:
    return {w for d in docs.values() for s in d.sentences for w in s.tokens if len(w) >= 3}


def test_pdf_round_trip_and_truth_without_text(split: Split, tmp_path: Path) -> None:
    specs = build_specs(split, SETTINGS, seed=3)
    for spec in (specs[1], specs[6]):  # the LaTeX-like document and a mixed one
        pdf = tmp_path / f"{spec.doc_id}.pdf"
        pages = write_pdf(spec, pdf)
        assert len(pages) == len(spec.sentences) and pages == sorted(pages)
        assert round_trip(spec, pages, extract(pdf, spec.doc_id, SETTINGS)) == []
        assert crosses_page(spec, pages) >= 0
        truth = truth_of(spec, pages, split, SETTINGS)
        dumped = json.dumps(truth, ensure_ascii=False)
        words = set(re.findall(r"[^\W\d_]{3,}", dumped))
        assert not words & _corpus_words({**split.corpus, **split.held})
        assert truth["token_sha256"] == spec.token_hash()
        rows = truth["sentences"]
        assert isinstance(rows, list) and len(rows) == len(spec.sentences)
