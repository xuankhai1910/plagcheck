"""Readability of every page (``make page-gate``, PLAN M2 task 12).

For every page that is not near-empty and holds a body or caption line, the words of the lines
that judge a page (not ``code``, not ``header_footer``: a working running header would add
accented syllables to every garbage page) go through three rules:

- ``P1``: step 5 of the whole-document gate (``quality.judge``), as PLAN task 12 first said;
- ``P1 bỏ dính``: the same without the glued condition;
- ``luật trang``: ``quality.page_readable``, the rule of the engine (TẠM).

Counts only (AGENTS.md §6): letter tokens L, the ratios, the verdicts and the matched words of the
page (what excluding it removes). For ``mixed_garbage`` the garbage pages of the truth are split
into "excluded as unreadable" and "excluded as code"; every one must end outside matched zones.

Inputs: the samples that pass the gate (ids of ``eval/out/sample_ids.tsv``), fresh fixtures and
the synthetic sets of ``make plag-set`` when present. Output: ``--out/page_gate.md``. Exit
``EXIT_STOP`` when a fixture garbage page keeps a matched word or a good fixture page loses one.
Docker image only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import structlog

from eval.gate_check import EXIT_UNKNOWN_SAMPLES, UnknownSamplesError, sample_files
from eval.make_plagiarism import PLAG_SETS
from plagcheck.config import Settings
from plagcheck.engine.extract.quality import (
    TokenCounts,
    extract_checked,
    is_vietnamese_prose,
    judge,
)
from plagcheck.engine.models import ExtractionResult, Extractor, PlagcheckError, Zone
from plagcheck.engine.zones import label_zones

log = structlog.get_logger()
EXIT_OK = 0
EXIT_STOP = 3
NOT_JUDGED = frozenset({Zone.CODE, Zone.HEADER_FOOTER})
MATCHED = frozenset({Zone.BODY, Zone.CAPTION})


@dataclass(frozen=True, slots=True)
class PageRow:
    doc_id: str
    page: int
    letters: int
    valid_d: float
    valid_l: float  # raw: valid syllables / L (unaccented Vietnamese is high, garbage low)
    accented: float
    function_words: float
    glued: float
    p1: str | None  # failure of step 5, every condition
    p1_no_glued: str | None
    unreadable: bool  # the engine excluded the page (zone unreadable)
    matched_words: int  # body/caption words before the page gate
    prose_lines: int  # body/caption lines that are Vietnamese prose (lost if the page goes)


@dataclass(slots=True)
class GarbageSplit:
    """Garbage pages of a fixture truth: how each one left the matched zones."""

    doc_id: str
    as_unreadable: list[int] = field(default_factory=list)
    as_code: list[int] = field(default_factory=list)  # every matched word already in code
    kept: list[int] = field(default_factory=list)  # a matched word left: a failure
    good_lost: list[int] = field(default_factory=list)  # good page with an unreadable word


def page_rows(doc_id: str, result: ExtractionResult, settings: Settings) -> list[PageRow]:
    off = settings.quality.model_copy(update={"page_gate": False})
    zones = label_zones(result, settings.zones, off).zones
    unreadable = set(label_zones(result, settings.zones, settings.quality).stats.unreadable_pages)
    words: dict[int, list[str]] = {}
    matched: Counter[int] = Counter()
    prose: Counter[int] = Counter()
    min_tokens = settings.zones.code_prose_min_tokens
    for line, zone in zip(result.lines, zones, strict=True):
        if zone in MATCHED:
            matched[line.page] += len(line.words)
            tokens = (w.text for w in line.words)
            prose[line.page] += is_vietnamese_prose(tokens, settings.quality, min_tokens)
        if zone not in NOT_JUDGED:
            words.setdefault(line.page, []).extend(w.text for w in line.words)
    no_glued = settings.quality.model_copy(update={"max_glued_token_ratio": 1.0})
    rows = []
    for page in result.pages:
        if (page.near_empty and page.number not in unreadable) or not matched[page.number]:
            continue
        counts = TokenCounts.of(words.get(page.number, []))
        letters = counts.letter_tokens
        d = counts.denominator
        rows.append(
            PageRow(
                doc_id,
                page.number,
                letters,
                counts.valid / d if d else 0.0,
                counts.valid / letters if letters else 0.0,
                counts.accented / letters if letters else 0.0,
                counts.function_words / letters if letters else 0.0,
                counts.glued / letters if letters else 0.0,
                judge(counts, Extractor.PDFPLUMBER, settings.quality).failure,
                judge(counts, Extractor.PDFPLUMBER, no_glued).failure,
                page.number in unreadable,
                matched[page.number],
                prose[page.number],
            )
        )
    return rows


def garbage_split(
    doc_id: str, result: ExtractionResult, garbage: Sequence[int], settings: Settings
) -> GarbageSplit:
    zones = label_zones(result, settings.zones, settings.quality).zones
    by_page: dict[int, Counter[Zone]] = {}
    for line, zone in zip(result.lines, zones, strict=True):
        by_page.setdefault(line.page, Counter())[zone] += len(line.words)
    split = GarbageSplit(doc_id)
    for page, words in sorted(by_page.items()):
        if page not in garbage:
            if words[Zone.UNREADABLE]:
                split.good_lost.append(page)
        elif words[Zone.BODY] or words[Zone.CAPTION]:
            split.kept.append(page)
        elif words[Zone.UNREADABLE]:
            split.as_unreadable.append(page)
        else:
            split.as_code.append(page)
    return split


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _pages(pages: Iterable[int]) -> str:
    return ", ".join(map(str, pages)) or "-"


def render(
    groups: dict[str, list[PageRow]], rejected: dict[str, str], splits: list[GarbageSplit]
) -> str:
    out = [
        "Trang không gần trống, có dòng body/caption; token của dòng không phải `code` / "
        "`header_footer`. Chỉ số đếm.\n\n",
        "### Số trang bị loại theo luật\n\n",
        "| Nhóm | Tài liệu | Trang xét | P1 | P1 bỏ dính | Luật trang (engine) "
        "| Từ body/caption mất (luật trang) | Dòng văn xuôi mất (luật trang) |\n"
        "|---|---|---|---|---|---|---|---|\n",
    ]
    for group, rows in groups.items():
        docs = len({r.doc_id for r in rows})
        p1 = sum(1 for r in rows if r.p1)
        loose = sum(1 for r in rows if r.p1_no_glued)
        gate = [r for r in rows if r.unreadable]
        lost = sum(r.matched_words for r in gate)
        prose = sum(r.prose_lines for r in gate)
        out.append(
            f"| {group} | {docs} | {len(rows)} | {p1} | {loose} | {len(gate)} | {lost} "
            f"| {prose} |\n"
        )
    if rejected:
        out.append("\nBị cổng toàn tài liệu từ chối: ")
        out.append(", ".join(f"{i} ({c})" for i, c in rejected.items()) + "\n")
    out.append(
        "\n### Trang rác của fixture (truth)\n\n| Fixture | Loại vì `unreadable` | Loại vì `code` "
        "| Còn từ được so (lỗi) | Trang tốt mất từ (lỗi) |\n|---|---|---|---|---|\n"
    )
    for s in splits:
        out.append(
            f"| {s.doc_id} | {_pages(s.as_unreadable)} | {_pages(s.as_code)} | {_pages(s.kept)} "
            f"| {_pages(s.good_lost)} |\n"
        )
    out.append("\n### Trang bị loại theo tài liệu (luật trang)\n\n| Nhóm | Tài liệu | Trang |\n")
    out.append("|---|---|---|\n")
    for group, rows in groups.items():
        by_doc: dict[str, list[int]] = {}
        for r in rows:
            if r.unreadable:
                by_doc.setdefault(r.doc_id, []).append(r.page)
        for doc_id, pages in by_doc.items():
            out.append(f"| {group} | {doc_id} | {_pages(pages)} ({len(pages)}) |\n")
    out.append(
        "\n### Trang trượt ít nhất một luật\n\n"
        "| Nhóm | Tài liệu | Trang | L | hợp lệ / D | hợp lệ / L | có dấu / L | hư từ / L "
        "| dính / L | P1 | P1 bỏ dính | Luật trang | Từ body/caption |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
    )
    for group, rows in groups.items():
        for r in rows:
            if r.p1 or r.p1_no_glued or r.unreadable:
                out.append(
                    f"| {group} | {r.doc_id} | {r.page} | {r.letters} | {_pct(r.valid_d)} "
                    f"| {_pct(r.valid_l)} | {_pct(r.accented)} | {_pct(r.function_words)} "
                    f"| {_pct(r.glued)} | {r.p1 or '-'} | {r.p1_no_glued or '-'} "
                    f"| {'loại' if r.unreadable else '-'} | {r.matched_words} |\n"
                )
    return "".join(out)


def _measure(
    group: str, items: Iterable[tuple[str, Path]], settings: Settings, rejected: dict[str, str]
) -> tuple[list[PageRow], dict[str, ExtractionResult]]:
    rows: list[PageRow] = []
    results: dict[str, ExtractionResult] = {}
    for doc_id, path in items:
        try:
            result = extract_checked(path, settings)
        except PlagcheckError as exc:
            rejected[f"{group}/{doc_id}"] = exc.error_code.value
            continue
        results[doc_id] = result
        doc_rows = page_rows(doc_id, result, settings)
        rows += doc_rows
        log.info(
            "page_gate",
            group=group,
            doc=doc_id,
            pages=len(doc_rows),
            unreadable=sum(1 for r in doc_rows if r.unreadable),
        )
    return rows, results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="readability of every page")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--fixtures", type=Path, default=Path("tests/fixtures/out"))
    parser.add_argument("--plag", type=Path, default=PLAG_SETS)
    parser.add_argument("--out", type=Path, default=Path("eval/out"))
    args = parser.parse_args(argv)
    try:
        files = sample_files(args.samples, args.ids)
    except UnknownSamplesError as exc:
        log.error("samples_without_id", count=exc.count)
        return EXIT_UNKNOWN_SAMPLES
    from tests.fixtures.make_pdfs import build_all

    settings = Settings()
    rejected: dict[str, str] = {}
    fixtures = build_all(args.fixtures)
    samples = sorted(files, key=lambda i: int(i[1:]))
    groups: dict[str, list[PageRow]] = {}
    groups["mẫu"], _ = _measure("mẫu", ((i, files[i]) for i in samples), settings, rejected)
    groups["fixture"], extracted = _measure("fixture", sorted(fixtures.items()), settings, rejected)
    groups["tổng hợp"], _ = _measure(
        "tổng hợp",
        ((f"{p.parent.name}/{p.stem}", p) for p in sorted(args.plag.glob("*/P*.pdf"))),
        settings,
        rejected,
    )
    splits = []
    for name, result in extracted.items():
        truth = json.loads(fixtures[name].with_suffix(".truth.json").read_text(encoding="utf-8"))
        if truth["garbage_pages"]:
            splits.append(garbage_split(name, result, truth["garbage_pages"], settings))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "page_gate.md").write_text(render(groups, rejected, splits), encoding="utf-8")
    failed = [s.doc_id for s in splits if s.kept or s.good_lost]
    log.info("page_gate_done", pages=sum(len(r) for r in groups.values()), failed=failed)
    return EXIT_STOP if failed else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
