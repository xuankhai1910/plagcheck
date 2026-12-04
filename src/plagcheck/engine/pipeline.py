"""index_document() and check_document(): the end-to-end engine flow (ARCHITECTURE.md §4.6).

``index_document`` turns an extraction into the sentences and fingerprints matching needs;
it is used for corpus documents and for the document being checked alike. ``check_document``
matches a document against a retriever and never writes to it: a checked document is never
part of the corpus (ARCHITECTURE.md §1).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from plagcheck.config import Settings
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.fingerprint import fingerprints, shingle_hash
from plagcheck.engine.models import (
    CodeDetection,
    DocumentStats,
    ExtractionResult,
    Extractor,
    Fingerprint,
    IndexedDocument,
    IndexedSentence,
    Sentence,
    Token,
    Zone,
)
from plagcheck.engine.normalize import normalize
from plagcheck.engine.segment import segment
from plagcheck.engine.zones import label_zones

# Bump when extraction, zones, normalization, segmentation or fingerprinting change the index.
PIPELINE_VERSION = "m2.1"


def matched_zones(settings: Settings) -> frozenset[Zone]:
    """Zones whose sentences are matched: ``body``, plus ``caption`` when enabled (§4.4)."""
    if settings.filters.include_captions:
        return frozenset({Zone.BODY, Zone.CAPTION})
    return frozenset({Zone.BODY})


def _sentence(
    sentence: Sentence, index_of: dict[Token, int], result: ExtractionResult
) -> IndexedSentence:
    words: list[int] = []
    for token in sentence.tokens:
        words.extend(i for i in token.words if i not in words)
    tokens = tuple(t.text for t in sentence.tokens)
    return IndexedSentence(
        positions=tuple(index_of[t] for t in sentence.tokens),
        tokens=tokens,
        page=result.words[sentence.tokens[0].words[0]].page,
        zone=sentence.zone,
        sent_hash=shingle_hash(tokens),
        text=" ".join(result.words[i].text for i in words),
    )


def index_document(doc_id: str, result: ExtractionResult, settings: Settings) -> IndexedDocument:
    """Zones, tokens, sentences and fingerprints of an extraction that passed the gate."""
    labels = label_zones(result, settings.zones)
    tokens, _ = normalize(result.lines, labels.zones)
    sentences = segment(tokens, result.lines, labels.zones)
    index_of = {t: i for i, t in enumerate(tokens)}
    zones = matched_zones(settings)
    matched = tuple(_sentence(s, index_of, result) for s in sentences if s.zone in zones)
    stream = [t for s in matched for t in s.tokens]
    positions = [p for s in matched for p in s.positions]
    by_zone: Counter[Zone] = Counter()
    for s in sentences:
        by_zone[s.zone] += len(s.tokens)
    stats = DocumentStats(
        pages=len(result.pages),
        pages_without_text=result.pages_without_text,
        extractor=result.extractor,
        code_detection=labels.stats.code_detection,
        tokens=len(tokens),
        tokens_by_zone={z: by_zone[z] for z in Zone},
    )
    fps = fingerprints(stream, positions, settings.fingerprint.k, settings.fingerprint.w)
    return IndexedDocument(doc_id, matched, fps, stats)


def index_pdf(
    pdf: Path, doc_id: str, settings: Settings, password: str | None = None
) -> IndexedDocument:
    """Extract ``pdf`` through the quality gate and index it; raises ``PlagcheckError``."""
    return index_document(doc_id, extract_checked(pdf, settings, password), settings)


# ----------------------------------------------------------------------------- serialization


def document_to_dict(doc: IndexedDocument) -> dict[str, Any]:
    """JSON-ready form of an indexed corpus document (cache files)."""
    st = doc.stats
    return {
        "doc_id": doc.doc_id,
        "stats": {
            "pages": st.pages,
            "pages_without_text": st.pages_without_text,
            "extractor": st.extractor.value,
            "code_detection": st.code_detection.value,
            "tokens": st.tokens,
            "tokens_by_zone": {z.value: n for z, n in st.tokens_by_zone.items()},
        },
        "sentences": [
            [list(s.positions), list(s.tokens), s.page, s.zone.value, s.sent_hash, s.text]
            for s in doc.sentences
        ],
        "fingerprints": [[fp.hash, fp.pos] for fp in doc.fingerprints],
    }


def document_from_dict(data: dict[str, Any], doc_id: str | None = None) -> IndexedDocument:
    """Inverse of ``document_to_dict``; ``doc_id`` overrides the stored id."""
    st = data["stats"]
    stats = DocumentStats(
        pages=st["pages"],
        pages_without_text=st["pages_without_text"],
        extractor=Extractor(st["extractor"]),
        code_detection=CodeDetection(st["code_detection"]),
        tokens=st["tokens"],
        tokens_by_zone={Zone(z): n for z, n in st["tokens_by_zone"].items()},
    )
    sentences = tuple(
        IndexedSentence(tuple(pos), tuple(tok), page, Zone(zone), sent_hash, text)
        for pos, tok, page, zone, sent_hash, text in data["sentences"]
    )
    fps = tuple(Fingerprint(h, p) for h, p in data["fingerprints"])
    return IndexedDocument(doc_id or data["doc_id"], sentences, fps, stats)
