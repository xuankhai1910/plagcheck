"""pdfplumber extraction: words with font name and size, lines, per-page measurements.

ARCHITECTURE.md §3.5 and §5.2 steps 1-3. Also enforces the upload limits (file size, page count)
and refuses PDFs that need a user password. A PDF with only an owner password (copying
forbidden) opens normally: the restriction is not enforced by the parser.

Coordinates are relative to the page box pdfplumber reports (top-left origin, points) and are
clipped to it, so every word bbox lies on its page.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pdfplumber
import structlog
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfplumber.page import Page as PlumberPage
from pdfplumber.utils.exceptions import PdfminerException

from plagcheck.config import Settings
from plagcheck.engine.models import BBox, ErrorCode, Line, Page, PlagcheckError, Word

log = structlog.get_logger(__name__)

# Words on the same line overlap vertically by at least this share of the smaller word height.
SAME_LINE_MIN_OVERLAP = 0.5


def quiet_pdfminer() -> None:
    """pdfminer logs one warning per broken font descriptor (findings 4.5): keep errors only."""
    logging.getLogger("pdfminer").setLevel(logging.ERROR)


def check_file_size(pdf: Path, settings: Settings) -> None:
    size = pdf.stat().st_size
    if size > settings.limits.max_file_bytes:
        raise PlagcheckError(ErrorCode.TOO_LARGE, "file_too_large")


def _is_password_error(exc: BaseException) -> bool:
    cause = exc.args[0] if isinstance(exc, PdfminerException) and exc.args else exc
    return isinstance(cause, PDFPasswordIncorrect)


def image_coverage(page: PlumberPage) -> float:
    """Share of the page area under images (overlaps counted twice, capped at 1)."""
    area = 0.0
    for im in page.images:
        width = min(float(im["x1"]), float(page.width)) - max(float(im["x0"]), 0.0)
        height = min(float(im["bottom"]), float(page.height)) - max(float(im["top"]), 0.0)
        area += max(width, 0.0) * max(height, 0.0)
    page_area = float(page.width) * float(page.height)
    return min(area / page_area, 1.0) if page_area else 0.0


def _most_common(values: Sequence[Any]) -> Any:
    return Counter(values).most_common(1)[0][0] if values else None


def _clip(value: float, high: float) -> float:
    return min(max(value, 0.0), high)


def _word(
    raw: dict[str, Any], number: int, origin: tuple[float, float], size: tuple[float, float]
) -> Word:
    ox, oy = origin
    width, height = size
    chars = raw.get("chars") or []
    font = _most_common([c["fontname"] for c in chars])
    font_size = _most_common([round(float(c["size"]), 1) for c in chars])
    bbox = BBox(
        _clip(float(raw["x0"]) - ox, width),
        _clip(float(raw["top"]) - oy, height),
        _clip(float(raw["x1"]) - ox, width),
        _clip(float(raw["bottom"]) - oy, height),
    )
    return Word(
        str(raw["text"]),
        number,
        bbox,
        str(font) if font is not None else None,
        float(font_size) if font_size is not None else None,
    )


def _same_line(line_box: BBox, word: BBox) -> bool:
    overlap = min(line_box.bottom, word.bottom) - max(line_box.top, word.top)
    smaller = min(line_box.height, word.height)
    if smaller <= 0:
        return overlap >= 0
    return overlap >= SAME_LINE_MIN_OVERLAP * smaller


def group_lines(words: Sequence[Word]) -> tuple[Line, ...]:
    """Split words, in reading order, into lines: a word starts a new line when it does not
    overlap the current line vertically, or when it jumps back to the left."""
    lines: list[Line] = []
    current: list[Word] = []
    box: BBox | None = None
    for word in words:
        if (
            box is not None
            and current
            and (not _same_line(box, word.bbox) or word.bbox.x0 < current[-1].bbox.x0)
        ):
            lines.append(Line(tuple(current)))
            current, box = [], None
        current.append(word)
        box = word.bbox if box is None else box.union(word.bbox)
    if current:
        lines.append(Line(tuple(current)))
    return tuple(lines)


def _page(page: PlumberPage, number: int, settings: Settings) -> Page:
    x0, top, x1, bottom = (float(v) for v in page.bbox)
    width, height = x1 - x0, bottom - top
    raw_words = page.extract_words(
        x_tolerance=settings.extraction.x_tolerance,
        use_text_flow=settings.extraction.use_text_flow,
        return_chars=True,
    )
    words = [_word(w, number, (x0, top), (width, height)) for w in raw_words if str(w["text"])]
    chars = sum(1 for c in page.chars if not str(c["text"]).isspace())
    return Page(
        number=number,
        width=width,
        height=height,
        lines=group_lines(words),
        chars=chars,
        near_empty=chars < settings.quality.near_empty_page_chars,
        image_coverage=image_coverage(page),
    )


def extract(pdf: Path, settings: Settings, password: str | None = None) -> tuple[Page, ...]:
    """Every page of ``pdf`` with words, lines, character count and image coverage.

    Raises PlagcheckError: TOO_LARGE (file size, page count), ENCRYPTED_PDF (user password
    missing or wrong), INTERNAL (the parser cannot read the file).
    """
    quiet_pdfminer()
    check_file_size(pdf, settings)
    try:
        with pdfplumber.open(pdf, password=password or "") as doc:
            if len(doc.pages) > settings.limits.max_pages:
                raise PlagcheckError(ErrorCode.TOO_LARGE, "too_many_pages")
            pages = []
            for number, page in enumerate(doc.pages, start=1):
                pages.append(_page(page, number, settings))
                page.close()  # release the parsed layout: long theses otherwise hold it all
    except PlagcheckError:
        raise
    except Exception as exc:
        if _is_password_error(exc):
            raise PlagcheckError(ErrorCode.ENCRYPTED_PDF, "password_required") from exc
        log.warning("pdfplumber_failed", error=type(exc).__name__)
        raise PlagcheckError(ErrorCode.INTERNAL, "pdf_parse_error") from exc
    return tuple(pages)
