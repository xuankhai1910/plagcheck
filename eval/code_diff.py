"""Lines that change zone when code is also found by content (``make code-diff``, M2 task 11).

Every sample that passes the gate is extracted once and labelled twice, with the content rule
off (the zones approved before task 11) and on. Counts only (AGENTS.md §6): changed lines per
(from zone, to zone), their page ranges, and the share of body lines that become code.

Stop rule (PLAN M2 task 11, DECISIONS 2026-12-04, M2-Q5): a line that becomes ``code`` from
another zone than ``body``, or ``body`` -> ``code`` above ``STOP_BODY_SHARE`` of a sample's body
lines, stops the work before task 12. Output: ``--out/code_diff.md``. Docker image only.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import structlog

from eval.gate_check import EXIT_UNKNOWN_SAMPLES, UnknownSamplesError, sample_files
from plagcheck.config import Settings
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.models import Line, PlagcheckError, Zone
from plagcheck.engine.zones import label_zones, page_ranges

log = structlog.get_logger()
EXIT_OK, EXIT_STOP = 0, 4
STOP_BODY_SHARE = 0.05  # PLAN M2 task 11
WATCHED = ("S20", "S30", "S31", "S32", "S33")


@dataclass(slots=True)
class SampleDiff:
    doc_id: str
    extractor: str = "-"
    verdict: str = "OK"
    body_before: int = 0
    moves: Counter[tuple[Zone, Zone]] = field(default_factory=Counter)
    words: Counter[tuple[Zone, Zone]] = field(default_factory=Counter)
    pages: dict[tuple[Zone, Zone], list[tuple[int, int]]] = field(default_factory=dict)
    lines_before: Counter[Zone] = field(default_factory=Counter)
    lines_after: Counter[Zone] = field(default_factory=Counter)

    @property
    def body_to_code(self) -> int:
        return self.moves[(Zone.BODY, Zone.CODE)]

    @property
    def stops(self) -> list[str]:
        out = [
            f"{a.value} -> {b.value}"
            for (a, b), n in self.moves.items()
            if n and b is Zone.CODE and a is not Zone.BODY
        ]
        if self.body_before and self.body_to_code / self.body_before > STOP_BODY_SHARE:
            out.append(f"body -> code {self.body_to_code}/{self.body_before}")
        return out


def diff_zones(
    doc_id: str, lines: Sequence[Line], before: Sequence[Zone], after: Sequence[Zone]
) -> SampleDiff:
    d = SampleDiff(doc_id)
    d.lines_before.update(before)
    d.lines_after.update(after)
    d.body_before = d.lines_before[Zone.BODY]
    moved: dict[tuple[Zone, Zone], list[Line]] = {}
    for line, a, b in zip(lines, before, after, strict=True):
        if a is not b:
            d.moves[(a, b)] += 1
            d.words[(a, b)] += len(line.words)
            moved.setdefault((a, b), []).append(line)
    for key, group in moved.items():
        d.pages[key] = page_ranges(group, [key[1]] * len(group)).get(key[1], [])
    return d


def run(files: dict[str, Path], settings: Settings) -> list[SampleDiff]:
    off = settings.model_copy(
        update={"zones": settings.zones.model_copy(update={"code_content_rule": False})}
    )
    out = []
    for doc_id in sorted(files, key=lambda i: int(i[1:])):
        try:
            result = extract_checked(files[doc_id], settings)
        except PlagcheckError as exc:
            out.append(SampleDiff(doc_id, verdict=exc.error_code.value))
            continue
        before = label_zones(result, off.zones).zones
        after = label_zones(result, settings.zones).zones
        d = diff_zones(doc_id, result.lines, before, after)
        d.extractor = result.extractor.value
        out.append(d)
        log.info("code_diff", doc=doc_id, moved=sum(d.moves.values()), stops=len(d.stops))
    return out


def _ranges(runs: list[tuple[int, int]]) -> str:
    return ", ".join(str(a) if a == b else f"{a}" + chr(0x2013) + f"{b}" for a, b in runs)


def render(diffs: Sequence[SampleDiff]) -> str:
    done = [d for d in diffs if d.verdict == "OK"]
    out = [
        "Luật code theo nội dung: tắt (vùng đã duyệt) → bật. Chỉ số đếm, không chữ.\n\n",
        "| ID | Extractor | Dòng body trước | body → code | % body | Đổi khác | Dừng |\n",
        "|---|---|---|---|---|---|---|\n",
    ]
    for d in done:
        others = sum(n for k, n in d.moves.items() if k != (Zone.BODY, Zone.CODE))
        share = 100 * d.body_to_code / d.body_before if d.body_before else 0.0
        out.append(
            f"| {d.doc_id} | {d.extractor} | {d.body_before} | {d.body_to_code} | {share:.2f}% "
            f"| {others} | {'; '.join(d.stops) or '-'} |\n"
        )
    rejected = [d for d in diffs if d.verdict != "OK"]
    if rejected:
        out.append("\nKhông phân vùng (cổng từ chối): ")
        out.append(", ".join(f"{d.doc_id} ({d.verdict})" for d in rejected) + "\n")
    out.append("\n### Dòng đổi vùng (từ → sang: dòng, từ, trang)\n\n")
    for d in done:
        if not d.moves:
            continue
        watched = " (chủ dự án xem)" if d.doc_id in WATCHED else ""
        out.append(f"**{d.doc_id}**{watched}\n\n")
        for (a, b), n in sorted(d.moves.items(), key=lambda kv: -kv[1]):
            out.append(
                f"- {a.value} → {b.value}: {n} dòng, {d.words[(a, b)]} từ, trang "
                f"{_ranges(d.pages[(a, b)])}\n"
            )
        out.append("\n")
    out.append("### Số dòng theo vùng (trước → sau) ở các mẫu chủ dự án xem\n\n")
    out.append("| ID | " + " | ".join(z.value for z in Zone) + " |\n")
    out.append("|---|" + "---|" * len(Zone) + "\n")
    for d in done:
        if d.doc_id in WATCHED:
            cells = [
                f"{d.lines_before[z]}" if d.lines_before[z] == d.lines_after[z]
                else f"{d.lines_before[z]} → {d.lines_after[z]}"
                for z in Zone
            ]  # fmt: skip
            out.append(f"| {d.doc_id} | " + " | ".join(cells) + " |\n")
    return "".join(out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="zone changes of the content-based code rule")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--out", type=Path, default=Path("eval/out"))
    args = parser.parse_args(argv)
    try:
        files = sample_files(args.samples, args.ids)
    except UnknownSamplesError as exc:
        log.error("samples_without_id", count=exc.count)
        return EXIT_UNKNOWN_SAMPLES
    diffs = run(files, Settings())
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "code_diff.md").write_text(render(diffs), encoding="utf-8")
    stops = [d.doc_id for d in diffs if d.stops]
    log.info("code_diff_done", samples=len(diffs), stopping=len(stops))
    return EXIT_STOP if stops else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
