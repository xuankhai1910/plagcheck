"""Zone page ranges and pipeline speed on real samples (PLAN M1 task 10, criteria 4 and 7).

``make zone-ranges``, inside the project Docker image only (poppler), i.e.
``python -m eval.zone_ranges [ID ...] [--all]`` from the repository root. Default ids: S31 S32
S33, the samples whose page ranges the project owner checks by eye.

Per sample: the page ranges of every zone with its line and word counts, never text; the time of
each stage (extraction + quality gate, zones, normalize, segment) and pages per second. Samples
the gate rejects are listed with their verdict and left out of the speed figures. Ids come from
``eval/out/sample_ids.tsv`` and are never assigned here (same rule as ``make gate-check``).

Outputs: one log event per sample and ``--out/zone_ranges.md``.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import structlog

from eval.gate_check import EXIT_UNKNOWN_SAMPLES, UnknownSamplesError, sample_files
from plagcheck.config import Settings
from plagcheck.engine.extract.quality import extract_checked
from plagcheck.engine.models import PlagcheckError, Zone
from plagcheck.engine.normalize import normalize
from plagcheck.engine.segment import segment
from plagcheck.engine.zones import label_zones, page_ranges

log = structlog.get_logger()

DEFAULT_IDS = ("S31", "S32", "S33")
STAGES = ("extract_gate", "zones", "normalize", "segment")
EXIT_OK, EXIT_NO_SUCH_ID = 0, 3


@dataclass(frozen=True, slots=True)
class SampleZones:
    doc_id: str
    verdict: str  # "OK" or the error code of the gate
    pages: int = 0
    extractor: str = "-"
    code_detection: str = "font"
    ranges: dict[Zone, list[tuple[int, int]]] = field(default_factory=dict)
    lines: dict[Zone, int] = field(default_factory=dict)
    words: dict[Zone, int] = field(default_factory=dict)
    tokens: int = 0
    sentences: int = 0
    seconds: dict[str, float] = field(default_factory=dict)

    @property
    def total_seconds(self) -> float:
        return sum(self.seconds.values())

    @property
    def pages_per_second(self) -> float | None:
        return self.pages / self.total_seconds if self.total_seconds else None


def format_runs(runs: Sequence[tuple[int, int]]) -> str:
    """``[(1, 3), (5, 5)]`` -> ``1-3, 5`` with an en dash."""
    return ", ".join(f"{a}" if a == b else f"{a}{chr(0x2013)}{b}" for a, b in runs)


def analyse(pdf: Path, doc_id: str, settings: Settings) -> SampleZones:
    seconds: dict[str, float] = {}
    start = time.perf_counter()
    try:
        result = extract_checked(pdf, settings)
    except PlagcheckError as exc:
        return SampleZones(doc_id, exc.error_code.value)
    seconds["extract_gate"] = time.perf_counter() - start

    start = time.perf_counter()
    labels = label_zones(result, settings.zones, settings.quality)
    seconds["zones"] = time.perf_counter() - start

    start = time.perf_counter()
    tokens, _ = normalize(result.lines, labels.zones)
    seconds["normalize"] = time.perf_counter() - start

    start = time.perf_counter()
    sentences = segment(tokens, result.lines, labels.zones)
    seconds["segment"] = time.perf_counter() - start

    return SampleZones(
        doc_id=doc_id,
        verdict="OK",
        pages=len(result.pages),
        extractor=result.extractor.value,
        code_detection=labels.stats.code_detection.value,
        ranges=page_ranges(result.lines, labels.zones),
        lines=labels.stats.lines,
        words=labels.stats.words,
        tokens=len(tokens),
        sentences=len(sentences),
        seconds=seconds,
    )


# ----------------------------------------------------------------------------- output


def render(samples: Sequence[SampleZones]) -> str:
    done = [s for s in samples if s.verdict == "OK"]
    out = ["### Tốc độ (trích xuất + cổng, phân vùng, chuẩn hóa, cắt câu)\n\n"]
    out.append(
        "| ID | Extractor | Trang | Trích xuất + cổng (s) | Phân vùng (s) | Chuẩn hóa (s) "
        "| Cắt câu (s) | Tổng (s) | Trang/s | Token | Câu |\n" + "|---" * 11 + "|\n"
    )
    for s in done:
        cells = [
            s.doc_id,
            s.extractor,
            str(s.pages),
            *(f"{s.seconds[stage]:.2f}" for stage in STAGES),
            f"{s.total_seconds:.2f}",
            f"{s.pages_per_second:.1f}" if s.pages_per_second else "-",
            str(s.tokens),
            str(s.sentences),
        ]
        out.append("| " + " | ".join(cells) + " |\n")
    if done:
        pages = sum(s.pages for s in done)
        total = sum(s.total_seconds for s in done)
        rates = [s.pages_per_second for s in done if s.pages_per_second]
        out.append(
            f"\n{len(done)} mẫu, {pages} trang, {total:.1f} s: **{pages / total:.1f} trang/s** "
            f"trên tổng; trung vị {statistics.median(rates):.1f} trang/s.\n"
        )
        for stage in STAGES:
            share = sum(s.seconds[stage] for s in done) / total
            out.append(f"- {stage}: {100 * share:.1f}% thời gian\n")
    rejected = [s for s in samples if s.verdict != "OK"]
    if rejected:
        out.append("\nKhông phân vùng (cổng từ chối): ")
        out.append(", ".join(f"{s.doc_id} ({s.verdict})" for s in rejected) + "\n")

    out.append("\n### Khoảng trang của từng vùng\n")
    for s in done:
        code_note = f", `code_detection: {s.code_detection}`" if s.code_detection != "font" else ""
        out.append(f"\n**{s.doc_id}** ({s.pages} trang, {s.extractor}{code_note})\n\n")
        out.append("| Vùng | Dòng | Từ | Trang |\n|---|---|---|---|\n")
        for zone in Zone:
            if zone in s.ranges:
                runs = format_runs(s.ranges[zone])
                out.append(f"| {zone.value} | {s.lines[zone]} | {s.words[zone]} | {runs} |\n")
    return "".join(out)


def _log_sample(s: SampleZones) -> None:
    log.info(
        "zone_ranges",
        doc=s.doc_id,
        verdict=s.verdict,
        pages=s.pages,
        extractor=s.extractor,
        tokens=s.tokens,
        sentences=s.sentences,
        seconds={k: round(v, 3) for k, v in s.seconds.items()},
        zone_lines={z.value: n for z, n in s.lines.items() if n},
    )


# ----------------------------------------------------------------------------- main


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="zone page ranges and pipeline speed")
    parser.add_argument("doc_ids", nargs="*", help=f"sample ids (default: {' '.join(DEFAULT_IDS)})")
    parser.add_argument("--all", action="store_true", help="every sample with an id")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--out", type=Path, default=Path("eval/out"))
    args = parser.parse_args(argv)

    try:
        files = sample_files(args.samples, args.ids)
    except UnknownSamplesError as exc:
        log.error("samples_without_id", count=exc.count, hint="see make gate-check")
        return EXIT_UNKNOWN_SAMPLES
    wanted = sorted(files, key=lambda i: int(i[1:])) if args.all else (args.doc_ids or DEFAULT_IDS)
    missing = [i for i in wanted if i not in files]
    if missing:
        log.error("no_such_sample", ids=missing)
        return EXIT_NO_SUCH_ID

    settings = Settings()
    samples = []
    for doc_id in wanted:
        sample = analyse(files[doc_id], doc_id, settings)
        _log_sample(sample)
        samples.append(sample)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "zone_ranges.md").write_text(render(samples), encoding="utf-8")
    log.info("zone_ranges_done", samples=len(samples), table=str(args.out / "zone_ranges.md"))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
