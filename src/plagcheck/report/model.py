"""What report.pdf and highlight.pdf show, built once from a check (ARCHITECTURE.md §6).

Both files read the same ``ReportData``, so passage numbers agree: ``[n]`` in the report is
annotation ``[n]`` and bookmark "Đoạn trùng n" in the highlight file.

- Highlighted words are the engine's covered words (``scoring.attribution``): tokens in the LCS
  of a counted match, each credited to one source. Matches on common or boilerplate sentences
  are not highlighted.
- A passage is an engine passage (``Passage``) holding at least one credited word; passages are
  numbered in reading order (page, then sentence).
- Percentages are shown to 0.1 %; the per-source figures are rounded by largest remainder so
  that they add up exactly to the total shown.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from plagcheck.config import Settings
from plagcheck.engine.align import label, matched_offsets
from plagcheck.engine.models import (
    CheckResult,
    IndexedDocument,
    IndexedSentence,
    Level,
    MatchLabel,
    TokenWords,
    Word,
)
from plagcheck.engine.normalize import clean_word
from plagcheck.engine.scoring import attribution

LABELS = {MatchLabel.VERBATIM: "nguyên văn", MatchLabel.NEAR_VERBATIM: "gần nguyên văn"}
LEVELS = {Level.LOW: "thấp", Level.MEDIUM: "trung bình", Level.HIGH: "cao"}
TENTHS = 1000  # percentages to 0.1 %
EN_DASH = chr(0x2013)
OTHER_ID = "other"  # source_id of the 'Nguồn khác' row


@dataclass(frozen=True, slots=True)
class Span:
    """A displayed word and whether it is highlighted."""

    text: str
    hit: bool


@dataclass(frozen=True, slots=True)
class PairView:
    """One counted match of a passage: the check sentence and its source sentence."""

    check_page: int
    source_page: int
    sim: float
    label: MatchLabel
    check: tuple[Span, ...]
    source: tuple[Span, ...]


@dataclass(frozen=True, slots=True)
class PassageView:
    number: int
    source_id: str
    source_label: str  # id, and the file name when known (id, en dash, name)
    color: str
    check_pages: tuple[int, int]
    source_pages: tuple[int, int]
    sim: float  # mean similarity of the pairs, weighted by highlighted words
    label: MatchLabel
    pairs: tuple[PairView, ...]
    words: tuple[Word, ...]  # highlighted words of the check document, in reading order

    @property
    def popup(self) -> str:
        return (
            f"[{self.number}] Nguồn {self.source_label} · "
            f"trang nguồn {_range(self.source_pages)} · {self.sim:.2f} · {LABELS[self.label]}"
        )


@dataclass(frozen=True, slots=True)
class SourceView:
    """A row of the source table: one source, or the 'Nguồn khác' group (``members`` > 1)."""

    source_id: str
    label: str
    color: str
    words: int
    tenths: int  # share of the eligible words, in 0.1 %
    passages: int
    members: int = 1


@dataclass(frozen=True, slots=True)
class ReportData:
    check_id: str
    file_name: str
    created: datetime
    pipeline_version: str
    pages: int
    pages_without_text: int
    pages_unreadable: int
    extractor: str
    sentences: int  # sentences of the matched zones
    eligible_sentences: int
    eligible_words: int
    documents_compared: int
    total_tenths: int
    sentence_ratio: float
    level: Level
    verbatim_tenths: int
    near_verbatim_tenths: int
    high_exclusion: bool
    sources: tuple[SourceView, ...]
    passages: tuple[PassageView, ...]

    @property
    def level_text(self) -> str:
        return LEVELS[self.level]


def pct(tenths: int) -> str:
    """``123`` -> ``"12,3%"`` (Vietnamese decimal comma)."""
    return f"{tenths // 10},{tenths % 10}%"


def _range(pages: tuple[int, int]) -> str:
    lo, hi = pages
    return str(lo) if lo == hi else f"{lo}{EN_DASH}{hi}"


def page_range(pages: tuple[int, int]) -> str:
    return _range(pages)


def largest_remainder(parts: Sequence[int], whole: int, total: int) -> list[int]:
    """``parts`` of ``whole`` in 1/``TENTHS``, rounded so that they add up to ``total``
    (the rounded share of their sum): largest remainder, ties to the earlier part."""
    if not whole or not parts:
        return [0] * len(parts)
    exact = [p * TENTHS / whole for p in parts]
    floors = [int(x) for x in exact]
    left = total - sum(floors)
    order = sorted(range(len(parts)), key=lambda i: (-(exact[i] - floors[i]), i))
    for i in order[: max(left, 0)]:
        floors[i] += 1
    return floors


def _tenths(n: int, whole: int) -> int:
    return round(n * TENTHS / whole) if whole else 0


_HYPHENS = ("-", chr(0x2010), chr(0x00AD))  # hyphen-minus, hyphen, soft hyphen


def joined(parts: Sequence[str]) -> str:
    """Displayed form of the words of one token: cleaned (NFC, ligatures expanded), a word
    broken by a line-end hyphen joined without its hyphen."""
    cleaned = [clean_word(p) for p in parts]
    return "".join(
        c[:-1] if k < len(cleaned) - 1 and c.endswith(_HYPHENS) else c
        for k, c in enumerate(cleaned)
    )


def display_words(sentence: IndexedSentence) -> list[str]:
    """One displayed word per token of a sentence (``IndexedSentence.text`` holds the words of
    its tokens). A token from a word broken by a line-end hyphen has two words: when there are
    more words than tokens, a word ending with a hyphen is joined to the next one."""
    words = sentence.text.split()
    n = len(sentence.tokens)
    out: list[str] = []
    i = 0
    while i < len(words):
        parts = [words[i]]
        extra = (len(words) - i) - (n - len(out))
        if extra > 0 and words[i].endswith(_HYPHENS) and i + 1 < len(words):
            parts.append(words[i + 1])
            i += 1
        out.append(joined(parts))
        i += 1
    if len(out) != n:  # unexpected layout: show the words, highlight by position
        out = ([joined([w]) for w in words] + [""] * n)[:n]
    return out


def _spans(words: Sequence[str], hits: set[int]) -> tuple[Span, ...]:
    return tuple(Span(w, k in hits) for k, w in enumerate(words) if w)


def build(
    result: CheckResult,
    layout: TokenWords,
    source_of: Callable[[str], IndexedDocument],
    settings: Settings,
    file_name: str,
    created: datetime,
    pipeline_version: str,
    names: Mapping[str, str] | None = None,
) -> ReportData:
    """Report of one check. ``layout`` is the check document's ``TokenWords``; ``names``:
    file name of a corpus id, shown next to it (report.pdf and highlight.pdf only)."""
    names = names or {}

    def shown(doc_id: str) -> str:
        name = names.get(doc_id)
        return f"{doc_id} {EN_DASH} {name}" if name else doc_id

    doc, st = result.document, result.stats
    common = set(st.common_sentences)
    boilerplate = set(st.boilerplate_matches)
    owner = attribution(doc, result.matches, common, settings, boilerplate)
    palette, other = settings.report.palette, settings.report.other_color
    # the largest sources get a color each, the others share the 'Nguồn khác' gray
    named, grouped = st.sources[: len(palette)], st.sources[len(palette) :]
    color = {s.source_id: palette[i] for i, s in enumerate(named)}

    raw: list[tuple[tuple[int, int], PassageView]] = []
    for passage in result.passages:
        pairs: list[PairView] = []
        words: list[tuple[int, Word]] = []
        weighted = 0.0
        credited = 0
        for m in passage.matches:
            hits = {o for o in m.matched if owner.get((m.check_sentence, o)) == m}
            if not hits:
                continue
            q = doc.sentences[m.check_sentence]
            src = source_of(m.source_id).sentences[m.source_sentence]
            check_words = [
                joined([w.text for w in layout[q.positions[k]]]) for k in range(len(q.tokens))
            ]
            source_hits = set(matched_offsets(src.tokens, [q.tokens[k] for k in m.matched]))
            pairs.append(
                PairView(
                    q.page,
                    src.page,
                    m.sim,
                    m.label,
                    _spans(check_words, hits),
                    _spans(display_words(src), source_hits),
                )
            )
            for k in sorted(hits):
                pos = q.positions[k]
                words.extend((pos, w) for w in layout[pos])
            weighted += m.sim * len(hits)
            credited += len(hits)
        if not pairs:
            continue
        sim = weighted / credited
        first_page = words[0][1].page
        key = (first_page, passage.matches[0].check_sentence)
        raw.append(
            (
                key,
                PassageView(
                    0,
                    passage.source_id,
                    shown(passage.source_id),
                    color.get(passage.source_id, other),
                    (min(p.check_page for p in pairs), max(p.check_page for p in pairs)),
                    (min(p.source_page for p in pairs), max(p.source_page for p in pairs)),
                    sim,
                    label(sim, settings.align) or MatchLabel.NEAR_VERBATIM,
                    tuple(pairs),
                    tuple(w for _, w in sorted(words, key=lambda pw: pw[0])),
                ),
            )
        )
    raw.sort(key=lambda kv: (kv[0], kv[1].source_id))
    passages = tuple(
        PassageView(
            n,
            p.source_id,
            p.source_label,
            p.color,
            p.check_pages,
            p.source_pages,
            p.sim,
            p.label,
            p.pairs,
            p.words,
        )
        for n, (_, p) in enumerate(raw, start=1)
    )

    total = _tenths(st.matched_words, st.eligible_words)
    counts = {s.source_id: 0 for s in st.sources}
    for p in passages:
        counts[p.source_id] = counts.get(p.source_id, 0) + 1
    rows = [
        (s.source_id, shown(s.source_id), color[s.source_id], s.words, counts[s.source_id], 1)
        for s in named
    ]
    if grouped:
        rows.append(
            (
                OTHER_ID,
                f"Nguồn khác ({len(grouped)} nguồn)",
                other,
                sum(s.words for s in grouped),
                sum(counts[s.source_id] for s in grouped),
                len(grouped),
            )
        )
    shares = largest_remainder([row[3] for row in rows], st.eligible_words, total)
    sources = tuple(
        SourceView(i, lab, c, w, t, n, k)
        for (i, lab, c, w, n, k), t in zip(rows, shares, strict=True)
    )
    verbatim, near = largest_remainder(
        [st.verbatim_words, st.near_verbatim_words], st.eligible_words, total
    )
    return ReportData(
        check_id=doc.doc_id,
        file_name=file_name if doc.doc_id not in names else shown(doc.doc_id),
        created=created,
        pipeline_version=pipeline_version,
        pages=doc.stats.pages,
        pages_without_text=doc.stats.pages_without_text,
        pages_unreadable=doc.stats.pages_unreadable,
        extractor=doc.stats.extractor.value,
        sentences=len(doc.sentences),
        eligible_sentences=st.eligible_sentences,
        eligible_words=st.eligible_words,
        documents_compared=result.corpus_size,
        total_tenths=total,
        sentence_ratio=st.sentence_ratio,
        level=st.level,
        verbatim_tenths=verbatim,
        near_verbatim_tenths=near,
        high_exclusion=st.high_exclusion,
        sources=sources,
        passages=passages,
    )
