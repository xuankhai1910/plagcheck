"""check_document() and the corpus cache (engine/pipeline.py, M2 task 6)."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from plagcheck.engine import pipeline
from plagcheck.engine.models import ErrorCode, Level, MatchLabel, PlagcheckError
from plagcheck.engine.pipeline import check_document, index_corpus_file, index_key, index_pdf
from plagcheck.engine.retrieval import InMemoryRetriever
from tests.fixtures.indexed import SETTINGS, make_doc

VOCAB = [f"v{i}" for i in range(5000)]


def _sentences(rng: random.Random, n: int, length: int = 12) -> list[list[str]]:
    return [[rng.choice(VOCAB) for _ in range(length)] for _ in range(n)]


def test_a_copied_passage_is_found_with_its_source_and_pages() -> None:
    rng = random.Random(7)
    a, b, c = _sentences(rng, 30), _sentences(rng, 30), _sentences(rng, 30)
    corpus = [make_doc("A", a), make_doc("B", b), make_doc("C", c)]
    retriever = InMemoryRetriever(corpus, SETTINGS.retrieval)
    before = retriever.state()
    own = _sentences(rng, 20)
    check = make_doc("Q", own[:10] + b[12:17] + own[10:])  # B's sentences 12-16, on page 2
    result = check_document(check, retriever, SETTINGS)

    assert retriever.state() == before  # the checked document is not in the corpus
    assert result.corpus_size == 3 and result.candidates == 1
    assert [(m.check_sentence, m.source_id, m.source_sentence) for m in result.matches] == [
        (10 + i, "B", 12 + i) for i in range(5)
    ]
    assert all(m.label is MatchLabel.VERBATIM for m in result.matches)
    assert len(result.passages) == 1
    source = retriever.document("B")
    assert {source.sentences[m.source_sentence].page for m in result.matches} == {2}
    assert {check.sentences[m.check_sentence].page for m in result.matches} == {2}
    st = result.stats
    assert st.word_coverage == pytest.approx(5 / 25) and st.sentence_ratio == pytest.approx(5 / 25)
    assert st.level is Level.HIGH and [s.source_id for s in st.sources] == ["B"]


def test_a_corpus_document_checked_against_its_own_corpus_is_left_out() -> None:
    rng = random.Random(8)
    corpus = [make_doc(f"D{i}", _sentences(rng, 20)) for i in range(4)]
    retriever = InMemoryRetriever(corpus, SETTINGS.retrieval)
    assert check_document(corpus[2], retriever, SETTINGS).stats.word_coverage == 1.0
    alone = check_document(corpus[2], retriever, SETTINGS, frozenset({"D2"}))
    assert alone.matches == () and alone.corpus_size == 3


def test_sentences_in_many_corpus_documents_are_common() -> None:
    rng = random.Random(9)
    boiler = _sentences(rng, 2)  # e.g. a declaration every thesis has
    docs = [_sentences(rng, 10) + boiler for _ in range(6)]
    # Keep frequent hashes for retrieval so that the boilerplate is matched at all.
    settings = SETTINGS.model_copy(
        update={"retrieval": SETTINGS.retrieval.model_copy(update={"hash_df_keep_max_abs": 100})}
    )
    retriever = InMemoryRetriever(
        [make_doc(f"D{i}", d) for i, d in enumerate(docs)], settings.retrieval
    )
    check = make_doc("Q", [*boiler, *docs[3][:4], *_sentences(rng, 4)])
    result = check_document(check, retriever, settings)
    assert result.stats.common_sentences == (0, 1)  # in 6 corpus documents (>= 5)
    assert {m.check_sentence for m in result.matches} >= {0, 1, 2, 3, 4, 5}  # listed
    assert result.stats.matched_sentences == 4  # D3's four sentences only
    assert [s.source_id for s in result.stats.sources] == ["D3"]
    assert result.stats.excluded["common_sentences"] == 24


def test_logs_have_counts_but_no_text() -> None:
    rng = random.Random(10)
    b = _sentences(rng, 20)
    retriever = InMemoryRetriever([make_doc("B", b)], SETTINGS.retrieval)
    with capture_logs() as logs:
        check_document(make_doc("Q", b[:6]), retriever, SETTINGS)
    (entry,) = [e for e in logs if e["event"] == "check_done"]
    assert entry["matches"] == 6
    dumped = json.dumps(logs)
    assert not any(token in dumped for s in b for token in s)


# ----------------------------------------------------------------------------- PDFs and cache

NO_BOILERPLATE = SETTINGS.model_copy(
    update={
        "boilerplate": SETTINGS.boilerplate.model_copy(
            update={"toc": False, "heading": False, "use_case": False, "thanks": False}
        )
    }
)


def test_latex_and_word_versions_of_a_thesis_match_sentence_for_sentence(
    synthetic_pdfs: dict[str, Path],
) -> None:
    """LaTeX output has no space characters; tokens still line up with the Word version.
    Boilerplate filtering is off: every sentence must count, the acknowledgement included."""
    retriever = InMemoryRetriever(
        [index_pdf(synthetic_pdfs["word_style"], "W", SETTINGS)], SETTINGS.retrieval
    )
    check = index_pdf(synthetic_pdfs["latex_style"], "Q", SETTINGS)
    result = check_document(check, retriever, NO_BOILERPLATE)
    assert result.stats.word_coverage == 1.0
    source = retriever.document("W")
    for m in result.matches:
        assert m.check_sentence == m.source_sentence and m.sim == 1.0
        assert check.sentences[m.check_sentence].page == source.sentences[m.source_sentence].page


def test_cache_reuses_documents_and_rejections(
    synthetic_pdfs: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdf, scanned = synthetic_pdfs["word_style"], synthetic_pdfs["scanned"]
    first = index_corpus_file(pdf, "S01", SETTINGS, tmp_path)
    with pytest.raises(PlagcheckError):
        index_corpus_file(scanned, "S02", SETTINGS, tmp_path)
    assert len(list(tmp_path.glob("*.json"))) == 2

    def boom(*_: object, **__: object) -> None:
        raise AssertionError("the cache was not used")

    monkeypatch.setattr(pipeline, "index_pdf", boom)
    again = index_corpus_file(pdf, "S07", SETTINGS, tmp_path)
    assert again.doc_id == "S07" and again.sentences == first.sentences
    with pytest.raises(PlagcheckError) as exc:
        index_corpus_file(scanned, "S02", SETTINGS, tmp_path)
    assert (exc.value.error_code, exc.value.reason) == (ErrorCode.SCANNED_PDF, "image_pages")


def test_cache_key_changes_with_the_index_parameters(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["word_style"]
    other_k = SETTINGS.model_copy(
        update={"fingerprint": SETTINGS.fingerprint.model_copy(update={"k": 6})}
    )
    other_sim = SETTINGS.model_copy(
        update={"align": SETTINGS.align.model_copy(update={"sim_verbatim": 0.95})}
    )
    assert index_key(pdf, other_k) != index_key(pdf, SETTINGS)
    assert index_key(pdf, other_sim) == index_key(pdf, SETTINGS)  # matching only: same index
    assert index_key(synthetic_pdfs["latex_style"], SETTINGS) != index_key(pdf, SETTINGS)
