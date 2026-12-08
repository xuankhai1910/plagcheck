"""Split syllables before / after ``extraction.split_join`` (findings/split-syllables.md).

Per sample, from the pdfplumber words (the extractor the join applies to): words, joins made,
neighbour pairs left that spell one syllable together (``c|ần``, the text-only signature of a
split, any gap), and the valid-syllable ratio of the quality gate (valid / L) without and with
the join. Counts only, sample ids only (AGENTS.md 2.6); table in eval/out/split_syllables.md.
Runs on the host or in the image (pdfplumber only, no poppler).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

import structlog

from eval.gate_check import sample_files
from plagcheck.config import Settings
from plagcheck.engine.extract import plumber
from plagcheck.engine.extract.quality import (
    TokenCounts,
    clean,
    is_syllable,
    join_split_syllables,
)
from plagcheck.engine.models import Page, PlagcheckError

log = structlog.get_logger(__name__)
NL = chr(10)


def split_pairs(pages: Iterable[Page]) -> int:
    """Neighbour words of a line that spell one syllable together, whatever the gap."""
    n = 0
    for page in pages:
        for line in page.lines:
            for a, b in zip(line.words, line.words[1:], strict=False):
                if not (a.text[-1:].isalpha() and b.text[:1].isalpha()):
                    continue
                left, right = clean(a.text), clean(b.text)
                if left.isalpha() and right.isalpha() and is_syllable(left + right):
                    n += 1
    return n


def valid_ratio(pages: Iterable[Page]) -> float:
    counts = TokenCounts.of(w.text for p in pages for w in p.words)
    return counts.valid / counts.letter_tokens if counts.letter_tokens else 0.0


def measure(pdf: Path, settings: Settings) -> dict[str, float] | None:
    try:
        before = plumber.extract(pdf, settings)
    except PlagcheckError:
        return None
    after, joins = join_split_syllables(before, settings.extraction)
    return {
        "words": sum(1 for p in before for _ in p.words),
        "joins": joins,
        "pairs_before": split_pairs(before),
        "pairs_after": split_pairs(after),
        "valid_before": valid_ratio(before),
        "valid_after": valid_ratio(after),
    }


def table(rows: dict[str, dict[str, float] | None], settings: Settings) -> str:
    ex = settings.extraction
    out = [
        "# Âm tiết bị tách: trước / sau `extraction.split_join`",
        "",
        f"Khoảng hở [{ex.split_join_min_gap}, {ex.split_join_max_gap}] lần cỡ chữ, "
        f"tỷ lệ cỡ chữ ≥ {ex.split_join_min_size_ratio}. Từ của pdfplumber, chưa qua cổng. "
        "`cặp` = hai từ liền nhau trên một dòng ghép thành một âm tiết hợp lệ (dấu hiệu bị tách, "
        "mọi khoảng hở).",
        "",
        "| Mẫu | Từ | Nối | Cặp trước | Cặp sau | Hợp lệ trước | Hợp lệ sau |",
        "|---|---|---|---|---|---|---|",
    ]
    total = {"words": 0.0, "joins": 0.0, "pairs_before": 0.0, "pairs_after": 0.0}
    for doc_id, r in sorted(rows.items()):
        if r is None:
            out.append(f"| {doc_id} | lỗi trích xuất | | | | | |")
            continue
        for k in total:
            total[k] += r[k]
        out.append(
            f"| {doc_id} | {r['words']:.0f} | {r['joins']:.0f} | {r['pairs_before']:.0f} | "
            f"{r['pairs_after']:.0f} | {r['valid_before']:.4f} | {r['valid_after']:.4f} |"
        )
    out.append(
        f"| **Tổng** | {total['words']:.0f} | {total['joins']:.0f} | {total['pairs_before']:.0f} "
        f"| {total['pairs_after']:.0f} | | |"
    )
    return NL.join(out) + NL


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--out", type=Path, default=Path("eval/out/split_syllables.md"))
    args = parser.parse_args(argv)
    settings = Settings()
    settings = settings.model_copy(
        update={"extraction": settings.extraction.model_copy(update={"split_join": True})}
    )
    rows = {
        doc_id: measure(pdf, settings)
        for doc_id, pdf in sample_files(args.samples, args.ids).items()
    }
    text = table(rows, settings)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
