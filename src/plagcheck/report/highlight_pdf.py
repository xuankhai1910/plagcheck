"""highlight.pdf: annotations on the original PDF via PyMuPDF (ARCHITECTURE.md §6.2).

The only module allowed to import PyMuPDF, and never for text extraction (AGENTS.md §2.7).
The page content is not changed: one highlight annotation per passage and page, in the color
of the passage's source, titled ``[n]`` with the popup of ``PassageView.popup``; bookmarks
"Đoạn trùng n" are added after the document's own outline.

Word boxes come from the extraction (top-left origin, PDF points), as PyMuPDF expects for an
unrotated page whose crop box starts at the origin. Rotated pages and shifted crop boxes are not
handled yet (M5 backlog); rectangles are clipped to the page.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from plagcheck.config import ReportSettings
from plagcheck.engine.models import BBox, Word
from plagcheck.report.model import PassageView


@dataclass(frozen=True, slots=True)
class Highlight:
    """One annotation written: passage number, page (from 1) and its rectangles."""

    number: int
    page: int
    rects: tuple[BBox, ...]


def _same_line(a: BBox, b: BBox, s: ReportSettings) -> bool:
    overlap = min(a.bottom, b.bottom) - max(a.top, b.top)
    low = min(a.height, b.height)
    if low <= 0 or overlap < s.line_overlap_min * low:
        return False
    return -low <= b.x0 - a.x1 <= s.word_gap_max * low


def line_rects(words: Sequence[Word], s: ReportSettings) -> list[tuple[int, BBox]]:
    """(page, rectangle) of words in reading order: consecutive words of one line merge."""
    out: list[tuple[int, BBox]] = []
    for w in words:
        if out and out[-1][0] == w.page and _same_line(out[-1][1], w.bbox, s):
            out[-1] = (w.page, out[-1][1].union(w.bbox))
        else:
            out.append((w.page, w.bbox))
    return out


def _rgb(color: str) -> tuple[float, float, float]:
    return (int(color[1:3], 16) / 255, int(color[3:5], 16) / 255, int(color[5:7], 16) / 255)


def _clip(box: BBox, page: pymupdf.Page) -> pymupdf.Rect | None:
    rect = pymupdf.Rect(box.x0, box.top, box.x1, box.bottom) & page.rect
    return None if rect.is_empty else rect


def write_highlight(
    original: Path, out: Path, passages: Sequence[PassageView], settings: ReportSettings
) -> list[Highlight]:
    """Copy ``original`` to ``out`` with the passages highlighted; returns what was written."""
    written: list[Highlight] = []
    with pymupdf.open(original) as doc:
        toc = doc.get_toc(simple=True)
        for p in passages:
            by_page: dict[int, list[BBox]] = {}
            for page_no, box in line_rects(p.words, settings):
                by_page.setdefault(page_no, []).append(box)
            first_page = min(by_page) if by_page else p.check_pages[0]
            for page_no, boxes in sorted(by_page.items()):
                page = doc[page_no - 1]
                rects = [r for r in (_clip(b, page) for b in boxes) if r is not None]
                if not rects:
                    continue
                annot = page.add_highlight_annot(rects)
                annot.set_colors(stroke=_rgb(p.color))
                annot.set_opacity(settings.highlight_opacity)
                annot.set_info(title=f"[{p.number}]", content=p.popup, subject="plagcheck")
                annot.update()
                written.append(
                    Highlight(
                        p.number,
                        page_no,
                        tuple(BBox(r.x0, r.y0, r.x1, r.y1) for r in rects),
                    )
                )
            toc.append([1, f"Đoạn trùng {p.number}", first_page])
        doc.set_toc(toc)
        doc.save(out, garbage=1, deflate=True)
    return written


@dataclass(frozen=True, slots=True)
class WrittenAnnotation:
    """An annotation read back from a highlight file (tests, ``make demo``)."""

    title: str
    content: str
    page: int
    rect: BBox
    page_width: float
    page_height: float


def read_highlight(path: Path) -> tuple[list[WrittenAnnotation], list[tuple[str, int]]]:
    """Highlight annotations and bookmarks (title, page) of a PDF."""
    annotations: list[WrittenAnnotation] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            for annot in page.annots():
                if annot.type[1] != "Highlight":
                    continue
                r = annot.rect
                annotations.append(
                    WrittenAnnotation(
                        annot.info.get("title", ""),
                        annot.info.get("content", ""),
                        page.number + 1,
                        BBox(r.x0, r.y0, r.x1, r.y1),
                        page.rect.width,
                        page.rect.height,
                    )
                )
        bookmarks = [(title, page) for _, title, page in doc.get_toc(simple=True)]
    return annotations, bookmarks
