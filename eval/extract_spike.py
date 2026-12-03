"""Extraction spike: pdfplumber vs poppler ``pdftotext`` on real samples and synthetic fixtures.

Runs inside the project Docker image only (poppler; DECISIONS.md): ``make spike``, i.e.
``python -m eval.extract_spike`` from the repository root.
Never outputs document text. Results are counts and ratios; real samples are identified by
anonymous ids (S01, S02, ...) whose mapping to file names is written to a git-ignored file.

Outputs in --out (default eval/out, git-ignored):
  extraction_spike.json   every metric, per document and extractor
  extraction_tables.md    tables pasted into docs/findings/extraction.md
  sample_ids.tsv          id -> file name (local only, never commit)
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import time
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pdfplumber
import structlog
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from eval.vn_syllable import TokenKind, classify, clean
from plagcheck.config import Settings

log = structlog.get_logger()

REPEATED_LINE_MIN_PAGE_SHARE = 0.5  # spike-only heuristic: a line on >= half the pages
REPEATED_LINE_MIN_PAGES = 3
SHORT_TOKEN_MAX_LEN = 2  # over-split words show up as a surplus of 1-2 letter fragments
SCAN_LIKE_IMAGE_COVERAGE = 0.8  # a near-empty page this covered by images looks scanned
# Spike-only exploration of pdfplumber word grouping (x_tolerance always from Settings).
PLUMBER_VARIANTS: dict[str, dict[str, Any]] = {
    "text_flow": {"use_text_flow": True},
    "y_tol_6": {"y_tolerance": 6},
    "text_flow+y_tol_6": {"use_text_flow": True, "y_tolerance": 6},
}
_DIGITS = re.compile(r"\d+")
_SPACES = re.compile(r"\s+")
_URL_OR_EMAIL = re.compile(r"(https?://|www\.|\.com\b|\.vn\b|@[\w-]+\.|download)", re.IGNORECASE)


class PopplerMissingError(RuntimeError):
    pass


# ----------------------------------------------------------------------------- metrics


@dataclass(slots=True)
class TextStats:
    """Token-level quality counts for one extractor on one document."""

    tokens: int = 0
    letter_tokens: int = 0
    short_letter_tokens: int = 0
    kinds: dict[str, int] = field(default_factory=dict)
    non_nfc_tokens: int = 0
    ligature_chars: int = 0
    private_use_chars: int = 0
    replacement_chars: int = 0

    @classmethod
    def of(cls, tokens: Sequence[str]) -> TextStats:
        kinds: Counter[TokenKind] = Counter()
        short = 0
        for token in tokens:
            kind = classify(token)
            kinds[kind] += 1
            if kind != TokenKind.SKIP and len(clean(token)) <= SHORT_TOKEN_MAX_LEN:
                short += 1
        text = "".join(tokens)
        return cls(
            tokens=len(tokens),
            letter_tokens=sum(n for k, n in kinds.items() if k != TokenKind.SKIP),
            short_letter_tokens=short,
            kinds={k.value: kinds.get(k, 0) for k in TokenKind},
            non_nfc_tokens=sum(1 for t in tokens if unicodedata.normalize("NFC", t) != t),
            ligature_chars=sum(1 for ch in text if "\ufb00" <= ch <= "\ufb06"),
            private_use_chars=sum(1 for ch in text if "\ue000" <= ch <= "\uf8ff"),
            replacement_chars=text.count("\ufffd"),
        )

    def ratio(self, kind: TokenKind, *, exclude_ascii: bool = False) -> float | None:
        denominator = self.letter_tokens
        if exclude_ascii:
            denominator -= self.kinds.get(TokenKind.ASCII_OTHER.value, 0)
        return self.kinds.get(kind.value, 0) / denominator if denominator else None

    @property
    def short_ratio(self) -> float | None:
        return self.short_letter_tokens / self.letter_tokens if self.letter_tokens else None


@dataclass(slots=True)
class VariantResult:
    """pdfplumber with other word-grouping options, compared with pdftotext."""

    tokens: int
    valid: float | None
    short: float | None
    agreement: float | None


@dataclass(slots=True)
class ExtractorResult:
    extractor: str
    seconds: float = 0.0
    pages: int = 0
    near_empty_pages: int = 0
    image_only_pages: int | None = None  # pdfplumber only: near-empty pages with any image
    scan_like_pages: int | None = None  # pdfplumber only: near-empty, images cover most of it
    stats: TextStats = field(default_factory=TextStats)
    repeated_lines: int = 0  # pdftotext only: recurring header/footer/watermark lines
    repeated_line_max_share: float = 0.0
    repeated_line_has_url_or_email: bool = False
    truth_recall: float | None = None  # synthetic fixtures only
    error: str | None = None

    @property
    def near_empty_share(self) -> float:
        return self.near_empty_pages / self.pages if self.pages else 1.0

    @property
    def has_text_layer(self) -> bool:
        return self.error is None and self.near_empty_pages < self.pages


@dataclass(slots=True)
class DocResult:
    doc_id: str
    kind: str  # "sample" | "synthetic"
    size_bytes: int
    producer: str
    expected_error: str | None
    plumber: ExtractorResult
    poppler: ExtractorResult
    agreement: float | None = None  # Dice of the two token multisets
    verdict_strict: str = ""  # pdfplumber, valid ratio over all letter tokens
    verdict_lenient: str = ""  # pdfplumber, valid ratio with ASCII non-syllables left out
    verdict_poppler: str = ""  # pdftotext, strict
    variants: dict[str, VariantResult] = field(default_factory=dict)


def _non_space_chars(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def _repeated_lines(pages: Sequence[str]) -> tuple[int, float, bool]:
    """Lines (digits masked) that recur on many pages: running headers, footers, watermarks."""
    seen: Counter[str] = Counter()
    for page in pages:
        lines = {_DIGITS.sub("#", _SPACES.sub(" ", ln).strip()) for ln in page.splitlines()}
        seen.update(ln for ln in lines if len(ln) >= 5)
    non_empty = sum(1 for p in pages if p.strip()) or 1
    repeated = {
        ln: n
        for ln, n in seen.items()
        if n >= REPEATED_LINE_MIN_PAGES and n / non_empty >= REPEATED_LINE_MIN_PAGE_SHARE
    }
    max_share = max(repeated.values(), default=0) / non_empty
    return len(repeated), max_share, any(_URL_OR_EMAIL.search(ln) for ln in repeated)


def _nfc_lower(tokens: Iterable[str]) -> Counter[str]:
    return Counter(unicodedata.normalize("NFC", t).lower() for t in tokens)


def dice(a: Iterable[str], b: Iterable[str]) -> float | None:
    ca, cb = _nfc_lower(a), _nfc_lower(b)
    total = sum(ca.values()) + sum(cb.values())
    return 2 * sum((ca & cb).values()) / total if total else None


def recall(found: Iterable[str], expected: Iterable[str]) -> float | None:
    ce = _nfc_lower(expected)
    return sum((_nfc_lower(found) & ce).values()) / sum(ce.values()) if ce else None


# ----------------------------------------------------------------------------- extractors


def image_coverage(page: Page) -> float:
    """Share of the page area under images (overlaps counted twice, capped at 1)."""
    area = 0.0
    for im in page.images:
        width = min(im["x1"], page.width) - max(im["x0"], 0)
        height = min(im["bottom"], page.height) - max(im["top"], 0)
        area += max(width, 0) * max(height, 0)
    return min(area / (page.width * page.height), 1.0) if page.width and page.height else 0.0


def run_pdfplumber(
    pdf: Path, settings: Settings, password: str = "", **word_options: Any
) -> tuple[ExtractorResult, list[str]]:
    """``word_options`` go to ``extract_words`` on top of ``x_tolerance`` from Settings."""
    result = ExtractorResult("pdfplumber")
    options = {"x_tolerance": settings.extraction.x_tolerance, **word_options}
    tokens: list[str] = []
    start = time.perf_counter()
    try:
        with pdfplumber.open(pdf, password=password) as doc:
            result.image_only_pages = 0
            result.scan_like_pages = 0
            for page in doc.pages:
                words = page.extract_words(**options)
                tokens.extend(w["text"] for w in words)
                chars = sum(1 for c in page.chars if not c["text"].isspace())
                if chars < settings.quality.near_empty_page_chars:
                    result.near_empty_pages += 1
                    if page.images:
                        result.image_only_pages += 1
                    if image_coverage(page) >= SCAN_LIKE_IMAGE_COVERAGE:
                        result.scan_like_pages += 1
                result.pages += 1
                page.close()
    except PdfminerException as exc:
        result.error = type(exc.args[0]).__name__ if exc.args else type(exc).__name__
    except Exception as exc:  # a broken sample must not stop the whole spike
        result.error = type(exc).__name__
    result.seconds = time.perf_counter() - start
    result.stats = TextStats.of(tokens)
    return result, tokens


def require_poppler(binary: str) -> str:
    """Return the poppler version line, or refuse to run (xpdf gives different results)."""
    done = subprocess.run([binary, "-v"], capture_output=True, text=True, check=False, timeout=30)
    banner = done.stdout + done.stderr
    if "poppler" not in banner.lower():
        raise PopplerMissingError(f"{binary} is not poppler: run the spike via `make spike`")
    return banner.splitlines()[0]


def run_poppler(
    pdf: Path, settings: Settings, password: str = ""
) -> tuple[ExtractorResult, list[str]]:
    result = ExtractorResult("pdftotext")
    cmd = [settings.extraction.pdftotext_bin, "-enc", "UTF-8"]
    if password:
        cmd += ["-upw", password]
    start = time.perf_counter()
    try:
        done = subprocess.run(
            [*cmd, str(pdf), "-"],
            capture_output=True,
            check=False,
            timeout=settings.extraction.pdftotext_timeout_s,
        )
    except subprocess.TimeoutExpired:
        result.seconds = time.perf_counter() - start
        result.error = "TIMEOUT"
        return result, []
    result.seconds = time.perf_counter() - start
    if done.returncode != 0:
        wrong_password = b"password" in done.stderr.lower()
        result.error = "PasswordError" if wrong_password else f"exit {done.returncode}"
        return result, []
    pages = done.stdout.decode("utf-8", errors="replace").split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]  # pdftotext ends every page, including the last, with \f
    result.pages = len(pages)
    result.near_empty_pages = sum(
        1 for p in pages if _non_space_chars(p) < settings.quality.near_empty_page_chars
    )
    tokens = [t for p in pages for t in p.split()]
    result.stats = TextStats.of(tokens)
    result.repeated_lines, result.repeated_line_max_share, result.repeated_line_has_url_or_email = (
        _repeated_lines(pages)
    )
    return result, tokens


# ----------------------------------------------------------------------------- verdicts


def verdict(doc: DocResult, r: ExtractorResult, settings: Settings, *, lenient: bool) -> str:
    """What the M1 quality gates (current thresholds) would decide for this extraction."""
    if doc.size_bytes > settings.limits.max_file_bytes or r.pages > settings.limits.max_pages:
        return "TOO_LARGE"
    if r.error:
        return "ENCRYPTED_PDF" if "Password" in r.error else f"ERROR({r.error})"
    if r.near_empty_share > settings.quality.scanned_page_ratio:
        return "SCANNED_PDF"
    valid = r.stats.ratio(TokenKind.VALID, exclude_ascii=lenient) or 0.0
    if valid < settings.quality.min_valid_syllable_ratio:
        return "UNREADABLE_TEXT"
    glued = r.stats.ratio(TokenKind.GLUED) or 0.0
    if glued > settings.quality.max_glued_token_ratio:
        return "GLUED"
    return "OK"


def _producer(pdf: Path, password: str) -> str:
    try:
        with pdfplumber.open(pdf, password=password) as doc:
            return str(doc.metadata.get("Producer", "?"))[:40]
    except Exception:
        return "?"


def analyse(
    pdf: Path,
    doc_id: str,
    kind: str,
    settings: Settings,
    *,
    password: str = "",
    truth: dict[str, Any] | None = None,
) -> DocResult:
    plumber, plumber_tokens = run_pdfplumber(pdf, settings, password)
    poppler, poppler_tokens = run_poppler(pdf, settings, password)
    if truth is not None:
        expected = [t for line in truth["lines"] for t in line["text"].split()]
        plumber.truth_recall = recall(plumber_tokens, expected)
        poppler.truth_recall = recall(poppler_tokens, expected)
    doc = DocResult(
        doc_id=doc_id,
        kind=kind,
        size_bytes=pdf.stat().st_size,
        producer=_producer(pdf, password),
        expected_error=truth.get("expected_error") if truth else None,
        plumber=plumber,
        poppler=poppler,
        agreement=dice(plumber_tokens, poppler_tokens),
    )
    doc.verdict_strict = verdict(doc, plumber, settings, lenient=False)
    doc.verdict_lenient = verdict(doc, plumber, settings, lenient=True)
    doc.verdict_poppler = verdict(doc, poppler, settings, lenient=False)
    if plumber.has_text_layer:
        for name, options in PLUMBER_VARIANTS.items():
            alt, alt_tokens = run_pdfplumber(pdf, settings, password, **options)
            doc.variants[name] = VariantResult(
                tokens=alt.stats.tokens,
                valid=alt.stats.ratio(TokenKind.VALID),
                short=alt.stats.short_ratio,
                agreement=dice(alt_tokens, poppler_tokens),
            )
    log.info(
        "spike_document",
        doc_id=doc_id,
        pages=plumber.pages,
        plumber_s=round(plumber.seconds, 2),
        poppler_s=round(poppler.seconds, 2),
        verdict=doc.verdict_strict,
    )
    return doc


# ----------------------------------------------------------------------------- report


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{100 * x:.1f}%"


def _rate(pages: int, seconds: float) -> str:
    return f"{pages / seconds:.1f} pages/s" if seconds > 0 else "-"


def _row(cells: Iterable[object]) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def _table(header: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    return [_row(header), _row("---" for _ in header), *(_row(r) for r in rows)]


def _stats_cells(r: ExtractorResult) -> list[str]:
    s = r.stats
    return [
        f"{s.tokens:,}",
        _pct(s.ratio(TokenKind.VALID)),
        _pct(s.ratio(TokenKind.VALID, exclude_ascii=True)),
        _pct(s.ratio(TokenKind.ASCII_OTHER)),
        _pct(s.ratio(TokenKind.GLUED)),
        _pct(s.ratio(TokenKind.INVALID)),
    ]


def _sample_rows(samples: Sequence[DocResult]) -> list[str]:
    header = [
        "ID",
        "pages",
        "MB",
        "near-empty",
        "image-only",
        "scan-like",
        "tokens (plumber)",
        "valid",
        "valid excl. ASCII",
        "ASCII other",
        "glued",
        "invalid",
        "tokens (poppler)",
        "valid (poppler)",
        "glued (poppler)",
        "agreement",
        "repeated lines",
        "verdict plumber strict / lenient / poppler",
        "s plumber / poppler",
    ]
    rows = []
    for d in samples:
        p, q = d.plumber, d.poppler
        rows.append(
            [
                d.doc_id,
                p.pages,
                f"{d.size_bytes / 1e6:.1f}",
                p.near_empty_pages,
                p.image_only_pages,
                p.scan_like_pages,
                *_stats_cells(p),
                f"{q.stats.tokens:,}",
                _pct(q.stats.ratio(TokenKind.VALID)),
                _pct(q.stats.ratio(TokenKind.GLUED)),
                _pct(d.agreement),
                f"{q.repeated_lines}{' (url/email)' if q.repeated_line_has_url_or_email else ''}",
                f"{d.verdict_strict} / {d.verdict_lenient} / {d.verdict_poppler}",
                f"{p.seconds:.1f} / {q.seconds:.1f}",
            ]
        )
    return _table(header, rows)


def _verdict_counts(samples: Sequence[DocResult]) -> list[str]:
    columns: dict[str, Callable[[DocResult], str]] = {
        "pdfplumber strict": lambda d: d.verdict_strict,
        "pdfplumber lenient": lambda d: d.verdict_lenient,
        "pdftotext strict": lambda d: d.verdict_poppler,
    }
    counts = {name: Counter(fn(d) for d in samples) for name, fn in columns.items()}
    verdicts = sorted({v for c in counts.values() for v in c})
    return _table(["verdict", *columns], [[v, *(counts[n][v] for n in columns)] for v in verdicts])


def _aggregates(text_docs: Sequence[DocResult]) -> list[str]:
    def col(fn: Callable[[DocResult], float | None]) -> list[float]:
        return [v for v in (fn(d) for d in text_docs) if v is not None]

    def variant(name: str) -> Callable[[DocResult], float | None]:
        return lambda d: d.variants[name].agreement if name in d.variants else None

    metrics = {
        "valid (plumber)": col(lambda d: d.plumber.stats.ratio(TokenKind.VALID)),
        "valid excl. ASCII (plumber)": col(
            lambda d: d.plumber.stats.ratio(TokenKind.VALID, exclude_ascii=True)
        ),
        "valid (poppler)": col(lambda d: d.poppler.stats.ratio(TokenKind.VALID)),
        "ASCII other (plumber)": col(lambda d: d.plumber.stats.ratio(TokenKind.ASCII_OTHER)),
        "glued (plumber)": col(lambda d: d.plumber.stats.ratio(TokenKind.GLUED)),
        "glued (poppler)": col(lambda d: d.poppler.stats.ratio(TokenKind.GLUED)),
        "invalid (plumber)": col(lambda d: d.plumber.stats.ratio(TokenKind.INVALID)),
        "agreement plumber/poppler": col(lambda d: d.agreement),
        **{f"agreement, plumber {name}": col(variant(name)) for name in PLUMBER_VARIANTS},
    }
    out = _table(
        ["metric", "min", "median", "max"],
        [
            [name, _pct(min(v)), _pct(statistics.median(v)), _pct(max(v))]
            for name, v in metrics.items()
            if v
        ],
    )
    pages = sum(d.plumber.pages for d in text_docs)
    t_plumber = sum(d.plumber.seconds for d in text_docs)
    t_poppler = sum(d.poppler.seconds for d in text_docs)
    return [
        *out,
        "",
        f"Speed on {pages:,} pages: pdfplumber {t_plumber:.0f} s ({_rate(pages, t_plumber)}), "
        f"pdftotext {t_poppler:.0f} s ({_rate(pages, t_poppler)}).",
    ]


def _word_grouping(text_docs: Sequence[DocResult]) -> list[str]:
    header = [
        "ID",
        "short <= 2 plumber / poppler",
        "agreement (spike settings)",
        *(f"agreement {name}" for name in PLUMBER_VARIANTS),
        *(f"valid {name}" for name in PLUMBER_VARIANTS),
    ]
    rows = []
    for d in text_docs:
        variants = [d.variants.get(name) for name in PLUMBER_VARIANTS]
        rows.append(
            [
                d.doc_id,
                f"{_pct(d.plumber.stats.short_ratio)} / {_pct(d.poppler.stats.short_ratio)}",
                _pct(d.agreement),
                *(_pct(v.agreement if v else None) for v in variants),
                *(_pct(v.valid if v else None) for v in variants),
            ]
        )
    return _table(header, rows)


def _synthetic_rows(synthetic: Sequence[DocResult]) -> list[str]:
    return _table(
        [
            "fixture",
            "expected",
            "verdict plumber / poppler",
            "recall plumber",
            "recall poppler",
            "tokens plumber / poppler",
            "glued plumber / poppler",
            "non-NFC tokens",
            "ligatures",
        ],
        [
            [
                d.doc_id,
                d.expected_error or "OK",
                f"{d.verdict_strict} / {d.verdict_poppler}",
                _pct(d.plumber.truth_recall),
                _pct(d.poppler.truth_recall),
                f"{d.plumber.stats.tokens} / {d.poppler.stats.tokens}",
                f"{_pct(d.plumber.stats.ratio(TokenKind.GLUED))} / "
                f"{_pct(d.poppler.stats.ratio(TokenKind.GLUED))}",
                f"{d.plumber.stats.non_nfc_tokens} / {d.poppler.stats.non_nfc_tokens}",
                f"{d.plumber.stats.ligature_chars} / {d.poppler.stats.ligature_chars}",
            ]
            for d in synthetic
        ],
    )


def render_tables(docs: Sequence[DocResult], settings: Settings, poppler_version: str) -> str:
    samples = [d for d in docs if d.kind == "sample"]
    synthetic = [d for d in docs if d.kind == "synthetic"]
    text_docs = [d for d in samples if d.plumber.has_text_layer]
    producers = Counter(d.producer for d in samples)
    out: list[str] = [
        f"Thresholds: near-empty page < {settings.quality.near_empty_page_chars} chars; "
        f"SCANNED_PDF > {settings.quality.scanned_page_ratio:.0%} near-empty pages; "
        f"UNREADABLE_TEXT < {settings.quality.min_valid_syllable_ratio:.0%} valid; "
        f"GLUED > {settings.quality.max_glued_token_ratio:.0%}; "
        f"pdfplumber x_tolerance={settings.extraction.x_tolerance}; {poppler_version}.",
        f"Producers of the real samples: {', '.join(f'{k} x{n}' for k, n in producers.items())}",
        "",
        "### Real samples: one row per document",
        "",
        *_sample_rows(samples),
        "",
        "### Real samples: verdicts under the current thresholds",
        "",
        *_verdict_counts(samples),
        "",
        f"### Real samples with a text layer ({len(text_docs)}/{len(samples)}): aggregates",
        "",
        *(_aggregates(text_docs) if text_docs else []),
        "",
        "### Real samples with a text layer: pdfplumber word grouping vs pdftotext",
        "",
        *_word_grouping(text_docs),
        "",
        "### Synthetic fixtures (tests/fixtures/make_pdfs.py, built in the Docker image)",
        "",
        *_synthetic_rows(synthetic),
    ]
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------- main


def sample_pdfs(folder: Path) -> list[Path]:
    """PDF files in ``folder``, any extension case (Linux globs are case-sensitive)."""
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")


def fixture_runs(pdf: Path, truth: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    """(doc id, password, truth) per run: a protected fixture is also opened with its password."""
    runs = [(pdf.stem, "", truth)]
    if password := truth.get("password"):
        runs.append((f"{pdf.stem}+pw", password, {**truth, "expected_error": None}))
    return runs


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="pdfplumber vs pdftotext extraction spike")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--fixtures", type=Path, default=Path("tests/fixtures/out"))
    parser.add_argument("--out", type=Path, default=Path("eval/out"))
    args = parser.parse_args(argv)

    settings = Settings()
    poppler_version = require_poppler(settings.extraction.pdftotext_bin)
    args.out.mkdir(parents=True, exist_ok=True)

    docs: list[DocResult] = []
    samples = sample_pdfs(args.samples)
    ids = {pdf: f"S{i:02d}" for i, pdf in enumerate(samples, start=1)}
    (args.out / "sample_ids.tsv").write_text(
        "".join(f"{ids[p]}\t{p.name}\n" for p in samples), encoding="utf-8"
    )
    for pdf in samples:
        docs.append(analyse(pdf, ids[pdf], "sample", settings))

    for pdf in sample_pdfs(args.fixtures):
        truth = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
        for doc_id, password, run_truth in fixture_runs(pdf, truth):
            docs.append(
                analyse(pdf, doc_id, "synthetic", settings, password=password, truth=run_truth)
            )

    (args.out / "extraction_spike.json").write_text(
        json.dumps([asdict(d) for d in docs], ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (args.out / "extraction_tables.md").write_text(
        render_tables(docs, settings, poppler_version), encoding="utf-8"
    )
    log.info("spike_done", documents=len(docs), out=str(args.out))


if __name__ == "__main__":
    main()
