"""Invented samples for the synthetic plagiarism set tests (no text of the real samples)."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import replace

from eval.make_plagiarism import Split, split_samples, tokens_of
from plagcheck.config import Settings
from plagcheck.engine.models import IndexedDocument
from tests.fixtures.indexed import make_doc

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
        out.append(" ".join(words) + ".")
    return out


def _doc(doc_id: str, texts: Sequence[str]) -> IndexedDocument:
    """Indexed like a real sample: normalized tokens, the drawn text kept for display."""
    doc = make_doc(doc_id, [tokens_of(t) for t in texts])
    sentences = tuple(replace(s, text=t) for s, t in zip(doc.sentences, texts, strict=True))
    return replace(doc, sentences=sentences)


def synthetic_split(settings: Settings) -> Split:
    rng = random.Random(7)
    docs = {f"S{n:02d}": _doc(f"S{n:02d}", _sentences(rng, 30)) for n in range(1, 13)}
    # two sentences present in two corpus samples (one is too short to share 3 fingerprints)
    shared = [s.text for s in docs["S01"].sentences[3:5]]
    docs["S02"] = _doc("S02", [*_sentences(rng, 10), *shared, *_sentences(rng, 18)])
    for held in ("S15", "S17", "S25"):
        docs[held] = _doc(held, _sentences(rng, 90))
    return split_samples(docs, settings)
