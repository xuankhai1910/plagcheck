"""Non-standard characters per sample (``make char-scan``): legacy look-alikes, symbols.

Runs the engine's gate on every sample with an id and counts, on the words of the extraction it
keeps (before normalization), each character that is not printable ASCII, whitespace, a
Vietnamese letter or common punctuation. Prints code points, Unicode names and counts only:
never text (AGENTS.md §6). Letters in the list may be legacy-font look-alikes (like U+01A3 for
U+01B0) to propose for ``quality.LEGACY_CHARS``; the table itself is changed by hand only.
Table in ``eval/out/char_scan.md``. Docker image only (poppler).
"""

from __future__ import annotations

import argparse
import sys
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

import structlog

from eval.gate_check import EXIT_UNKNOWN_SAMPLES, UnknownSamplesError, sample_files
from plagcheck.config import Settings
from plagcheck.engine.extract.quality import LEGACY_CHARS, extract_checked
from plagcheck.engine.models import PlagcheckError

log = structlog.get_logger()
EXIT_OK = 0

_BASES = "aăâeêioôơuưy"
_TONES = ("", *(chr(c) for c in (0x0300, 0x0301, 0x0309, 0x0303, 0x0323)))  # grave..dot


def vietnamese_letters() -> frozenset[str]:
    """Every precomposed Vietnamese letter (vowels with or without tone, đ), both cases."""
    letters = {"đ", "Đ"}
    for base in _BASES:
        for tone in _TONES:
            letter = unicodedata.normalize("NFC", base + tone)
            letters.update({letter, letter.upper()})
    return frozenset(letters)


VIETNAMESE = vietnamese_letters()
# Common punctuation and symbols of theses: quotes, dashes, ellipsis, bullets, degree, maths.
COMMON = frozenset(
    chr(c)
    for c in (
        *(0x201C, 0x201D, 0x2018, 0x2019, 0x2013, 0x2014, 0x2026, 0x2022),
        *(0x00B7, 0x00AB, 0x00BB, 0x00B0, 0x00D7, 0x2192, 0x2264, 0x2265),
    )
)


def is_standard(ch: str) -> bool:
    return (
        (ch.isascii() and (ch.isprintable() or ch.isspace()))
        or ch.isspace()
        or ch in VIETNAMESE
        or ch in COMMON
    )


def count_chars(words: Iterable[str]) -> Counter[str]:
    """Non-standard characters of NFC words (as extracted, legacy look-alikes not replaced)."""
    found: Counter[str] = Counter()
    for word in words:
        for ch in unicodedata.normalize("NFC", word):
            if not is_standard(ch):
                found[ch] += 1
    return found


def render(per_sample: Mapping[str, Counter[str]]) -> str:
    total: Counter[str] = Counter()
    samples: Counter[str] = Counter()
    for counts in per_sample.values():
        total.update(counts)
        samples.update(counts.keys())
    out = [
        f"{len(per_sample)} mẫu qua cổng. Ký tự ngoài chữ tiếng Việt chuẩn + ASCII "
        "+ dấu câu thông dụng.\n\n",
        "| Mã | Tên Unicode | Loại | Số lần | Số mẫu | Mẫu (số lần) | Trong LEGACY_CHARS |\n",
        "|---|---|---|---|---|---|---|\n",
    ]
    for ch, n in total.most_common():
        where = ", ".join(
            f"{doc} ({per_sample[doc][ch]})"
            for doc in sorted(per_sample, key=lambda d: -per_sample[d][ch])
            if per_sample[doc][ch]
        )
        out.append(
            f"| U+{ord(ch):04X} | {unicodedata.name(ch, '?')} | {unicodedata.category(ch)} | {n} "
            f"| {samples[ch]} | {where} | {'có' if ch in LEGACY_CHARS else ''} |\n"
        )
    return "".join(out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="non-standard characters per sample")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--out", type=Path, default=Path("eval/out"))
    args = parser.parse_args(argv)
    try:
        files = sample_files(args.samples, args.ids)
    except UnknownSamplesError as exc:
        log.error("samples_without_id", count=exc.count)
        return EXIT_UNKNOWN_SAMPLES
    settings = Settings()
    per_sample: dict[str, Counter[str]] = {}
    for doc_id in sorted(files, key=lambda i: int(i[1:])):
        try:
            result = extract_checked(files[doc_id], settings)
        except PlagcheckError:
            continue
        per_sample[doc_id] = count_chars(w.text for w in result.words)
        log.info("char_scan", doc=doc_id, distinct=len(per_sample[doc_id]))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "char_scan.md").write_text(render(per_sample), encoding="utf-8")
    log.info("char_scan_done", samples=len(per_sample), table=str(args.out / "char_scan.md"))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
