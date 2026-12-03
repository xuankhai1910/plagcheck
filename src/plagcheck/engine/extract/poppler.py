"""Fallback extractor: poppler ``pdftotext -bbox-layout`` (ARCHITECTURE.md §3.5, §5.2 step 4).

Runs the binary, parses its XHTML (page / flow / block / line / word with ``xMin yMin xMax yMax``,
top-left origin, points) with the standard library. The XHTML is poppler's output, not a file
from the user; characters that XML 1.0 forbids (control codes from broken fonts) are replaced
before parsing. Words carry no font name or size: the ``code`` zone rule is off for this path.

``-bbox-layout`` can write the pieces of one word as separate ``<word>`` elements that touch (on
one real sample, 42% of neighbouring pairs: findings 9.10); plain ``pdftotext`` joins them.
Neighbours on a line closer than ``extraction.pdftotext_join_gap`` x the word height are joined
here, with the union of their boxes.

Only poppler is accepted: xpdf's ``pdftotext`` has no ``-bbox-layout`` and splits words
differently (DECISIONS.md).
"""

from __future__ import annotations

import re
import subprocess
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import structlog

from plagcheck.config import Settings
from plagcheck.engine.models import BBox, ErrorCode, Line, Page, PlagcheckError, Word

log = structlog.get_logger(__name__)

_XML_FORBIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_VERSION_TIMEOUT_S = 30


@lru_cache(maxsize=4)
def require_poppler(binary: str) -> str:
    """The version banner of ``binary``; PlagcheckError(INTERNAL) unless it is poppler."""
    try:
        done = subprocess.run(
            [binary, "-v"], capture_output=True, text=True, check=False, timeout=_VERSION_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PlagcheckError(ErrorCode.INTERNAL, "pdftotext_missing") from exc
    banner = done.stdout + done.stderr
    if "poppler" not in banner.lower():
        raise PlagcheckError(ErrorCode.INTERNAL, "pdftotext_not_poppler")
    return banner.splitlines()[0] if banner else ""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _float(element: ET.Element, name: str) -> float:
    return float(element.attrib[name])


def _clip(value: float, high: float) -> float:
    return min(max(value, 0.0), high)


def join_touching(words: list[Word], join_gap: float) -> list[Word]:
    """Join neighbouring words whose horizontal gap is at most ``join_gap`` x the height of the
    left word (negative gaps, i.e. overlaps, down to minus that height)."""
    joined: list[Word] = []
    for word in words:
        if joined:
            last = joined[-1]
            gap = word.bbox.x0 - last.bbox.x1
            height = last.bbox.height
            if -height <= gap <= join_gap * height:
                joined[-1] = Word(last.text + word.text, last.page, last.bbox.union(word.bbox))
                continue
        joined.append(word)
    return joined


def parse_bbox_layout(xhtml: str, settings: Settings) -> tuple[Page, ...]:
    """Pages of a ``pdftotext -bbox-layout`` document."""
    root = ET.fromstring(_XML_FORBIDDEN.sub("�", xhtml))
    pages: list[Page] = []
    for element in root.iter():
        if _local(element.tag) != "page":
            continue
        number = len(pages) + 1
        width, height = _float(element, "width"), _float(element, "height")
        lines: list[Line] = []
        for line_el in element.iter():
            if _local(line_el.tag) != "line":
                continue
            words = []
            for word_el in line_el:
                text = (word_el.text or "").strip()
                if _local(word_el.tag) != "word" or not text:
                    continue
                bbox = BBox(
                    _clip(_float(word_el, "xMin"), width),
                    _clip(_float(word_el, "yMin"), height),
                    _clip(_float(word_el, "xMax"), width),
                    _clip(_float(word_el, "yMax"), height),
                )
                words.append(Word(text, number, bbox))
            if words:
                joined = join_touching(words, settings.extraction.pdftotext_join_gap)
                lines.append(Line(tuple(joined)))
        chars = sum(1 for line in lines for w in line.words for ch in w.text if not ch.isspace())
        pages.append(
            Page(
                number=number,
                width=width,
                height=height,
                lines=tuple(lines),
                chars=chars,
                near_empty=chars < settings.quality.near_empty_page_chars,
            )
        )
    return tuple(pages)


def extract(pdf: Path, settings: Settings, password: str | None = None) -> tuple[Page, ...] | None:
    """Pages from pdftotext, or None if it fails or times out (the caller keeps pdfplumber).

    Raises PlagcheckError(INTERNAL) if the configured binary is not poppler.
    """
    binary = settings.extraction.pdftotext_bin
    require_poppler(binary)
    cmd = [binary, "-bbox-layout", "-enc", "UTF-8"]
    if password:
        cmd += ["-upw", password]
    try:
        done = subprocess.run(
            [*cmd, str(pdf), "-"],
            capture_output=True,
            check=False,
            timeout=settings.extraction.pdftotext_timeout_s,
        )
    except subprocess.TimeoutExpired:
        log.warning("pdftotext_timeout", timeout_s=settings.extraction.pdftotext_timeout_s)
        return None
    if done.returncode != 0:
        log.warning("pdftotext_failed", returncode=done.returncode)
        return None
    try:
        return parse_bbox_layout(done.stdout.decode("utf-8", errors="replace"), settings)
    except (ET.ParseError, KeyError, ValueError) as exc:
        log.warning("pdftotext_unparsable", error=type(exc).__name__)
        return None
