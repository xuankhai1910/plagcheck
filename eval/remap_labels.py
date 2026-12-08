"""Move the token positions of the owner labels and the agent drafts to a new extraction
(PLAN "Sau demo" 1 (ii): ``extraction.split_join`` joins the pieces of split syllables, so token
positions shift; findings/split-syllables.md).

Joining only concatenates neighbouring words, so the document's characters without whitespace are
the same before and after. Each side of a label (first and last token) becomes a character
position in that stream and is moved to the new token that starts / ends exactly there (the k-th
token starting at that character, for a word that gives several tokens). A side whose start or end
falls inside a joined word cannot be moved: it is listed, never guessed. Every moved side is
checked to cover the same characters (whitespace removed) as before.

``python -m eval.remap_labels`` reports counts (eval/out/remap_labels.md); ``--write`` rewrites
the label and draft files with the new positions and the new version, and puts the sides that
could not be moved in ``*.unmapped.tsv`` next to them. Sample ids and counts only (AGENTS 2.6).
Docker image only (S30 needs pdftotext).
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from eval.gate_check import sample_files
from eval.pair_labels import (
    DEFAULT_PATH,
    DRAFTS_PATH,
    Draft,
    PairLabel,
    Side,
    read_drafts,
    read_labels,
    write_drafts,
    write_labels,
)
from plagcheck.config import Settings
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.models import IndexedDocument
from plagcheck.engine.pipeline import index_with_layout

NL = chr(10)
_SPACE = re.compile(r"\s+")


def squeeze(text: str) -> str:
    """``text`` without whitespace: the only thing joining split syllables changes."""
    return _SPACE.sub("", text)


@dataclass(frozen=True, slots=True)
class Spans:
    """One indexed document: its words (whitespace removed), the words of every token position,
    and the token positions starting / ending at each character of the word stream."""

    words: tuple[str, ...]
    token_words: tuple[tuple[int, ...], ...]
    sentence_at: dict[int, int]
    word_start: tuple[int, ...]
    starts: dict[int, list[int]]  # character -> token positions starting there, in order
    ends: dict[int, list[int]]

    @classmethod
    def of(
        cls,
        words: Sequence[str],
        token_words: Sequence[Sequence[int]],
        sentence_at: dict[int, int] | None = None,
    ) -> Spans:
        squeezed = tuple(squeeze(w) for w in words)
        word_start = [0]
        for w in squeezed:
            word_start.append(word_start[-1] + len(w))
        starts: defaultdict[int, list[int]] = defaultdict(list)
        ends: defaultdict[int, list[int]] = defaultdict(list)
        tw = tuple(tuple(t) for t in token_words)
        for pos, ws in enumerate(tw):
            starts[word_start[min(ws)]].append(pos)
            ends[word_start[max(ws) + 1]].append(pos)
        at = sentence_at if sentence_at is not None else {p: 0 for p in range(len(tw))}
        return cls(squeezed, tw, at, tuple(word_start), dict(starts), dict(ends))

    @property
    def stream(self) -> str:
        return "".join(self.words)

    def start(self, pos: int) -> int:
        return self.word_start[min(self.token_words[pos])]

    def end(self, pos: int) -> int:
        return self.word_start[max(self.token_words[pos]) + 1]

    def text(self, first: int, last: int) -> str:
        """Characters (whitespace removed) of the words from token ``first`` to token ``last``."""
        return self.stream[self.start(first) : self.end(last)]


def move(old: Spans, new: Spans, first: int, last: int) -> tuple[int, int] | str:
    """New (first, last) covering the same characters, or the reason it cannot be moved."""
    if not (0 <= first <= last < len(old.token_words)):
        return "position_out_of_range"
    start, end = old.start(first), old.end(last)
    k_first = old.starts[start].index(first)
    k_last = old.ends[end].index(last)
    at_start, at_end = new.starts.get(start, []), new.ends.get(end, [])
    if k_first >= len(at_start):
        return "start_inside_joined_word"
    if k_last >= len(at_end):
        return "end_inside_joined_word"
    new_first, new_last = at_start[k_first], at_end[k_last]
    if new_first > new_last:
        return "empty_span"
    if new.text(new_first, new_last) != old.text(first, last):
        return "text_differs"
    return new_first, new_last


@dataclass(frozen=True, slots=True)
class Unmapped:
    file: str
    row: int  # 0-based data row of the file
    passage: str
    side: str  # "a" or "b"
    doc_id: str
    first: int
    last: int
    reason: str


def move_side(
    side: Side, old: dict[str, Spans], new: dict[str, Spans]
) -> tuple[Side | None, str | None]:
    if side.doc_id not in old:
        return None, "document_not_indexed"
    moved = move(old[side.doc_id], new[side.doc_id], side.first, side.last)
    if isinstance(moved, str):
        return None, moved
    first, last = moved
    sentence = new[side.doc_id].sentence_at.get(first)
    if sentence is None:
        return None, "first_token_not_in_a_matched_sentence"
    return Side(side.doc_id, sentence, first, last), None


@dataclass
class Outcome:
    labels: list[PairLabel]
    drafts: list[Draft]
    unmapped: list[Unmapped]
    sides: int = 0
    moved: int = 0  # sides whose positions changed
    moved_by_doc: dict[str, int] = field(default_factory=dict)


def remap(
    labels: Sequence[PairLabel],
    drafts: Sequence[Draft],
    old: dict[str, Spans],
    new: dict[str, Spans],
) -> Outcome:
    out = Outcome([], [], [])
    groups: tuple[tuple[str, Sequence[PairLabel | Draft]], ...] = (
        ("labels", labels),
        ("drafts", drafts),
    )
    for file, rows in groups:
        for i, r in enumerate(rows):
            sides: dict[str, Side] = {}
            for name, side in (("a", r.a), ("b", r.b)):
                out.sides += 1
                moved, reason = move_side(side, old, new)
                if moved is None:
                    assert reason is not None
                    out.unmapped.append(
                        Unmapped(
                            file, i, r.passage, name, side.doc_id, side.first, side.last, reason
                        )
                    )
                    continue
                if (moved.first, moved.last) != (side.first, side.last):
                    out.moved += 1
                    out.moved_by_doc[side.doc_id] = out.moved_by_doc.get(side.doc_id, 0) + 1
                sides[name] = moved
            if len(sides) == 2:
                if isinstance(r, PairLabel):
                    out.labels.append(replace(r, a=sides["a"], b=sides["b"]))
                else:
                    out.drafts.append(replace(r, a=sides["a"], b=sides["b"]))
    return out


# ----------------------------------------------------------------------------- real documents


def settings_with_join(on: bool) -> Settings:
    s = Settings()
    return s.model_copy(update={"extraction": s.extraction.model_copy(update={"split_join": on})})


def spans_of_pdf(pdf: Path, doc_id: str, settings: Settings) -> Spans:
    result = extract_checked(pdf, settings)
    doc, layout = index_with_layout(doc_id, result, settings)
    index = {id(w): i for i, w in enumerate(result.words)}
    token_words = [tuple(index[id(w)] for w in words) for words in layout]
    return Spans.of([w.text for w in result.words], token_words, _sentence_at(doc))


def _sentence_at(doc: IndexedDocument) -> dict[int, int]:
    return dict(doc.sentence_at)


def index_both(
    doc_ids: Sequence[str], samples: Path, ids: Path
) -> tuple[dict[str, Spans], dict[str, Spans]]:
    files = sample_files(samples, ids)
    off, on = settings_with_join(False), settings_with_join(True)
    old: dict[str, Spans] = {}
    new: dict[str, Spans] = {}
    for doc_id in doc_ids:
        old[doc_id] = spans_of_pdf(files[doc_id], doc_id, off)
        new[doc_id] = spans_of_pdf(files[doc_id], doc_id, on)
        if old[doc_id].stream != new[doc_id].stream:
            raise SystemExit(f"{doc_id}: the word stream changed, not only whitespace")
    return old, new


def write_unmapped(path: Path, rows: Sequence[Unmapped]) -> None:
    lines = [
        "# Nhãn không dời được (chủ dự án xử lý; không có chữ của mẫu)",
        "file\trow\tpassage\tside\tdoc\tfirst\tlast\treason",
    ]
    lines += [
        f"{u.file}\t{u.row}\t{u.passage}\t{u.side}\t{u.doc_id}\t{u.first}\t{u.last}\t{u.reason}"
        for u in rows
    ]
    path.write_text(NL.join(lines) + NL, encoding="utf-8")


def report(out: Outcome, n_labels: int, n_drafts: int, by_doc: dict[str, int]) -> str:
    lines = [
        "# Dời vị trí token của nhãn so chéo (split_join tắt → bật)",
        "",
        f"- Nhãn chính thức: {n_labels} dòng → {len(out.labels)} dời được; "
        f"nhãn nháp: {n_drafts} dòng → {len(out.drafts)} dời được.",
        f"- Đầu nhãn (mỗi dòng 2 đầu): {out.sides}; đổi vị trí: {out.moved}; "
        f"không dời được: {len(out.unmapped)}.",
        "",
        "| Mẫu | Đầu nhãn đổi vị trí (nhãn + nháp) |",
        "|---|---|",
    ]
    lines += [f"| {d} | {n} |" for d, n in sorted(by_doc.items()) if n]
    if out.unmapped:
        lines += [
            "",
            "Không dời được:",
            "",
            "| File | Dòng | Đoạn | Đầu | Mẫu | first | last | Lý do |",
            "|---|---|---|---|---|---|---|---|",
        ]
        lines += [
            f"| {u.file} | {u.row} | {u.passage} | {u.side} | {u.doc_id} | {u.first} "
            f"| {u.last} | {u.reason} |"
            for u in out.unmapped
        ]
    return NL.join(lines) + NL


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="move label token positions to split_join=on")
    parser.add_argument("--labels", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--drafts", type=Path, default=DRAFTS_PATH)
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--out", type=Path, default=Path("eval/out/remap_labels.md"))
    parser.add_argument("--version", default=None, help="version header of the rewritten files")
    parser.add_argument("--write", action="store_true", help="rewrite the label and draft files")
    args = parser.parse_args(argv)
    labels, drafts = read_labels(args.labels), read_drafts(args.drafts)
    rows: list[PairLabel | Draft] = [*labels.rows, *drafts.rows]
    docs = sorted({s.doc_id for r in rows for s in (r.a, r.b)})
    old, new = index_both(docs, args.samples, args.ids)
    out = remap(labels.rows, drafts.rows, old, new)
    text = report(out, len(labels), len(drafts), out.moved_by_doc)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    if args.write:
        if not args.version:
            parser.error("--write needs --version")
        write_labels(args.labels, out.labels, args.version)
        write_drafts(args.drafts, out.drafts, args.version)
        unmapped = args.labels.with_name("cross_check.unmapped.tsv")
        if out.unmapped:
            write_unmapped(unmapped, out.unmapped)
    return 1 if out.unmapped and not args.write else 0


if __name__ == "__main__":
    sys.exit(main())
