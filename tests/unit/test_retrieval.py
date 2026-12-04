"""InMemoryRetriever: DF filter, shared hashes, top-K, leave-one-out (engine/retrieval.py)."""

from __future__ import annotations

import random

import pytest

from plagcheck.config import RetrievalSettings
from plagcheck.engine.retrieval import InMemoryRetriever
from tests.fixtures.indexed import SETTINGS, make_doc

RS = SETTINGS.retrieval
VOCAB = [f"t{i}" for i in range(5000)]


def _sentences(rng: random.Random, n: int, length: int = 12) -> list[list[str]]:
    return [[rng.choice(VOCAB) for _ in range(length)] for _ in range(n)]


def _corpus(seed: int = 0, size: int = 8) -> tuple[list[list[str]], list[list[list[str]]]]:
    rng = random.Random(seed)
    shared = _sentences(rng, 3)  # in every document: a common phrase
    docs = [_sentences(rng, 20) + shared for _ in range(size)]
    return shared, docs


def test_candidates_rank_by_distinct_shared_hashes() -> None:
    rng = random.Random(1)
    base = _sentences(rng, 30)
    corpus = [
        make_doc("A", base[:20] + _sentences(rng, 10)),  # 20 sentences in common with the query
        make_doc("B", base[:5] + _sentences(rng, 25)),  # 5 in common
        make_doc("C", _sentences(rng, 30)),  # nothing in common
    ]
    retriever = InMemoryRetriever(corpus, RS)
    query = make_doc("Q", base)
    found = retriever.candidates(query.fingerprints)
    assert [c.doc_id for c in found] == ["A", "B"]
    assert found[0].shared > found[1].shared >= RS.min_shared_hashes
    a = retriever.document("A")
    for qpos, spos in found[0].pairs:
        q_sentence = query.sentences[query.sentence_at[qpos]]
        s_sentence = a.sentences[a.sentence_at[spos]]
        assert q_sentence.tokens == s_sentence.tokens  # copied sentences line up


def test_minimum_shared_hashes_and_top_k() -> None:
    rng = random.Random(2)
    base = _sentences(rng, 40)
    corpus = [make_doc(f"D{i}", base[i : i + 2] + _sentences(rng, 10)) for i in range(0, 40, 2)]
    few = RetrievalSettings(top_k=3, min_shared_hashes=1)
    found = InMemoryRetriever(corpus, few).candidates(make_doc("Q", base).fingerprints)
    assert len(found) == 3
    assert found == sorted(found, key=lambda c: (-c.shared, c.doc_id))  # ties by id
    strict = RetrievalSettings(min_shared_hashes=10_000)
    assert InMemoryRetriever(corpus, strict).candidates(make_doc("Q", base).fingerprints) == []


def test_hashes_in_too_many_documents_are_dropped() -> None:
    shared, docs = _corpus(size=8)
    corpus = [make_doc(f"D{i}", d) for i, d in enumerate(docs)]
    retriever = InMemoryRetriever(corpus, RS)
    assert retriever.corpus_size() == 8
    query = make_doc("Q", shared)  # only the phrase every document has: df 8 > max(5, 0.08)
    assert retriever.candidates(query.fingerprints) == []
    loose = RetrievalSettings(hash_df_keep_max_abs=8, min_shared_hashes=1)
    assert len(InMemoryRetriever(corpus, loose).candidates(query.fingerprints)) == 8


@pytest.mark.parametrize("limit", [7, 8])
def test_df_limit_boundary_is_inclusive(limit: int) -> None:
    shared, docs = _corpus(size=8)
    corpus = [make_doc(f"D{i}", d) for i, d in enumerate(docs)]
    settings = RetrievalSettings(hash_df_keep_max_abs=limit, min_shared_hashes=1)
    found = InMemoryRetriever(corpus, settings).candidates(make_doc("Q", shared).fingerprints)
    assert len(found) == (8 if limit == 8 else 0)  # kept while df <= limit


def test_leave_one_out_equals_a_corpus_built_without_the_document() -> None:
    shared, docs = _corpus(seed=4, size=6)
    copied = docs[0][:4]
    docs[1] = docs[1] + copied  # D1 copies from D0
    corpus = [make_doc(f"D{i}", d) for i, d in enumerate(docs)]
    full = InMemoryRetriever(corpus, RS)
    without = InMemoryRetriever(corpus[1:], RS)
    query = corpus[0]
    assert full.candidates(query.fingerprints, frozenset({"D0"})) == without.candidates(
        query.fingerprints
    )
    assert full.corpus_size(frozenset({"D0", "nope"})) == without.corpus_size() == 5
    for s in query.sentences:
        assert full.sentence_df(s.sent_hash, frozenset({"D0"})) == without.sentence_df(s.sent_hash)
    assert full.sentence_df(make_doc("x", [shared[0]]).sentences[0].sent_hash) == 6
    assert "D0" not in {c.doc_id for c in full.candidates(query.fingerprints, frozenset({"D0"}))}


def test_queries_never_change_the_retriever() -> None:
    _, docs = _corpus(size=5)
    retriever = InMemoryRetriever([make_doc(f"D{i}", d) for i, d in enumerate(docs)], RS)
    before = retriever.state()
    query = make_doc("Q", docs[2][:10])
    retriever.candidates(query.fingerprints)
    retriever.candidates(query.fingerprints, frozenset({"D2"}))
    for s in query.sentences:
        retriever.sentence_df(s.sent_hash, frozenset({"D1"}))
    assert retriever.state() == before
    assert retriever.doc_ids == ("D0", "D1", "D2", "D3", "D4")


def test_duplicate_ids_are_refused() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        InMemoryRetriever([make_doc("A", ["a b c d e"]), make_doc("A", ["f g h i j"])], RS)
