"""Synthetic plagiarism set (``make plag-set``, PLAN M2 task 9).

Eight PDFs, two per copy type, built from the indexed samples:
  verbatim    3-8 consecutive sentences of one corpus sample, unchanged
  light_edit  the same, each sentence edited on 10-25% of its syllables (word substitutions,
              function words deleted or inserted); the measured edit ratio is in the truth
  paraphrase  rule-based rewording (no LLM): clauses swapped around a comma, 30-50% of the
              syllables edited, sentences split or merged; v1 is expected to miss most of it
  mixed       2-3 corpus samples interleaved, sentences shuffled, verbatim or light-edited
At least 60% of each document's sentences are original text: consecutive sentences of a
held-out sample (S15, S17, S25, M2-Q1) that is not in the corpus. Copied passages sit in the
middle of the document, never at its start or end.

Copy sources are body sentences of >= 8 tokens that the cross-check rules call plain (no
heading, table of contents, use-case step or thanks), that match no other corpus sample (so the
source is unique), whose characters are all standard and most tokens valid syllables, and that
end with final punctuation: the set measures matching, not extraction (M2-Q2).

The generation is a pure function of the indexed samples and the seed. The truth JSON carries
ids, sentence indices, pages, ratios and the seed, never text; ``eval_plagiarism`` regenerates
the text and refuses to run if the pipeline version or the token hash differs. One set per seed
of ``Settings.evaluation.plag_seeds`` (or ``--seed``): PDFs and truth go to
``eval/datasets/plag-m2.11/<seed>/`` (``PLAG_SETS``; git-ignored: they hold sample text).
Docker image only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import structlog
from rapidfuzz.distance import Indel, Levenshtein

from eval.char_scan import is_standard
from eval.cross_check import PLAIN, kind
from eval.gate_check import EXIT_UNKNOWN_SAMPLES, UnknownSamplesError, sample_files
from plagcheck.config import Settings
from plagcheck.engine.extract.quality import TokenKind, classify, extract_checked, split_pairs
from plagcheck.engine.models import IndexedDocument, IndexedSentence, PlagcheckError
from plagcheck.engine.normalize import clean_word, normalize, token_text
from plagcheck.engine.pipeline import (
    PIPELINE_VERSION,
    check_document,
    index_corpus_file,
    index_document,
)
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.engine.zones import label_zones

log = structlog.get_logger()
EXIT_OK, EXIT_ROUND_TRIP = 0, 1

SEED = 20261204
HELD_OUT = ("S15", "S17", "S25")
# (document id, copy type, style): one LaTeX-like document without space characters.
DOCUMENTS = (
    ("P01", "verbatim", "word"),
    ("P02", "verbatim", "latex"),
    ("P03", "light_edit", "word"),
    ("P04", "light_edit", "word"),
    ("P05", "paraphrase", "word"),
    ("P06", "paraphrase", "word"),
    ("P07", "mixed", "word"),
    ("P08", "mixed", "word"),
)
COPY_TYPES = ("verbatim", "light_edit", "paraphrase", "mixed")
ORIGINAL = "original"
PASSAGES_PER_DOC = 4
MIN_ORIGINALS = 80  # long enough (6+ pages) for the running header to be a header (>= 3 pages)
PASSAGE_SIZE = (3, 8)
MIXED_SOURCES = (2, 3)
LIGHT_EDIT_BAND = (0.10, 0.25)
PARAPHRASE_BAND = (0.30, 0.50)
MIN_ORIGINAL_SHARE = 0.60
# Sets of the current pipeline. eval/datasets/plag/ keeps the m2.10 sets of the demo (seed
# 20261204 is frozen: DECISIONS 2026-12-08); a version that changes the token stream gets its own.
PLAG_SETS = Path("eval/datasets/plag-m2.11")
MIN_VALID_SHARE = 0.9  # tokens of a copy source that are valid syllables
FINAL = (".", "?", "!")
ROUND_TRIP_MIN = 0.95  # share of a truth sentence's tokens found in the re-extracted PDF

# Hand-written substitutions (phrase -> replacement), applied word-wise on lower-case words.
LIGHT_SUBSTITUTIONS: dict[str, str] = {
    "sử dụng": "dùng",
    "nhằm": "để",
    "các": "những",
    "rất": "khá",
    "nhiều": "lắm",
    "giúp": "hỗ trợ",
    "thực hiện": "làm",
    "cung cấp": "đưa ra",
    "quản lý": "điều hành",
    "người dùng": "người sử dụng",
    "hiện nay": "ngày nay",
    "tuy nhiên": "nhưng",
    "ngoài ra": "bên cạnh đó",
    "đồng thời": "cùng lúc",
    "bao gồm": "gồm",
    "cho phép": "giúp",
    "thông tin": "dữ liệu",
    "nhanh chóng": "nhanh",
    "dễ dàng": "đơn giản",
    "khi": "lúc",
}
PARAPHRASE_SUBSTITUTIONS: dict[str, str] = {
    **LIGHT_SUBSTITUTIONS,
    "hệ thống": "phần mềm",
    "xây dựng": "phát triển",
    "ứng dụng": "chương trình",
    "dữ liệu": "số liệu",
    "chức năng": "tính năng",
    "phương pháp": "cách thức",
    "nghiên cứu": "tìm hiểu",
    "kết quả": "thành quả",
    "mục tiêu": "đích đến",
    "vấn đề": "câu chuyện",
    "quan trọng": "then chốt",
    "phát triển": "mở rộng",
    "khách hàng": "người mua",
    "sản phẩm": "mặt hàng",
    "trang web": "website",
    "lập trình": "viết mã",
    "công nghệ": "kỹ thuật",
    "hiệu quả": "tốt",
    "đơn giản": "dễ",
    "tạo": "lập",
}
FUNCTION_WORDS = ("thì", "là", "đã", "được", "sẽ", "cũng", "rất", "đều", "những", "của", "mà")
INSERTS = ("thì", "cũng", "đã", "rất", "thực sự", "nói chung", "về cơ bản")


# ----------------------------------------------------------------------------- tokens


def tokens_of(text: str) -> list[str]:
    """Engine tokens of ``text``: one normalized token per word, punctuation-only words dropped
    (as ``normalize`` does without line-end hyphens)."""
    out = []
    for word in text.split():
        token = token_text(clean_word(word))
        if token is not None:
            out.append(token)
    return out


def edit_ratio(original: str, edited: str) -> float:
    """Syllable-level Levenshtein distance divided by the original length."""
    a, b = tokens_of(original), tokens_of(edited)
    return Levenshtein.distance(a, b) / len(a) if a else 0.0


# ----------------------------------------------------------------------------- samples


@dataclass(frozen=True, slots=True)
class Split:
    """The 22-sample corpus, the held-out samples and the sentences that make a source unique
    (``shared``: corpus sentences matching another corpus sample) or an original common
    (``common``: held-out sentences matching the corpus)."""

    corpus: dict[str, IndexedDocument]
    held: dict[str, IndexedDocument]
    shared: frozenset[tuple[str, int]]
    common: frozenset[tuple[str, int]]


def split_samples(
    docs: dict[str, IndexedDocument], settings: Settings, held_out: Sequence[str] = HELD_OUT
) -> Split:
    corpus = {k: v for k, v in docs.items() if k not in held_out}
    held = {k: docs[k] for k in held_out if k in docs}
    retriever = InMemoryRetriever(corpus.values(), settings.retrieval)
    shared: set[tuple[str, int]] = set()
    for doc_id, doc in corpus.items():
        for m in check_document(doc, retriever, settings, frozenset({doc_id})).matches:
            shared.update({(doc_id, m.check_sentence), (m.source_id, m.source_sentence)})
    common = {
        (doc_id, m.check_sentence)
        for doc_id, doc in held.items()
        for m in check_document(doc, retriever, settings).matches
    }
    return Split(corpus, held, frozenset(shared), frozenset(common))


def load_samples(files: dict[str, Path], settings: Settings, cache: Path | None) -> Split:
    docs: dict[str, IndexedDocument] = {}
    for doc_id in sorted(files, key=lambda i: int(i[1:])):
        try:
            docs[doc_id] = index_corpus_file(files[doc_id], doc_id, settings, cache)
        except PlagcheckError:
            continue  # rejected by the gate
    return split_samples(docs, settings)


def is_copy_source(doc_id: str, index: int, s: IndexedSentence, split: Split, minimum: int) -> bool:
    text = s.text.strip()
    if len(s.tokens) < minimum or not text.endswith(FINAL) or (doc_id, index) in split.shared:
        return False
    if kind(s, s) != PLAIN or not all(is_standard(ch) for ch in text):
        return False
    words = text.split()
    if split_pairs(words):  # a split syllable the extraction did not join (S17: findings)
        return False
    valid = sum(classify(w) is TokenKind.VALID for w in words)
    return valid >= MIN_VALID_SHARE * len(words)


def source_runs(split: Split, minimum: int) -> dict[str, list[list[int]]]:
    """Maximal runs of consecutive copy-source sentences per corpus sample."""
    runs: dict[str, list[list[int]]] = {}
    for doc_id in sorted(split.corpus, key=lambda i: int(i[1:])):
        doc, current, found = split.corpus[doc_id], [], []
        for i, s in enumerate(doc.sentences):
            if is_copy_source(doc_id, i, s, split, minimum):
                current.append(i)
            else:
                if current:
                    found.append(current)
                current = []
        if current:
            found.append(current)
        runs[doc_id] = found
    return runs


# ----------------------------------------------------------------------------- edits


def _phrases(words: list[str], table: dict[str, str]) -> list[tuple[int, int, str]]:
    """(start, length, replacement) of every substitutable phrase of plain lower-case words."""
    found = []
    for n in (2, 1):
        for i in range(len(words) - n + 1):
            chunk = words[i : i + n]
            if any(not w.isalpha() for w in chunk):
                continue
            key = " ".join(w.lower() for w in chunk)
            if key in table:
                found.append((i, n, table[key]))
    return found


def _edit_once(words: list[str], table: dict[str, str], rng: random.Random) -> list[str]:
    ops = ["sub", "sub", "del", "ins"]
    rng.shuffle(ops)
    for op in ops:
        if op == "sub" and (found := _phrases(words, table)):
            i, n, repl = rng.choice(found)
            if i == 0 and words[0][:1].isupper():
                repl = repl[:1].upper() + repl[1:]
            return [*words[:i], *repl.split(), *words[i + n :]]
        if op == "del":
            spots = [i for i, w in enumerate(words[1:-1], 1) if w.lower() in FUNCTION_WORDS]
            if spots:
                i = rng.choice(spots)
                return words[:i] + words[i + 1 :]
        if op == "ins" and len(words) > 2:
            i = rng.randrange(1, len(words) - 1)
            return [*words[:i], *rng.choice(INSERTS).split(), *words[i:]]
    return words


def edit_to_band(
    text: str, band: tuple[float, float], table: dict[str, str], rng: random.Random
) -> tuple[str, float] | None:
    """``text`` edited until its edit ratio falls inside ``band``; None after 50 attempts."""
    low, high = band
    for _ in range(50):
        words = text.split()
        for _ in range(4 * len(words)):
            ratio = edit_ratio(text, " ".join(words))
            if ratio >= low:
                break
            words = _edit_once(words, table, rng)
        edited = " ".join(words)
        ratio = edit_ratio(text, edited)
        if low <= ratio <= high:
            return edited, ratio
    return None


def swap_clauses(text: str) -> str | None:
    """``A, B.`` -> ``B, a.``: the clauses around the first comma swapped."""
    m = re.match(r"^(?P<a>[^,]{12,}),\s+(?P<b>[^,]{12,}?)(?P<end>[.?!]+)$", text.strip())
    if not m:
        return None
    a, b = m["a"], m["b"]
    a = a[:1].lower() + a[1:] if not a[:2].isupper() else a
    return f"{b[:1].upper()}{b[1:]}, {a}{m['end']}"


def split_at_comma(text: str) -> tuple[str, str] | None:
    m = re.match(r"^(?P<a>[^,]{25,}),\s+(?P<b>.{25,})$", text.strip())
    if not m:
        return None
    b = m["b"]
    return f"{m['a']}.", f"{b[:1].upper()}{b[1:]}"


# ----------------------------------------------------------------------------- spec


@dataclass(frozen=True, slots=True)
class SpecSentence:
    """One sentence of a synthetic document. ``text`` never leaves memory: the truth file keeps
    everything else."""

    text: str
    kind: str  # ORIGINAL or a copy type
    sources: tuple[tuple[str, int], ...] = ()  # (corpus id, sentence index)
    edit_ratio: float = 0.0
    held: tuple[str, int] | None = None  # (held-out id, sentence index) of an original
    original_kind: str | None = None  # cross-check kind of an original
    common: bool = False  # an original that matches the corpus

    @property
    def tokens(self) -> list[str]:
        return tokens_of(self.text)


@dataclass(slots=True)
class DocSpec:
    doc_id: str
    copy_type: str
    style: str
    held_id: str
    paragraphs: list[list[SpecSentence]] = field(default_factory=list)

    @property
    def sentences(self) -> list[SpecSentence]:
        return [s for p in self.paragraphs for s in p]

    def token_hash(self) -> str:
        stream = "\n".join(" ".join(s.tokens) for s in self.sentences)
        return hashlib.sha256(stream.encode("utf-8")).hexdigest()


def _text(split: Split, doc_id: str, index: int) -> str:
    return split.corpus[doc_id].sentences[index].text.strip()


def _passage(
    split: Split, runs: dict[str, list[list[int]]], used: set[str], size: int, rng: random.Random
) -> tuple[str, list[int]] | None:
    """``size`` consecutive copy sources of one corpus sample not used yet in this document."""
    choices = [
        (doc_id, run)
        for doc_id in sorted(runs, key=lambda i: int(i[1:]))
        if doc_id not in used
        for run in runs[doc_id]
        if len(run) >= size
    ]
    if not choices:
        return None
    doc_id, run = rng.choice(choices)
    start = rng.randrange(0, len(run) - size + 1)
    return doc_id, run[start : start + size]


def _copied(
    copy_type: str, split: Split, doc_id: str, indices: list[int], rng: random.Random
) -> list[SpecSentence] | None:
    out: list[SpecSentence] = []
    if copy_type == "verbatim":
        return [SpecSentence(_text(split, doc_id, i), copy_type, ((doc_id, i),)) for i in indices]
    if copy_type == "light_edit":
        for i in indices:
            edited = edit_to_band(
                _text(split, doc_id, i), LIGHT_EDIT_BAND, LIGHT_SUBSTITUTIONS, rng
            )
            if edited is None:
                return None
            out.append(SpecSentence(edited[0], copy_type, ((doc_id, i),), edited[1]))
        return out
    # paraphrase: clause swap, 30-50% edits, then split or merge
    rewritten: list[SpecSentence] = []
    for i in indices:
        original = _text(split, doc_id, i)
        base = original
        swapped = swap_clauses(original) if rng.random() < 0.4 else None
        if swapped is not None and edit_ratio(original, swapped) <= PARAPHRASE_BAND[1]:
            base = swapped
        text = base
        for _ in range(50):
            candidate = edit_to_band(base, PARAPHRASE_BAND, PARAPHRASE_SUBSTITUTIONS, rng)
            if candidate is not None and (
                PARAPHRASE_BAND[0] <= edit_ratio(original, candidate[0]) <= PARAPHRASE_BAND[1]
            ):
                text = candidate[0]
                break
        else:
            return None
        rewritten.append(SpecSentence(text, copy_type, ((doc_id, i),), edit_ratio(original, text)))
    j = 0
    while j < len(rewritten):
        s = rewritten[j]
        roll = rng.random()
        if roll < 0.25 and j + 1 < len(rewritten):
            nxt = rewritten[j + 1]
            merged = f"{s.text.rstrip('.?!')}, {nxt.text[:1].lower()}{nxt.text[1:]}"
            ratio = (s.edit_ratio + nxt.edit_ratio) / 2
            out.append(SpecSentence(merged, copy_type, s.sources + nxt.sources, ratio))
            j += 2
            continue
        if roll < 0.5 and (halves := split_at_comma(s.text)) is not None:
            out.extend(SpecSentence(h, copy_type, s.sources, s.edit_ratio) for h in halves)
        else:
            out.append(s)
        j += 1
    return out


def _mixed(
    split: Split, runs: dict[str, list[list[int]]], used: set[str], rng: random.Random
) -> list[SpecSentence] | None:
    n_sources = rng.randint(*MIXED_SOURCES)
    parts: list[SpecSentence] = []
    for _ in range(n_sources):
        found = _passage(split, runs, used, rng.randint(2, 3), rng)
        if found is None:
            return None
        doc_id, indices = found
        used.add(doc_id)
        for i in indices:
            text = _text(split, doc_id, i)
            if rng.random() < 0.5:
                edited = edit_to_band(text, LIGHT_EDIT_BAND, LIGHT_SUBSTITUTIONS, rng)
                if edited is not None:
                    parts.append(SpecSentence(edited[0], "mixed", ((doc_id, i),), edited[1]))
                    continue
            parts.append(SpecSentence(text, "mixed", ((doc_id, i),)))
    rng.shuffle(parts)
    return parts


def _originals(split: Split, held_id: str, count: int, rng: random.Random) -> list[SpecSentence]:
    doc = split.held[held_id]
    start = rng.randrange(0, max(1, len(doc.sentences) - count))
    out = []
    for i in range(start, min(len(doc.sentences), start + count)):
        s = doc.sentences[i]
        if split_pairs(s.text.split()):
            continue  # drawn as is, a split syllable shows in the PDF ("c ần", findings/demo.md 2)
        out.append(
            SpecSentence(
                s.text.strip(),
                ORIGINAL,
                held=(held_id, i),
                original_kind=kind(s, s),
                common=(held_id, i) in split.common,
            )
        )
    return out


def _paragraphs(sentences: Sequence[SpecSentence], rng: random.Random) -> list[list[SpecSentence]]:
    """Groups of 3-5 sentences; a sentence without final punctuation (a heading) stands alone."""
    out: list[list[SpecSentence]] = []
    current: list[SpecSentence] = []
    size = rng.randint(3, 5)
    for s in sentences:
        if not s.text.endswith(FINAL):
            if current:
                out.append(current)
            out.append([s])
            current, size = [], rng.randint(3, 5)
            continue
        current.append(s)
        if len(current) >= size:
            out.append(current)
            current, size = [], rng.randint(3, 5)
    if current:
        out.append(current)
    return out


def build_spec(
    doc_id: str,
    copy_type: str,
    style: str,
    held_id: str,
    split: Split,
    settings: Settings,
    rng: random.Random,
) -> DocSpec:
    runs = source_runs(split, settings.align.min_sentence_tokens)
    for _ in range(200):
        used: set[str] = set()
        passages: list[list[SpecSentence]] = []
        for _ in range(PASSAGES_PER_DOC):
            if copy_type == "mixed":
                found_mixed = _mixed(split, runs, used, rng)
                if found_mixed is None:
                    break
                passages.append(found_mixed)
                continue
            found = _passage(split, runs, used, rng.randint(*PASSAGE_SIZE), rng)
            if found is None:
                break
            source_id, indices = found
            copied = _copied(copy_type, split, source_id, indices, rng)
            if copied is None:
                break
            used.add(source_id)
            passages.append(copied)
        if len(passages) == PASSAGES_PER_DOC:
            break
    else:
        raise RuntimeError(f"{doc_id}: not enough copy sources")
    n_copied = sum(len(p) for p in passages)
    n_original = max(
        MIN_ORIGINALS, int(n_copied * MIN_ORIGINAL_SHARE / (1 - MIN_ORIGINAL_SHARE)) + 1
    )
    originals = _originals(split, held_id, n_original, rng)
    # Original text before, between and after the passages: copies always mid-document.
    cuts = sorted(rng.sample(range(2, len(originals) - 1), PASSAGES_PER_DOC))
    spec = DocSpec(doc_id, copy_type, style, held_id)
    previous = 0
    for cut, passage in zip(cuts, passages, strict=True):
        spec.paragraphs.extend(_paragraphs(originals[previous:cut], rng))
        spec.paragraphs.append(passage)
        previous = cut
    spec.paragraphs.extend(_paragraphs(originals[previous:], rng))
    return spec


def build_specs(split: Split, settings: Settings, seed: int = SEED) -> list[DocSpec]:
    rng = random.Random(seed)
    held = [h for h in HELD_OUT if h in split.held]
    return [
        build_spec(doc_id, copy_type, style, held[n % len(held)], split, settings, rng)
        for n, (doc_id, copy_type, style) in enumerate(DOCUMENTS)
    ]


# ----------------------------------------------------------------------------- PDF and truth


def write_pdf(spec: DocSpec, path: Path) -> list[int]:
    """Draw the document; return the page of the first word of every sentence."""
    from tests.fixtures.make_pdfs import BODY_SIZE, LEADING, Truth, Writer, _canvas, register_fonts

    fonts = register_fonts()
    truth = Truth(path.stem, "latex" if spec.style == "latex" else "word", None, fonts)
    w = Writer(_canvas(path), truth.style or "word", truth, decorate=True)
    pages: list[int] = []
    for paragraph in spec.paragraphs:
        starts: dict[int, int] = {}  # word index in the paragraph -> sentence position
        words: list[str] = []
        for s in paragraph:
            starts[len(words)] = len(pages) + len(starts)
            words.extend(s.text.split())
        found: dict[int, int] = {}
        count = 0
        for line in w.wrap(" ".join(words), "Serif", BODY_SIZE):
            w.text_line(line, "body")
            n = len(line.split())
            for k in range(count, count + n):
                if k in starts:
                    found[starts[k]] = w.page
            count += n
        pages.extend(found[k] for k in sorted(found))
        w._new_line(LEADING * 0.5)  # paragraph gap
    w.finish()
    return pages


def truth_of(
    spec: DocSpec, pages: list[int], split: Split, settings: Settings, seed: int = SEED
) -> dict[str, object]:
    def source_page(doc_id: str, index: int) -> int:
        return split.corpus[doc_id].sentences[index].page

    return {
        "doc_id": spec.doc_id,
        "copy_type": spec.copy_type,
        "style": spec.style,
        "held_out": spec.held_id,
        "seed": seed,
        "pipeline_version": PIPELINE_VERSION,
        # the set depends on matching too (shared / common sentences): eval rebuilds it with these
        "generator_align": settings.align.model_dump(),
        "token_sha256": spec.token_hash(),
        "sentences": [
            {
                "i": n,
                "kind": s.kind,
                "page": page,
                "tokens": len(s.tokens),
                "sources": [
                    {"doc": d, "sentence": i, "page": source_page(d, i)} for d, i in s.sources
                ],
                "edit_ratio": round(s.edit_ratio, 4),
                "held": {"doc": s.held[0], "sentence": s.held[1]} if s.held else None,
                "original_kind": s.original_kind,
                "common": s.common,
            }
            for n, (s, page) in enumerate(zip(spec.sentences, pages, strict=True))
        ],
    }


# ----------------------------------------------------------------------------- round trip


@dataclass(frozen=True, slots=True)
class Extracted:
    """A synthetic PDF indexed like a checked document, with the page of every token."""

    doc: IndexedDocument
    token_page: dict[int, int]  # document token position -> page


def extract(pdf: Path, doc_id: str, settings: Settings) -> Extracted:
    """``index_pdf`` plus token pages (the normalize step repeated, it is deterministic)."""
    result = extract_checked(pdf, settings)
    doc = index_document(doc_id, result, settings)
    tokens, _ = normalize(result.lines, label_zones(result, settings.zones, settings.quality).zones)
    return Extracted(doc, {i: result.words[t.words[0]].page for i, t in enumerate(tokens)})


@dataclass(frozen=True, slots=True)
class Alignment:
    """Spec tokens (sentence n, offset) aligned to extracted body tokens (sentence, offset)."""

    to_check: dict[tuple[int, int], tuple[int, int]]

    def found(self, n: int, length: int) -> int:
        return sum((n, k) in self.to_check for k in range(length))


def align(spec: DocSpec, ex: Extracted) -> Alignment:
    spec_stream = [(n, k, t) for n, s in enumerate(spec.sentences) for k, t in enumerate(s.tokens)]
    check_stream = [
        (si, k, t) for si, s in enumerate(ex.doc.sentences) for k, t in enumerate(s.tokens)
    ]
    ops = Indel.opcodes([t for *_, t in spec_stream], [t for *_, t in check_stream])
    mapping: dict[tuple[int, int], tuple[int, int]] = {}
    for op in ops:
        if op.tag == "equal":
            for d in range(op.src_end - op.src_start):
                n, k, _ = spec_stream[op.src_start + d]
                si, ck, _ = check_stream[op.dest_start + d]
                mapping[(n, k)] = (si, ck)
    return Alignment(mapping)


def round_trip(spec: DocSpec, pages: list[int], ex: Extracted, minimum: int = 1) -> list[int]:
    """Sentences of >= ``minimum`` tokens (the measured ones) whose tokens are not found (>= 95%)
    or whose first token is on another page. A shorter line may be dropped by the zones (a
    one-word ``(Presentation);`` is code by content) without changing any measure."""
    al = align(spec, ex)
    bad = []
    for n, s in enumerate(spec.sentences):
        length = len(s.tokens)
        if not length or length < minimum:
            continue
        if al.found(n, length) < ROUND_TRIP_MIN * length:
            bad.append(n)
            continue
        if (n, 0) in al.to_check:  # page of the first word, when it was found
            si, k = al.to_check[(n, 0)]
            if ex.token_page[ex.doc.sentences[si].positions[k]] != pages[n]:
                bad.append(n)
    return bad


def crosses_page(spec: DocSpec, pages: list[int]) -> int:
    """Copied passages that run over a page break."""
    n, crossing = 0, 0
    for paragraph in spec.paragraphs:
        span = pages[n : n + len(paragraph)]
        if paragraph[0].kind != ORIGINAL and len(set(span)) > 1:
            crossing += 1
        n += len(paragraph)
    return crossing


# ----------------------------------------------------------------------------- main


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="synthetic plagiarism set")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--cache", type=Path, default=Path("storage/cache/index"))
    parser.add_argument("--out", type=Path, default=PLAG_SETS)
    parser.add_argument(
        "--seed", type=int, action="append", help="default: Settings.evaluation.plag_seeds"
    )
    args = parser.parse_args(argv)
    try:
        files = sample_files(args.samples, args.ids)
    except UnknownSamplesError as exc:
        log.error("samples_without_id", count=exc.count)
        return EXIT_UNKNOWN_SAMPLES
    settings = Settings()
    split = load_samples(files, settings, args.cache)
    failures = 0
    for seed in args.seed or settings.evaluation.plag_seeds:
        failures += write_set(seed, args.out / str(seed), split, settings)
    log.info("plag_set_done", failed_documents=failures, out=str(args.out))
    return EXIT_ROUND_TRIP if failures else EXIT_OK


def write_set(seed: int, out: Path, split: Split, settings: Settings) -> int:
    """PDFs + truth of one seed; the number of documents that fail the round trip."""
    out.mkdir(parents=True, exist_ok=True)
    failures = 0
    for spec in build_specs(split, settings, seed):
        pdf = out / f"{spec.doc_id}.pdf"
        pages = write_pdf(spec, pdf)
        truth = truth_of(spec, pages, split, settings, seed)
        (out / f"{spec.doc_id}.truth.json").write_text(
            json.dumps(truth, indent=1), encoding="utf-8"
        )
        ex = extract(pdf, spec.doc_id, settings)
        bad = round_trip(spec, pages, ex, settings.align.min_sentence_tokens)
        failures += bool(bad)
        sentences = spec.sentences
        log.info(
            "plag_doc",
            seed=seed,
            doc=spec.doc_id,
            copy_type=spec.copy_type,
            style=spec.style,
            held_out=spec.held_id,
            pages=max(pages),
            sentences=len(sentences),
            copied=sum(s.kind != ORIGINAL for s in sentences),
            passages_over_page_break=crosses_page(spec, pages),
            round_trip_failures=len(bad),
        )
    return failures


if __name__ == "__main__":
    sys.exit(main())
