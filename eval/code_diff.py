"""Lines that change zone when code is also found by content (``make code-diff``, M2 task 11).

Every sample that passes the gate is extracted once and labelled twice: with the content rule
and the prose guard off (the zones approved before task 11), and with the current settings.
The per-page gate (task 12) is off in both runs: it has its own report (``make page-gate``).
Counts only (AGENTS.md §6): changed lines per (from zone, to zone), their page ranges, and the
share of body lines that become code.

Violations (exit ``EXIT_STOP``; DECISIONS 2026-12-07, which replaces the stop rule of PLAN M2
task 11):

- a line that becomes ``code`` from another zone than ``body``;
- a ``body`` -> ``code`` line that is Vietnamese prose (``quality.is_vietnamese_prose`` with the
  gate's thresholds and ``zones.code_prose_min_tokens``): the prose guard of ``zones.py`` must
  make this zero, so a hit here is a bug;
- ``body`` -> ``code`` above ``STOP_BODY_SHARE`` of a sample's body lines, for a sample that the
  owner has not looked at (``APPROVED``).

Output: ``--out/code_diff.md``. Docker image only.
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
from plagcheck.engine.extract.quality import extract_checked, is_vietnamese_prose
from plagcheck.engine.models import Line, PlagcheckError, Zone
from plagcheck.engine.zones import label_zones, page_ranges

log = structlog.get_logger()
EXIT_OK, EXIT_STOP = 0, 4
STOP_BODY_SHARE = 0.05  # PLAN M2 task 11
WATCHED = ("S20", "S30", "S31", "S32", "S33")
# Samples whose body -> code share above STOP_BODY_SHARE the owner approved (DECISIONS
# 2026-12-07): S20 and S32 move real code (PHP / HTML / SQL; LaTeX listing line numbers and
# brackets); S02 and S30 move tables describing database columns (``varchar(255)``, ``int (11)
# Not Null``), template tables rather than prose, accepted as code and left out of matching.
APPROVED = frozenset({"S02", "S20", "S30", "S32"})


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
    prose_to_code: int = 0  # body -> code lines that are Vietnamese prose

    @property
    def body_to_code(self) -> int:
        return self.moves[(Zone.BODY, Zone.CODE)]

    @property
    def body_share(self) -> float:
        return self.body_to_code / self.body_before if self.body_before else 0.0

    @property
    def stops(self) -> list[str]:
        out = [
            f"{a.value} -> {b.value}"
            for (a, b), n in self.moves.items()
            if n and b is Zone.CODE and a is not Zone.BODY
        ]
        if self.prose_to_code:
            out.append(f"prose -> code {self.prose_to_code}")
        if self.body_share > STOP_BODY_SHARE and self.doc_id not in APPROVED:
            out.append(f"body -> code {self.body_to_code}/{self.body_before}")
        return out


def diff_zones(
    doc_id: str,
    lines: Sequence[Line],
    before: Sequence[Zone],
    after: Sequence[Zone],
    settings: Settings,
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
            if (a, b) == (Zone.BODY, Zone.CODE) and is_vietnamese_prose(
                (w.text for w in line.words), settings.quality, settings.zones.code_prose_min_tokens
            ):
                d.prose_to_code += 1
    for key, group in moved.items():
        d.pages[key] = page_ranges(group, [key[1]] * len(group)).get(key[1], [])
    return d


def run(files: dict[str, Path], settings: Settings) -> list[SampleDiff]:
    approved = settings.zones.model_copy(
        update={"code_content_rule": False, "code_prose_guard": False}
    )
    quality = settings.quality.model_copy(update={"page_gate": False})
    out = []
    for doc_id in sorted(files, key=lambda i: int(i[1:])):
        try:
            result = extract_checked(files[doc_id], settings)
        except PlagcheckError as exc:
            out.append(SampleDiff(doc_id, verdict=exc.error_code.value))
            continue
        before = label_zones(result, approved, quality).zones
        after = label_zones(result, settings.zones, quality).zones
        d = diff_zones(doc_id, result.lines, before, after, settings)
        d.extractor = result.extractor.value
        out.append(d)
        log.info("code_diff", doc=doc_id, moved=sum(d.moves.values()), stops=len(d.stops))
    return out


def _ranges(runs: list[tuple[int, int]]) -> str:
    return ", ".join(str(a) if a == b else f"{a}" + chr(0x2013) + f"{b}" for a, b in runs)


def render(diffs: Sequence[SampleDiff]) -> str:
    done = [d for d in diffs if d.verdict == "OK"]
    out = [
        "Vùng đã duyệt (luật code theo nội dung và chặn văn xuôi tắt) → cấu hình hiện tại. "
        "Chỉ số đếm, không chữ. Mẫu đã duyệt (> 5% body → code): "
        + ", ".join(sorted(APPROVED))
        + ".\n\n",
        "| ID | Extractor | Dòng body trước | body → code | % body | Văn xuôi → code | Đổi khác "
        "| Vi phạm |\n",
        "|---|---|---|---|---|---|---|---|\n",
    ]
    for d in done:
        others = sum(n for k, n in d.moves.items() if k != (Zone.BODY, Zone.CODE))
        mark = " (đã duyệt)" if d.doc_id in APPROVED and d.body_share > STOP_BODY_SHARE else ""
        out.append(
            f"| {d.doc_id} | {d.extractor} | {d.body_before} | {d.body_to_code} "
            f"| {100 * d.body_share:.2f}%{mark} | {d.prose_to_code} | {others} "
            f"| {'; '.join(d.stops) or '-'} |\n"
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
