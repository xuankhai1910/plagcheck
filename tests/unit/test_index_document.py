"""index_document(): matched sentences, pages and fingerprints (engine/pipeline.py, M2 task 2)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from plagcheck.config import Settings
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.models import CodeDetection, Extractor, IndexedDocument, Zone
from plagcheck.engine.normalize import normalize
from plagcheck.engine.pipeline import (
    document_from_dict,
    document_to_dict,
    index_document,
    matched_zones,
)
from plagcheck.engine.zones import label_zones

SETTINGS = Settings(_env_file=None)


@pytest.fixture(scope="module")
def word_style(synthetic_pdfs: dict[str, Path]) -> tuple[IndexedDocument, Path]:
    pdf = synthetic_pdfs["word_style"]
    return index_document("F01", extract_checked(pdf, SETTINGS), SETTINGS), pdf


def test_only_body_sentences_are_matched(word_style: tuple[IndexedDocument, Path]) -> None:
    doc, _ = word_style
    assert doc.sentences
    assert {s.zone for s in doc.sentences} == {Zone.BODY}
    assert matched_zones(SETTINGS) == {Zone.BODY}
    with_captions = SETTINGS.model_copy(
        update={"filters": SETTINGS.filters.model_copy(update={"include_captions": True})}
    )
    assert matched_zones(with_captions) == {Zone.BODY, Zone.CAPTION}


def test_fingerprints_and_positions_trace_back_to_words(
    word_style: tuple[IndexedDocument, Path], synthetic_pdfs: dict[str, Path]
) -> None:
    doc, pdf = word_style
    result = extract_checked(pdf, SETTINGS)
    tokens, _ = normalize(result.lines, label_zones(result, SETTINGS.zones).zones)
    for sentence in doc.sentences:
        assert [tokens[p].text for p in sentence.positions] == list(sentence.tokens)
        first_word = result.words[tokens[sentence.positions[0]].words[0]]
        assert sentence.page == first_word.page
        assert sentence.text.split()[0] == first_word.text
    assert doc.fingerprints
    assert all(fp.pos in doc.sentence_at for fp in doc.fingerprints)
    positions = [p for s in doc.sentences for p in s.positions]
    assert positions == sorted(positions)  # reading order


def test_stats_are_counts(word_style: tuple[IndexedDocument, Path]) -> None:
    doc, _ = word_style
    st = doc.stats
    assert (st.pages, st.extractor) == (9, Extractor.PDFPLUMBER)
    assert st.code_detection is CodeDetection.FONT
    assert sum(st.tokens_by_zone.values()) <= st.tokens
    assert st.tokens_by_zone[Zone.BODY] == sum(len(s.tokens) for s in doc.sentences)
    assert st.tokens_by_zone[Zone.TOC] > 0


def test_round_trip_through_json(word_style: tuple[IndexedDocument, Path]) -> None:
    doc, _ = word_style
    again = document_from_dict(json.loads(json.dumps(document_to_dict(doc))))
    assert again == doc
    assert again.sentence_at == doc.sentence_at
    assert document_from_dict(document_to_dict(doc), "S99").doc_id == "S99"


def test_fingerprint_density_on_a_fixture(
    word_style: tuple[IndexedDocument, Path], track: Callable[[str], None]
) -> None:
    doc, _ = word_style
    shingles = sum(len(s.tokens) for s in doc.sentences) - SETTINGS.fingerprint.k + 1
    density = len(doc.fingerprints) / shingles
    track(f"fingerprint density, word_style: {density:.1%} (2/(w+1) = {2 / 9:.1%})")
    assert 0.1 < density < 0.4
