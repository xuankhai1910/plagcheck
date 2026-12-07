"""IndexedDocument built from plain token lists, for matching tests without PDFs."""

from __future__ import annotations

from collections.abc import Sequence

from plagcheck.config import Settings
from plagcheck.engine.boilerplate import Rules, tags
from plagcheck.engine.fingerprint import fingerprints, shingle_hash
from plagcheck.engine.models import (
    CodeDetection,
    DocumentStats,
    Extractor,
    IndexedDocument,
    IndexedSentence,
    Zone,
)

SETTINGS = Settings(_env_file=None)


def make_doc(
    doc_id: str,
    sentences: Sequence[str | Sequence[str]],
    *,
    page_size: int = 10,
    settings: Settings = SETTINGS,
) -> IndexedDocument:
    """One body sentence per item (a string is split on spaces); ``page_size`` sentences a page.
    Boilerplate tags as the pipeline sets them (the text is the tokens joined by spaces)."""
    rules = Rules.of(settings.boilerplate)
    built: list[IndexedSentence] = []
    pos = 0
    for n, sentence in enumerate(sentences):
        tokens = tuple(sentence.split() if isinstance(sentence, str) else sentence)
        built.append(
            IndexedSentence(
                positions=tuple(range(pos, pos + len(tokens))),
                tokens=tokens,
                page=1 + n // page_size,
                zone=Zone.BODY,
                sent_hash=shingle_hash(tokens),
                text=" ".join(tokens),
                boilerplate=tags(" ".join(tokens), len(tokens), rules),
            )
        )
        pos += len(tokens)
    stream = [t for s in built for t in s.tokens]
    fps = fingerprints(stream, range(len(stream)), settings.fingerprint.k, settings.fingerprint.w)
    stats = DocumentStats(
        pages=1 + (len(sentences) - 1) // page_size if sentences else 0,
        pages_without_text=0,
        extractor=Extractor.PDFPLUMBER,
        code_detection=CodeDetection.FONT,
        tokens=len(stream),
        tokens_by_zone={z: (len(stream) if z is Zone.BODY else 0) for z in Zone},
    )
    return IndexedDocument(doc_id, tuple(built), fps, stats)
