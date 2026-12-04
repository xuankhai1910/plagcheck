"""CandidateRetriever protocol and InMemoryRetriever: DF filter, minimum shared hashes, top-K
(ARCHITECTURE.md §4.2).

``exclude`` names corpus documents to leave out of one query: they are never candidates, and
their own hashes and sentences do not count in the document frequencies (leave-one-out). A
query never changes the retriever: the document being checked is not part of the corpus.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Protocol

from plagcheck.config import RetrievalSettings
from plagcheck.engine.models import Fingerprint, IndexedDocument

NO_EXCLUSION: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Candidate:
    """A corpus document sharing fingerprints with the query.

    ``shared`` counts distinct shared hashes kept by the DF filter; ``pairs`` are the
    ``(query pos, corpus pos)`` of every shared fingerprint occurrence, sorted.
    """

    doc_id: str
    shared: int
    pairs: tuple[tuple[int, int], ...]


class CandidateRetriever(Protocol):
    def corpus_size(self, exclude: frozenset[str] = NO_EXCLUSION) -> int: ...

    def candidates(
        self, fps: Sequence[Fingerprint], exclude: frozenset[str] = NO_EXCLUSION
    ) -> list[Candidate]: ...

    def sentence_df(self, sent_hash: int, exclude: frozenset[str] = NO_EXCLUSION) -> int: ...

    def document(self, doc_id: str) -> IndexedDocument: ...


class InMemoryRetriever:
    """All corpus fingerprints in memory: the reference for the Postgres retriever (M3)."""

    def __init__(self, docs: Iterable[IndexedDocument], settings: RetrievalSettings) -> None:
        self._settings = settings
        docs_by_id: dict[str, IndexedDocument] = {}
        postings: defaultdict[int, list[tuple[str, int]]] = defaultdict(list)
        hash_sets: dict[str, frozenset[int]] = {}
        sentence_sets: dict[str, frozenset[int]] = {}
        for doc in docs:
            if doc.doc_id in docs_by_id:
                raise ValueError(f"duplicate corpus document {doc.doc_id}")
            docs_by_id[doc.doc_id] = doc
            for fp in doc.fingerprints:
                postings[fp.hash].append((doc.doc_id, fp.pos))
            hash_sets[doc.doc_id] = frozenset(fp.hash for fp in doc.fingerprints)
            sentence_sets[doc.doc_id] = frozenset(s.sent_hash for s in doc.sentences)
        self._docs: Mapping[str, IndexedDocument] = MappingProxyType(docs_by_id)
        self._postings: Mapping[int, tuple[tuple[str, int], ...]] = MappingProxyType(
            {h: tuple(p) for h, p in postings.items()}
        )
        self._hash_sets: Mapping[str, frozenset[int]] = MappingProxyType(hash_sets)
        self._sentence_sets: Mapping[str, frozenset[int]] = MappingProxyType(sentence_sets)
        self._hash_df: Mapping[int, int] = MappingProxyType(
            Counter(h for hashes in hash_sets.values() for h in hashes)
        )
        self._sentence_df: Mapping[int, int] = MappingProxyType(
            Counter(h for hashes in sentence_sets.values() for h in hashes)
        )

    @property
    def doc_ids(self) -> tuple[str, ...]:
        return tuple(self._docs)

    def state(self) -> tuple[object, ...]:
        """Everything a query reads, for tests that prove queries change nothing."""
        return (
            dict(self._postings),
            dict(self._hash_df),
            dict(self._sentence_df),
            dict(self._hash_sets),
            dict(self._sentence_sets),
            tuple(self._docs),
        )

    def _excluded(self, exclude: frozenset[str]) -> frozenset[str]:
        return exclude & self._docs.keys()

    def corpus_size(self, exclude: frozenset[str] = NO_EXCLUSION) -> int:
        return len(self._docs) - len(self._excluded(exclude))

    def hash_df(self, h: int, exclude: frozenset[str] = NO_EXCLUSION) -> int:
        own = sum(1 for d in self._excluded(exclude) if h in self._hash_sets[d])
        return self._hash_df.get(h, 0) - own

    def sentence_df(self, sent_hash: int, exclude: frozenset[str] = NO_EXCLUSION) -> int:
        own = sum(1 for d in self._excluded(exclude) if sent_hash in self._sentence_sets[d])
        return self._sentence_df.get(sent_hash, 0) - own

    def document(self, doc_id: str) -> IndexedDocument:
        return self._docs[doc_id]

    def candidates(
        self, fps: Sequence[Fingerprint], exclude: frozenset[str] = NO_EXCLUSION
    ) -> list[Candidate]:
        """Top-K documents by distinct shared hashes, ties by id (ARCHITECTURE.md §4.2)."""
        limit = self._settings.hash_df_limit(self.corpus_size(exclude))
        shared: defaultdict[str, set[int]] = defaultdict(set)
        pairs: defaultdict[str, list[tuple[int, int]]] = defaultdict(list)
        df_ok: dict[int, bool] = {}
        for fp in fps:
            postings = self._postings.get(fp.hash)
            if postings is None:
                continue
            if fp.hash not in df_ok:
                df_ok[fp.hash] = self.hash_df(fp.hash, exclude) <= limit
            if not df_ok[fp.hash]:
                continue
            for doc_id, pos in postings:
                if doc_id in exclude:
                    continue
                shared[doc_id].add(fp.hash)
                pairs[doc_id].append((fp.pos, pos))
        found = [
            Candidate(d, len(hashes), tuple(sorted(pairs[d])))
            for d, hashes in shared.items()
            if len(hashes) >= self._settings.min_shared_hashes
        ]
        found.sort(key=lambda c: (-c.shared, c.doc_id))
        return found[: self._settings.top_k]
