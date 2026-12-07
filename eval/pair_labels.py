"""Owner labels of matched sentence pairs between samples: ``chep`` (copied text, to report) or
``khuon`` (boilerplate). Stored per sentence pair, never per passage id, so they survive a change
of the passage grouping rule (DECISIONS 2026-12-04).

A side is a sample id, the sentence index at labelling time and the document token positions of
its first and last token. Positions do not move when segmentation changes (they are token indices
of the whole document), so a label is found again by overlap even after a sentence is split or
merged. They move only when extraction or normalization changes: the file records the
``PIPELINE_VERSION`` it was made with. No text, ever (AGENTS.md 2.6).
"""

from __future__ import annotations

import csv
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from plagcheck.engine.models import IndexedSentence

CHEP = "chep"
KHUON = "khuon"
LABELS = (CHEP, KHUON)
DEFAULT_PATH = Path("eval/labels/cross_check_labels.tsv")
COLUMNS = (
    "passage",
    "label",
    "a",
    "a_sentence",
    "a_first",
    "a_last",
    "b",
    "b_sentence",
    "b_first",
    "b_last",
)
_VERSION = "# pipeline_version"


@dataclass(frozen=True, slots=True)
class Side:
    doc_id: str
    sentence: int  # index at labelling time: informative, lookups use the token positions
    first: int
    last: int

    @classmethod
    def of(cls, doc_id: str, index: int, s: IndexedSentence) -> Side:
        return cls(doc_id, index, s.positions[0], s.positions[-1])

    def overlap(self, s: IndexedSentence) -> int:
        """Tokens of ``s`` inside this side's span."""
        return sum(1 for p in s.positions if self.first <= p <= self.last)


@dataclass(frozen=True, slots=True)
class PairLabel:
    a: Side
    b: Side
    label: str
    passage: str  # passage id when the label was given (informative)

    def __post_init__(self) -> None:
        if self.label not in LABELS:
            raise ValueError(f"label must be one of {LABELS}")


class PairLabels:
    """Unordered lookup: ``label_of(x, xs, y, ys)`` == ``label_of(y, ys, x, xs)``."""

    def __init__(self, rows: Iterable[PairLabel], version: str) -> None:
        self.rows = tuple(rows)
        self.version = version
        self._by_docs: defaultdict[tuple[str, str], list[PairLabel]] = defaultdict(list)
        for r in self.rows:
            self._by_docs[(r.a.doc_id, r.b.doc_id)].append(r)

    def __len__(self) -> int:
        return len(self.rows)

    def label_of(self, x_id: str, x: IndexedSentence, y_id: str, y: IndexedSentence) -> str | None:
        """Label of the labelled pair overlapping both sentences most, None if there is none."""
        best: tuple[int, str] | None = None
        for (a_id, a), (b_id, b) in (((x_id, x), (y_id, y)), ((y_id, y), (x_id, x))):
            for r in self._by_docs.get((a_id, b_id), ()):
                both = min(r.a.overlap(a), r.b.overlap(b))
                if both and (best is None or both > best[0]):
                    best = (both, r.label)
        return best[1] if best else None


def _key(r: PairLabel) -> frozenset[tuple[str, int, int]]:
    return frozenset({(r.a.doc_id, r.a.first, r.a.last), (r.b.doc_id, r.b.first, r.b.last)})


def merge_labels(old: PairLabels, new: Sequence[PairLabel]) -> list[PairLabel]:
    """New rows, then the old rows of sentence pairs the new ones do not cover (pairs of an
    earlier run that this one no longer matches keep their labels). A new label wins."""
    covered = {_key(r) for r in new}
    kept = [r for r in old.rows if _key(r) not in covered]
    return list(dict.fromkeys(new)) + kept


def _cells(side: Side) -> tuple[str, int, int, int]:
    return (side.doc_id, side.sentence, side.first, side.last)


def write_labels(path: Path, rows: Iterable[PairLabel], version: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write("# Nhãn so chéo theo cặp câu (mã mẫu, chỉ số câu, vị trí token; không có chữ)\n")
        f.write(f"{_VERSION}\t{version}\n")
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(COLUMNS)
        for r in rows:
            w.writerow((r.passage, r.label, *_cells(r.a), *_cells(r.b)))


def read_labels(path: Path) -> PairLabels:
    version = ""
    rows: list[PairLabel] = []
    with path.open(encoding="utf-8", newline="") as f:
        lines = []
        for line in f:
            if line.startswith(_VERSION):
                version = line.split("\t", 1)[1].strip()
            elif not line.startswith("#"):
                lines.append(line)
    for rec in csv.DictReader(lines, delimiter="\t"):
        a = Side(rec["a"], int(rec["a_sentence"]), int(rec["a_first"]), int(rec["a_last"]))
        b = Side(rec["b"], int(rec["b_sentence"]), int(rec["b_first"]), int(rec["b_last"]))
        rows.append(PairLabel(a, b, rec["label"], rec["passage"]))
    return PairLabels(rows, version)


# ----------------------------------------------------------------------------- drafts

DRAFTS_PATH = Path("eval/labels/cross_check_drafts.tsv")
CONFIDENCE = ("thap", "vua", "cao")  # low first: the owner reviews the least sure ones first
DRAFT_COLUMNS = (
    "passage",
    "de_xuat",
    "do_chac",
    "ly_do",
    "a",
    "a_sentence",
    "a_first",
    "a_last",
    "b",
    "b_sentence",
    "b_first",
    "b_last",
)


@dataclass(frozen=True, slots=True)
class Draft:
    """The agent's proposed label of a sentence pair, for the owner to review (never a label:
    the label cell stays empty until the owner fills it). ``reason``: one short sentence of the
    agent's own words, no text of the samples."""

    a: Side
    b: Side
    proposal: str
    confidence: str
    reason: str
    passage: str

    def __post_init__(self) -> None:
        if self.proposal not in LABELS:
            raise ValueError(f"proposal must be one of {LABELS}")
        if self.confidence not in CONFIDENCE:
            raise ValueError(f"confidence must be one of {CONFIDENCE}")
        if not self.reason or any(ch in self.reason for ch in "\t\r\n"):
            raise ValueError("reason: one line, no tab")


class Drafts:
    """Unordered lookup by token overlap, like ``PairLabels``."""

    def __init__(self, rows: Iterable[Draft], version: str) -> None:
        self.rows = tuple(rows)
        self.version = version
        self._by_docs: defaultdict[tuple[str, str], list[Draft]] = defaultdict(list)
        for r in self.rows:
            self._by_docs[(r.a.doc_id, r.b.doc_id)].append(r)

    def __len__(self) -> int:
        return len(self.rows)

    def draft_of(
        self, x_id: str, x: IndexedSentence, y_id: str, y: IndexedSentence
    ) -> Draft | None:
        best: tuple[int, Draft] | None = None
        for (a_id, a), (b_id, b) in (((x_id, x), (y_id, y)), ((y_id, y), (x_id, x))):
            for r in self._by_docs.get((a_id, b_id), ()):
                both = min(r.a.overlap(a), r.b.overlap(b))
                if both and (best is None or both > best[0]):
                    best = (both, r)
        return best[1] if best else None


def merge_drafts(old: Drafts, new: Sequence[Draft]) -> list[Draft]:
    """New rows, then the old rows of pairs the new ones do not cover."""
    covered = {_key_of(r.a, r.b) for r in new}
    kept = [r for r in old.rows if _key_of(r.a, r.b) not in covered]
    return list(dict.fromkeys(new)) + kept


def _key_of(a: Side, b: Side) -> frozenset[tuple[str, int, int]]:
    return frozenset({(a.doc_id, a.first, a.last), (b.doc_id, b.first, b.last)})


def write_drafts(path: Path, rows: Iterable[Draft], version: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write("# Nhãn nháp của agent cho so chéo, chờ chủ dự án duyệt (không có chữ của mẫu)\n")
        f.write(f"{_VERSION}\t{version}\n")
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(DRAFT_COLUMNS)
        for r in rows:
            w.writerow((r.passage, r.proposal, r.confidence, r.reason, *_cells(r.a), *_cells(r.b)))


def read_drafts(path: Path) -> Drafts:
    version = ""
    rows: list[Draft] = []
    with path.open(encoding="utf-8", newline="") as f:
        lines = []
        for line in f:
            if line.startswith(_VERSION):
                version = line.split("\t", 1)[1].strip()
            elif not line.startswith("#"):
                lines.append(line)
    for rec in csv.DictReader(lines, delimiter="\t"):
        a = Side(rec["a"], int(rec["a_sentence"]), int(rec["a_first"]), int(rec["a_last"]))
        b = Side(rec["b"], int(rec["b_sentence"]), int(rec["b_first"]), int(rec["b_last"]))
        rows.append(Draft(a, b, rec["de_xuat"], rec["do_chac"], rec["ly_do"], rec["passage"]))
    return Drafts(rows, version)
