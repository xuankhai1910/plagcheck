"""index_document() and check_document(): the end-to-end engine flow (ARCHITECTURE.md §4.6).

``index_document`` turns an extraction into the sentences and fingerprints matching needs;
it is used for corpus documents and for the document being checked alike. ``check_document``
matches a document against a retriever and never writes to it: a checked document is never
part of the corpus (ARCHITECTURE.md §1).
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

import structlog

from plagcheck.config import Settings
from plagcheck.engine.align import align_candidate, merge_passages
from plagcheck.engine.boilerplate import Rules, boilerplate_matches, tags
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.fingerprint import fingerprints, shingle_hash
from plagcheck.engine.models import (
    Boilerplate,
    CheckResult,
    CodeDetection,
    DocumentStats,
    ErrorCode,
    ExtractionResult,
    Extractor,
    Fingerprint,
    IndexedDocument,
    IndexedSentence,
    PlagcheckError,
    Sentence,
    Token,
    TokenWords,
    Zone,
)
from plagcheck.engine.normalize import normalize
from plagcheck.engine.retrieval import NO_EXCLUSION, CandidateRetriever
from plagcheck.engine.scoring import score
from plagcheck.engine.segment import segment
from plagcheck.engine.zones import label_zones

log = structlog.get_logger(__name__)

# Bump when extraction, zones, normalization, segmentation or fingerprinting change the index.
# m2.2: ƣ -> ư; m2.3: glued TOC page numbers; m2.4: ð -> đ; m2.5: glued section numbers;
# m2.6: code by content
# m2.7: a front-matter heading starts with a capital (no sample changes zone)
# m2.8: per-page gate (zone unreadable)
# m2.9: boilerplate tags on indexed sentences
# m2.10: boilerplate gap filling adjacent (block >= 2) by default (check results only)
# m2.11: split syllables of pdfplumber words joined (extraction.split_join): token positions move
PIPELINE_VERSION = "m2.11"


def matched_zones(settings: Settings) -> frozenset[Zone]:
    """Zones whose sentences are matched: ``body``, plus ``caption`` when enabled (§4.4)."""
    if settings.filters.include_captions:
        return frozenset({Zone.BODY, Zone.CAPTION})
    return frozenset({Zone.BODY})


def _sentence(
    sentence: Sentence, index_of: dict[Token, int], result: ExtractionResult, rules: Rules
) -> IndexedSentence:
    words: list[int] = []
    for token in sentence.tokens:
        words.extend(i for i in token.words if i not in words)
    tokens = tuple(t.text for t in sentence.tokens)
    text = " ".join(result.words[i].text for i in words)
    return IndexedSentence(
        positions=tuple(index_of[t] for t in sentence.tokens),
        tokens=tokens,
        page=result.words[sentence.tokens[0].words[0]].page,
        zone=sentence.zone,
        sent_hash=shingle_hash(tokens),
        text=text,
        boilerplate=tags(text, len(tokens), rules),
    )


def index_document(doc_id: str, result: ExtractionResult, settings: Settings) -> IndexedDocument:
    """Zones, tokens, sentences and fingerprints of an extraction that passed the gate."""
    return _index(doc_id, result, settings)[0]


def index_with_layout(
    doc_id: str, result: ExtractionResult, settings: Settings
) -> tuple[IndexedDocument, TokenWords]:
    """``index_document`` and the words of every document token (``IndexedSentence.positions``
    index it): the (page, bbox) of each highlighted word (AGENTS.md §2.4). Kept with the check
    only, never cached."""
    doc, tokens = _index(doc_id, result, settings)
    return doc, tuple(tuple(result.words[i] for i in t.words) for t in tokens)


def index_pdf_with_layout(
    pdf: Path, doc_id: str, settings: Settings, password: str | None = None
) -> tuple[IndexedDocument, TokenWords]:
    """``index_pdf`` with the words of every token (``index_with_layout``)."""
    return index_with_layout(doc_id, extract_checked(pdf, settings, password), settings)


def _index(
    doc_id: str, result: ExtractionResult, settings: Settings
) -> tuple[IndexedDocument, list[Token]]:
    labels = label_zones(result, settings.zones, settings.quality)
    tokens, _ = normalize(result.lines, labels.zones)
    sentences = segment(tokens, result.lines, labels.zones)
    index_of = {t: i for i, t in enumerate(tokens)}
    zones = matched_zones(settings)
    rules = Rules.of(settings.boilerplate)
    matched = tuple(_sentence(s, index_of, result, rules) for s in sentences if s.zone in zones)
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
        pages_unreadable=len(labels.stats.unreadable_pages),
    )
    if labels.stats.unreadable_pages:
        log.info("unreadable_pages", doc=doc_id, pages=list(labels.stats.unreadable_pages))
    fps = fingerprints(stream, positions, settings.fingerprint.k, settings.fingerprint.w)
    return IndexedDocument(doc_id, matched, fps, stats), tokens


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
            "pages_unreadable": st.pages_unreadable,
        },
        "sentences": [
            [
                list(s.positions),
                list(s.tokens),
                s.page,
                s.zone.value,
                s.sent_hash,
                s.text,
                sorted(b.value for b in s.boilerplate),
            ]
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
        pages_unreadable=st["pages_unreadable"],
    )
    sentences = tuple(
        IndexedSentence(
            tuple(pos),
            tuple(tok),
            page,
            Zone(zone),
            sent_hash,
            text,
            frozenset(Boilerplate(b) for b in kinds),
        )
        for pos, tok, page, zone, sent_hash, text, kinds in data["sentences"]
    )
    fps = tuple(Fingerprint(h, p) for h, p in data["fingerprints"])
    return IndexedDocument(doc_id or data["doc_id"], sentences, fps, stats)


# ----------------------------------------------------------------------------- check


def check_document(
    check: IndexedDocument,
    retriever: CandidateRetriever,
    settings: Settings,
    exclude: frozenset[str] = NO_EXCLUSION,
) -> CheckResult:
    """Match an indexed document against the corpus behind ``retriever``; read-only on it.

    ``exclude`` leaves corpus documents out of this check (candidates and DF): the document
    itself when it is also in the corpus, or ``exclude_external_ids`` of a request.
    """
    seconds: dict[str, float] = {}
    start = time.perf_counter()
    candidates = retriever.candidates(check.fingerprints, exclude)
    seconds["retrieve"] = time.perf_counter() - start

    start = time.perf_counter()
    matches = []
    for candidate in candidates:
        source = retriever.document(candidate.doc_id)
        matches.extend(align_candidate(check, source, candidate, settings.align))
    passages = merge_passages(matches, settings.align)
    seconds["align"] = time.perf_counter() - start

    start = time.perf_counter()
    common_min = settings.filters.sentence_df_common_min
    with_matches = {m.check_sentence for m in matches}
    common = {
        i
        for i in with_matches
        if retriever.sentence_df(check.sentences[i].sent_hash, exclude) >= common_min
    }
    boilerplate = boilerplate_matches(check, matches, retriever.document, common, settings)
    stats = score(check, matches, passages, common, matched_zones(settings), settings, boilerplate)
    seconds["score"] = time.perf_counter() - start
    result = CheckResult(
        document=check,
        stats=stats,
        matches=tuple(matches),
        passages=tuple(passages),
        corpus_size=retriever.corpus_size(exclude),
        candidates=len(candidates),
        seconds=seconds,
    )
    log.info(
        "check_done",
        doc=check.doc_id,
        corpus_size=result.corpus_size,
        candidates=result.candidates,
        matches=len(matches),
        passages=len(passages),
        common_sentences=len(stats.common_sentences),
        boilerplate_matches=len(stats.boilerplate_matches),
        word_coverage=round(stats.word_coverage, 4),
        sentence_ratio=round(stats.sentence_ratio, 4),
        level=stats.level.value,
        pages_unreadable=check.stats.pages_unreadable,
        seconds={k: round(v, 3) for k, v in seconds.items()},
    )
    return result


# ----------------------------------------------------------------------------- corpus cache


def index_key(pdf: Path, settings: Settings) -> str:
    """Cache key of an indexed corpus file: its bytes, the pipeline version and every setting
    that changes the index (extraction, gate, zones, fingerprint, matched zones, boilerplate
    tags; not the boilerplate switches, which apply when scoring)."""
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    params = {
        "version": PIPELINE_VERSION,
        "extraction": settings.extraction.model_dump(mode="json"),
        "quality": settings.quality.model_dump(mode="json"),
        "limits": settings.limits.model_dump(mode="json"),
        "zones": settings.zones.model_dump(mode="json"),
        "fingerprint": settings.fingerprint.model_dump(mode="json"),
        "include_captions": settings.filters.include_captions,
        "boilerplate": settings.boilerplate.index_part(),
    }
    blob = json.dumps(params, sort_keys=True).encode("utf-8")
    return f"{digest}-{hashlib.sha256(blob).hexdigest()[:16]}"


def index_corpus_file(
    pdf: Path, doc_id: str, settings: Settings, cache_dir: Path | None
) -> IndexedDocument:
    """``index_pdf`` with an on-disk cache of corpus documents (and of their rejections).

    Only corpus files go through here: a checked document is never cached.
    """
    path = cache_dir / f"{index_key(pdf, settings)}.json" if cache_dir else None
    if path is not None and path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if "error_code" in data:
            raise PlagcheckError(ErrorCode(data["error_code"]), data["reason"])
        return document_from_dict(data, doc_id)
    try:
        doc = index_pdf(pdf, doc_id, settings)
    except PlagcheckError as exc:
        if path is not None and exc.error_code is not ErrorCode.INTERNAL:
            path.parent.mkdir(parents=True, exist_ok=True)
            error = {"error_code": exc.error_code.value, "reason": exc.reason}
            path.write_text(json.dumps(error), encoding="utf-8")
        raise
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document_to_dict(doc)), encoding="utf-8")
    return doc
