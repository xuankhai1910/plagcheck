"""Rule-based line labels: cover, toc, list_of_figures, header_footer, caption, body,
references, appendix, code (ARCHITECTURE.md §3.6).

Rules, by priority (a line keeps the first label it gets):

1. ``header_footer``: the whole line lies in the top or bottom band of the page and its text,
   digits ignored, repeats on several pages; or it is a lone page number in the band. A line with
   a URL or e-mail that repeats at the same height on most pages is a watermark, wherever that
   height is (a code listing that repeats a link here and there is not).
2. ``cover``: the pages before the first front-matter heading (``LỜI CẢM ƠN``, ``MỤC LỤC``,
   ``CHƯƠNG 1``...), at most a few pages. No such heading: no cover.
3. ``toc`` / ``list_of_figures``: from a ``MỤC LỤC`` / ``DANH MỤC HÌNH``... heading while the
   lines are entries (dot leaders, or a page number at the end), across pages. An entry is never
   a heading, so ``MỞ ĐẦU ......`` does not close the block. Outside such a block, a line with
   dot leaders and a page number is a table-of-contents line too (``list_of_figures`` when it
   starts like a caption: ``Hình 1.1 …``).
4. ``references`` / ``appendix``: from the last references heading and the first appendix
   heading (whole-line headings, not table-of-contents entries) to the next region or the end.
5. ``code``: most characters in a monospace font (pdfplumber only: pdftotext gives no font
   names), or code by content (both extractors, ``code_content_rule``): at least
   ``code_content_min_signals`` signals (ends with ``; { }``, density of ``{}()[];=<>``,
   a code keyword first and a second one (``public class``), a code identifier such as
   ``readerId``, ``_context``, ``b.Title``, ``Find(``, ``$x``, no Vietnamese word, indented past
   the page's usual left edge) and at most
   ``code_max_vietnamese_share`` Vietnamese words. A line between two code lines is code, unless
   it has too many Vietnamese words. A line of Vietnamese prose (``code_prose_guard``: at least
   ``code_prose_min_tokens`` letter tokens that the quality gate's Vietnamese branch passes) is
   never code, by any of these rules: prose put in a table stays body.
   ``code_detection``: ``font`` (font or content), ``content`` (content only) or ``off``.
6. ``caption``: ``Hình 2.1:``, ``Bảng 3.``, ``Figure 4 -``... with a separator, or without one
   when the line is centred and narrower than a full line; centred lines right below continue it.
7. ``body``: the rest.

Keyword lists live here and are tested; every number is in ``Settings.zones``.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from plagcheck.config import QualitySettings, ZoneSettings
from plagcheck.engine.extract.quality import TokenCounts, is_vietnamese_prose, page_readable
from plagcheck.engine.models import CodeDetection, ExtractionResult, Line, Page, Zone

_DASHES = "-" + chr(0x2013) + chr(0x2014)  # hyphen-minus, en dash, em dash
_DASH_CLASS = re.escape(_DASHES)  # inside [...]: a bare "-" would make a range
_ELLIPSIS = chr(0x2026)

FRONT_MATTER_HEADINGS = (
    "LỜI CẢM ƠN", "LỜI CÁM ƠN", "LỜI MỞ ĐẦU", "LỜI NÓI ĐẦU", "LỜI CAM ĐOAN", "LỜI GIỚI THIỆU",
    "MỞ ĐẦU", "PHẦN MỞ ĐẦU", "MỤC LỤC", "TÓM TẮT", "ABSTRACT", "DANH MỤC", "NHIỆM VỤ",
    "NHẬN XÉT", "CHƯƠNG 1", "CHƯƠNG I", "CHAPTER 1", "CHAPTER I", "INTRODUCTION",
    "TABLE OF CONTENTS", "CONTENTS", "LIST OF", "ACKNOWLEDGEMENT", "ACKNOWLEDGMENT", "PREFACE",
)  # fmt: skip
TOC_HEADINGS = frozenset({"MỤC LỤC", "TABLE OF CONTENTS", "CONTENTS"})
LIST_OF_FIGURES_HEADINGS = (
    "DANH MỤC HÌNH", "DANH MỤC CÁC HÌNH", "DANH MỤC BẢNG", "DANH MỤC CÁC BẢNG", "DANH MỤC BIỂU",
    "DANH MỤC CÁC BIỂU", "DANH MỤC SƠ ĐỒ", "DANH MỤC CÁC SƠ ĐỒ", "DANH SÁCH HÌNH",
    "DANH SÁCH CÁC HÌNH", "DANH SÁCH BẢNG", "DANH SÁCH CÁC BẢNG", "LIST OF FIGURES",
    "LIST OF TABLES",
)  # fmt: skip
REFERENCES_HEADINGS = frozenset(
    {
        "TÀI LIỆU THAM KHẢO",
        "DANH MỤC TÀI LIỆU THAM KHẢO",
        "DANH MỤC CÁC TÀI LIỆU THAM KHẢO",
        "REFERENCES",
        "BIBLIOGRAPHY",
    }
)
APPENDIX_HEADINGS = ("PHỤ LỤC", "CÁC PHỤ LỤC", "APPENDIX", "APPENDICES")
# Font-name fragments of monospace fonts, LaTeX ones included (LMMono, CMTT, SFTT: S32).
MONOSPACE_FONTS = (
    "mono", "courier", "consol", "menlo", "monaco", "cmtt", "sftt", "lmmono", "typewriter",
    "inconsolata", "fixed", "sourcecode",
)  # fmt: skip

_NUMBERING = re.compile(r"^(?:(?:CHƯƠNG|PHẦN|CHAPTER|PART)\s+)?(?:\d+|[IVXLC]+)(?:\.\d+)*[.:)]?\s+")
_EDGE_PUNCT = re.compile(r"^[\W_]+|[\W_]+$")
_PAGE_NUMBER = re.compile(r"(?:\d+|[ivxlcdm]+)", re.IGNORECASE)
# A page number glued to the dot leaders (and often to the last title word): "đề...........9".
_GLUED_PAGE_NUMBER = re.compile(rf"(?:[._]|{_ELLIPSIS}){{4,}}(?:\d+|[ivxlcdm]+)$", re.IGNORECASE)
_LONE_PAGE_NUMBER = re.compile(
    rf"^[{_DASH_CLASS}(\[]*\s*(?:trang|page)?\s*(?:\d+|[ivxlc]+)(?:\s*/\s*\d+)?\s*[{_DASH_CLASS})\]]*$",
    re.IGNORECASE,
)
_ROMAN = re.compile(r"^[ivxlc]+$", re.IGNORECASE)
_DIGITS = re.compile(r"\d+")
_LEADERS = re.compile(rf"(?:\.\s?){{4,}}|{_ELLIPSIS}{{2,}}|(?:_\s?){{4,}}")
_URL_OR_EMAIL = re.compile(r"https?://|www\.|@[\w-]+\.\w|\.(?:com|vn|net|org|edu)\b", re.IGNORECASE)
_CAPTION = re.compile(
    rf"^(?:Hình|Bảng|Biểu\s+đồ|Sơ\s+đồ|Ảnh|Figure|Fig\.|Table)\s+(?:\d+|[IVX]+)(?:[.{_DASH_CLASS}]\d+)*"
    rf"(?P<sep>\s*[:.{_DASH_CLASS}]|\s*$)?",
    re.IGNORECASE,
)
# Code by content (rule 5). Keywords are matched on the first word, case-sensitive; SQL in capitals.
_CODE_KEYWORDS_TEXT = """
public private protected internal static final abstract override virtual sealed readonly
class interface enum struct record def return import package namespace using var let const
function void int long bool boolean string double float char decimal async await try catch
finally throw throws extends implements echo require include #include #define #import print
printf println console.log System.out.println <?php ?> <html> <div> </div> lambda
elif fn func val SELECT FROM WHERE INSERT UPDATE DELETE CREATE ALTER DROP JOIN GROUP ORDER
VALUES SET INTO
"""
CODE_KEYWORDS = frozenset(_CODE_KEYWORDS_TEXT.split())
_CODE_SYMBOLS = frozenset("{}()[];=<>")
_CODE_ENDINGS = (";", "{", "}")
_CODE_IDENTIFIER = re.compile(
    r"^[a-z][a-z0-9]*[A-Z]\w*"  # lowerCamel: readerId
    r"|^_?[A-Za-z0-9]+_[A-Za-z0-9_]+"  # snake_case, _context
    r"|^_\w+"
    r"|[A-Za-z_]\w*\.(?:[A-Z_]\w*|\w+\()"  # member: b.Title, _context.Books, list.add(
    r"|[A-Za-z_]\w*\("  # call: FindAsync(
    r"|^[$@][A-Za-z_]\w*"  # $var, @param
)
_VIETNAMESE_EXTRA = frozenset("đĐ")
_APPENDIX_LINE = re.compile(
    rf"^(?:PHỤ\s+LỤC|Phụ\s+lục|APPENDIX|Appendix)\s+[A-Z0-9IVX]+\s*[.:{_DASH_CLASS}]"
)


@dataclass(frozen=True, slots=True)
class ZoneStats:
    """Counts only, never text (AGENTS.md §6)."""

    lines: dict[Zone, int]
    words: dict[Zone, int]
    code_rule_disabled: bool  # the font rule (pdftotext: no font names)
    content_rule: bool = True
    unreadable_pages: tuple[int, ...] = ()  # pages whose body/caption became unreadable

    @property
    def code_detection(self) -> CodeDetection:
        """``off`` when no rule ran: reports must say code lines were matched as body."""
        if not self.code_rule_disabled:
            return CodeDetection.FONT
        return CodeDetection.CONTENT if self.content_rule else CodeDetection.OFF


@dataclass(frozen=True, slots=True)
class ZoneLabels:
    """One zone per line of ``ExtractionResult.lines``, in the same order."""

    zones: tuple[Zone, ...]
    stats: ZoneStats


# ----------------------------------------------------------------------------- line helpers


def _norm(text: str) -> str:
    """Upper-case NFC text with single spaces and no punctuation at either end."""
    text = " ".join(unicodedata.normalize("NFC", text).split())
    return _EDGE_PUNCT.sub("", text).upper()


def _without_numbering(heading: str) -> str:
    return _NUMBERING.sub("", heading, count=1)


def is_entry(line: Line) -> bool:
    """A table-of-contents entry: at least two words and a page number at the end, alone or
    glued to the dot leaders (S11: ``đề...........9``)."""
    if len(line.words) < 2:
        return False
    text = line.words[-1].text
    last = _EDGE_PUNCT.sub("", text)
    if last and _PAGE_NUMBER.fullmatch(last) is not None:
        return True
    return _GLUED_PAGE_NUMBER.search(text) is not None


def has_leaders(text: str) -> bool:
    """Dot leaders ``. . . .``, ``....``, ``……`` or ``____`` between a title and a page number."""
    return _LEADERS.search(text) is not None


def is_list_line(line: Line) -> bool:
    """A line of a table of contents: a page number at the end, or dot leaders (some tables of
    contents lose their page numbers)."""
    return is_entry(line) or has_leaders(line.text)


def _is_heading(line: Line, settings: ZoneSettings) -> bool:
    return len(line.words) <= settings.heading_max_words and not is_list_line(line)


def _starts_lowercase(text: str) -> bool:
    first = next((ch for ch in text if ch.isalpha()), "")
    return first.islower()


def is_front_matter_heading(line: Line, settings: ZoneSettings) -> bool:
    """``MỤC LỤC``, ``Lời cảm ơn``, ``CHƯƠNG 1``...: a short line starting with a capital. A
    wrapped sentence whose last line starts with "danh mục của ..." is not a heading."""
    if _starts_lowercase(line.text):
        return False
    text = _norm(line.text)
    return _is_heading(line, settings) and text.startswith(FRONT_MATTER_HEADINGS)


def is_references_heading(line: Line, settings: ZoneSettings) -> bool:
    return (
        _is_heading(line, settings) and _without_numbering(_norm(line.text)) in REFERENCES_HEADINGS
    )


def is_appendix_heading(line: Line, settings: ZoneSettings) -> bool:
    """``PHỤ LỤC`` in capitals, or a short ``Phụ lục A.`` / ``Appendix 2:`` line. A body line
    that merely starts with "Phụ lục 1 trình bày..." is not a heading."""
    if not _is_heading(line, settings):
        return False
    text = unicodedata.normalize("NFC", line.text).strip()
    letters = [ch for ch in text if ch.isalpha()]
    capitals = bool(letters) and all(ch.isupper() for ch in letters)
    starts = _norm(text).startswith(APPENDIX_HEADINGS)
    return (capitals and starts) or _APPENDIX_LINE.match(text) is not None


def is_monospace(font: str | None) -> bool:
    name = (font or "").lower()
    return any(fragment in name for fragment in MONOSPACE_FONTS)


def _header_key(text: str) -> str:
    """Text of a running header/footer with page numbers blanked out."""
    text = " ".join(unicodedata.normalize("NFC", text).lower().split())
    if _ROMAN.fullmatch(text):
        return "#"
    return _DIGITS.sub("#", text)


def _in_edge_band(line: Line, page: Page, settings: ZoneSettings) -> bool:
    box, band = line.bbox, settings.edge_band * page.height
    return box.bottom <= band or box.top >= page.height - band


def _width(line: Line) -> float:
    return line.bbox.x1 - line.bbox.x0


def _centred(line: Line, page: Page, full_width: float, settings: ZoneSettings) -> bool:
    centre = (line.bbox.x0 + line.bbox.x1) / 2
    return (
        abs(centre - page.width / 2) <= settings.caption_center_tolerance * page.width
        and _width(line) <= settings.caption_max_width_share * full_width
    )


def _full_line_width(lines: Sequence[Line]) -> float:
    """The usual width of a full text line: 90th percentile over lines of five words or more."""
    widths = sorted(_width(line) for line in lines if len(line.words) >= 5)
    return widths[int(0.9 * (len(widths) - 1))] if widths else 0.0


# ----------------------------------------------------------------------------- rules


def _relative_top(line: Line, page: Page) -> float:
    return line.bbox.top / page.height


def _header_footer(
    lines: Sequence[Line], pages: dict[int, Page], settings: ZoneSettings
) -> set[int]:
    banded: dict[str, set[int]] = defaultdict(set)
    marked: dict[str, list[tuple[float, int]]] = defaultdict(list)  # key -> (relative top, page)
    for line in lines:
        key = _header_key(line.text)
        if _in_edge_band(line, pages[line.page], settings):
            banded[key].add(line.page)
        if _URL_OR_EMAIL.search(line.text):
            marked[key].append((_relative_top(line, pages[line.page]), line.page))
    found = set()
    watermark_pages = max(settings.min_repeat_pages, settings.watermark_min_page_share * len(pages))
    for i, line in enumerate(lines):
        key = _header_key(line.text)
        page = pages[line.page]
        repeated = len(banded.get(key, ())) >= settings.min_repeat_pages
        lone_number = _LONE_PAGE_NUMBER.fullmatch(line.text.strip()) is not None
        in_band = _in_edge_band(line, page, settings) and (repeated or lone_number)
        same_text = marked.get(key, [])
        if in_band or _same_height_pages(line, page, same_text, settings) >= watermark_pages:
            found.add(i)
    return found


def _same_height_pages(
    line: Line, page: Page, same_text: Sequence[tuple[float, int]], settings: ZoneSettings
) -> int:
    """Pages where a line of ``same_text`` ((relative top, page) of the URL/e-mail lines with
    the key of ``line``) sits at the height of ``line``."""
    top = _relative_top(line, page)
    return len({p for t, p in same_text if abs(t - top) <= settings.watermark_y_tolerance})


def _cover_pages(lines: Sequence[Line], skip: set[int], settings: ZoneSettings) -> set[int]:
    for i, line in enumerate(lines):
        if i not in skip and is_front_matter_heading(line, settings):
            last_cover_page = min(line.page - 1, settings.max_cover_pages)
            return set(range(1, last_cover_page + 1))
    return set()


def _lists(lines: Sequence[Line], labels: list[Zone | None], settings: ZoneSettings) -> None:
    """Tables of contents and lists of figures: blocks from their heading, across pages while
    the pages are mostly entries."""
    entry_share: dict[int, float] = {}
    by_page: dict[int, list[int]] = defaultdict(list)
    for i, line in enumerate(lines):
        if labels[i] is None:
            by_page[line.page].append(i)
    for page, indices in by_page.items():
        entry_share[page] = sum(is_list_line(lines[i]) for i in indices) / len(indices)

    block: Zone | None = None
    block_page = 0
    for i, line in enumerate(lines):
        if labels[i] is not None:
            continue
        if block is not None and line.page != block_page:
            if entry_share.get(line.page, 0.0) < settings.toc_entry_page_share:
                block = None
            block_page = line.page
        text = _norm(line.text)
        if _is_heading(line, settings) and text in TOC_HEADINGS:
            block, block_page = Zone.TOC, line.page
        elif _is_heading(line, settings) and text.startswith(LIST_OF_FIGURES_HEADINGS):
            block, block_page = Zone.LIST_OF_FIGURES, line.page
        elif block is not None and _ends_block(line, settings):
            block = None
        if block is not None:
            labels[i] = block
        elif has_leaders(line.text) and is_entry(line):
            caption = _CAPTION.match(unicodedata.normalize("NFC", line.text).strip())
            labels[i] = Zone.LIST_OF_FIGURES if caption else Zone.TOC


def _ends_block(line: Line, settings: ZoneSettings) -> bool:
    """A section heading that is not an entry closes a table of contents."""
    return (
        is_front_matter_heading(line, settings)
        or is_references_heading(line, settings)
        or is_appendix_heading(line, settings)
    )


def _regions(
    lines: Sequence[Line], labels: list[Zone | None], page_count: int, settings: ZoneSettings
) -> None:
    """References from the last references heading, appendix from the first appendix heading,
    each up to the other region or to the end."""
    free = [i for i, z in enumerate(labels) if z is None]
    refs = [i for i in free if is_references_heading(lines[i], settings)]
    start_refs = refs[-1] if refs else None
    appendix = [
        i
        for i in free
        if is_appendix_heading(lines[i], settings)
        and (
            (start_refs is not None and i > start_refs)
            or lines[i].page >= settings.appendix_min_page_share * page_count
        )
    ]
    starts: list[tuple[int, Zone]] = []
    if start_refs is not None:
        starts.append((start_refs, Zone.REFERENCES))
    if appendix:
        starts.append((appendix[0], Zone.APPENDIX))
    starts.sort()
    for n, (start, zone) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        for i in range(start, end):
            if labels[i] is None:
                labels[i] = zone


def _code(
    lines: Sequence[Line], labels: list[Zone | None], prose: set[int], settings: ZoneSettings
) -> None:
    for i, line in enumerate(lines):
        if labels[i] is not None or i in prose:
            continue
        chars = sum(len(w.text) for w in line.words)
        mono = sum(len(w.text) for w in line.words if is_monospace(w.font))
        if chars and mono / chars >= settings.code_font_share:
            labels[i] = Zone.CODE


def _is_vietnamese_word(word: str) -> bool:
    """A word with a Vietnamese diacritic or đ (NFD: a combining mark on a Latin letter)."""
    if any(ch in _VIETNAMESE_EXTRA for ch in word):
        return True
    return any(unicodedata.combining(ch) for ch in unicodedata.normalize("NFD", word))


def code_signals(line: Line, left_edge: float, page_width: float, settings: ZoneSettings) -> int:
    """Signals of code by content (rule 5); -1 when too many words are Vietnamese."""
    text = unicodedata.normalize("NFC", line.text).strip()
    words = text.split()
    alpha = [w for w in words if any(ch.isalpha() for ch in w)]
    vietnamese = sum(_is_vietnamese_word(w) for w in alpha)
    if alpha and vietnamese / len(alpha) > settings.code_max_vietnamese_share:
        return -1
    chars = [ch for ch in text if not ch.isspace()]
    symbols = sum(ch in _CODE_SYMBOLS for ch in chars)
    signals = [
        text.endswith(_CODE_ENDINGS),
        bool(chars) and symbols / len(chars) >= settings.code_symbol_density,
        bool(words) and words[0] in CODE_KEYWORDS,
        len(words) > 1 and words[0] in CODE_KEYWORDS and words[1] in CODE_KEYWORDS,
        any(_CODE_IDENTIFIER.search(w.strip(",;:")) for w in words),
        vietnamese == 0,
        line.bbox.x0 - left_edge >= settings.code_indent_share * page_width,
    ]
    return sum(signals)


def _left_edges(lines: Sequence[Line]) -> dict[int, float]:
    """The usual left edge of each page: the most common start of its lines (whole points);
    the document's for a page without lines of three words or more."""
    by_page: defaultdict[int, Counter[int]] = defaultdict(Counter)
    for line in lines:
        if len(line.words) >= 3:
            by_page[line.page][round(line.bbox.x0)] += 1
    overall: Counter[int] = Counter()
    for counts in by_page.values():
        overall.update(counts)
    default = float(overall.most_common(1)[0][0]) if overall else 0.0
    edges = {page: float(counts.most_common(1)[0][0]) for page, counts in by_page.items()}
    return defaultdict(lambda: default, edges)


def _prose(
    lines: Sequence[Line],
    labels: Sequence[Zone | None],
    settings: ZoneSettings,
    quality: QualitySettings,
) -> set[int]:
    """Unlabelled lines of Vietnamese prose: never code (``code_prose_guard``)."""
    if not settings.code_prose_guard:
        return set()
    minimum = settings.code_prose_min_tokens
    return {
        i
        for i, line in enumerate(lines)
        if labels[i] is None and is_vietnamese_prose((w.text for w in line.words), quality, minimum)
    }


def _code_by_content(
    lines: Sequence[Line],
    labels: list[Zone | None],
    pages: dict[int, Page],
    prose: set[int],
    settings: ZoneSettings,
) -> None:
    edges = _left_edges(lines)
    vietnamese: set[int] = set(prose)
    for i, line in enumerate(lines):
        if labels[i] is not None or i in prose:
            continue
        found = code_signals(line, edges[line.page], pages[line.page].width, settings)
        if found < 0:
            vietnamese.add(i)
        elif found >= settings.code_content_min_signals:
            labels[i] = Zone.CODE
    # A line between two code lines (running headers and footers skipped) is code, unless too
    # many of its words are Vietnamese (a heading or a table cell between two listings).
    others = [i for i, z in enumerate(labels) if z is not Zone.HEADER_FOOTER]
    for before, i, after in zip(others, others[1:], others[2:], strict=False):
        if (
            labels[i] is None
            and i not in vietnamese
            and labels[before] is Zone.CODE
            and labels[after] is Zone.CODE
        ):
            labels[i] = Zone.CODE


def _captions(
    lines: Sequence[Line], labels: list[Zone | None], pages: dict[int, Page], settings: ZoneSettings
) -> None:
    full_width = _full_line_width(lines)
    previous: Line | None = None
    for i, line in enumerate(lines):
        if labels[i] is not None:
            previous = None
            continue
        page = pages[line.page]
        centred = _centred(line, page, full_width, settings)
        match = _CAPTION.match(unicodedata.normalize("NFC", line.text).strip())
        follows = (
            previous is not None
            and previous.page == line.page
            and line.bbox.top - previous.bbox.bottom <= previous.bbox.height
        )
        if (match and (match.group("sep") is not None or centred)) or (follows and centred):
            labels[i] = Zone.CAPTION
            previous = line
        else:
            previous = None


# ----------------------------------------------------------------------------- per-page gate

_NOT_JUDGED = frozenset({Zone.CODE, Zone.HEADER_FOOTER})  # code looks like garbage; a running
# header would add accented syllables to every garbage page
_MATCHED = frozenset({None, Zone.BODY, Zone.CAPTION})  # None: body once labelling ends


def _unreadable_pages(
    lines: Sequence[Line],
    labels: list[Zone | None],
    pages: dict[int, Page],
    quality: QualitySettings,
) -> tuple[int, ...]:
    """Last step (PLAN M2 task 12): judge each page on the words of its lines that are not code
    or header/footer; body and caption lines of a page that fails become ``unreadable``.
    Near-empty pages and pages without a body or caption line are not judged."""
    words: dict[int, list[str]] = defaultdict(list)
    matched: dict[int, list[int]] = defaultdict(list)
    for i, line in enumerate(lines):
        if labels[i] not in _NOT_JUDGED:
            words[line.page].extend(w.text for w in line.words)
        if labels[i] in _MATCHED and not pages[line.page].near_empty:
            matched[line.page].append(i)
    failed = tuple(
        page for page in sorted(matched) if not page_readable(TokenCounts.of(words[page]), quality)
    )
    for page in failed:
        for i in matched[page]:
            labels[i] = Zone.UNREADABLE
    return failed


# ----------------------------------------------------------------------------- entry point


def label_zones(
    result: ExtractionResult, settings: ZoneSettings, quality: QualitySettings | None = None
) -> ZoneLabels:
    """Zone of every line of ``result`` (document order), with counts per zone. ``quality``: the
    gate thresholds of the prose guard (default: the defaults of ``QualitySettings``)."""
    lines = result.lines
    pages = {p.number: p for p in result.pages}
    labels: list[Zone | None] = [None] * len(lines)

    for i in _header_footer(lines, pages, settings):
        labels[i] = Zone.HEADER_FOOTER
    header_footer = {i for i, z in enumerate(labels) if z is not None}
    cover = _cover_pages(lines, header_footer, settings)
    for i, line in enumerate(lines):
        if labels[i] is None and line.page in cover:
            labels[i] = Zone.COVER
    _lists(lines, labels, settings)
    _regions(lines, labels, len(result.pages), settings)
    code_rule_disabled = result.code_rule_disabled
    quality = quality or QualitySettings()
    prose = _prose(lines, labels, settings, quality)
    if not code_rule_disabled:
        _code(lines, labels, prose, settings)
    if settings.code_content_rule:
        _code_by_content(lines, labels, pages, prose, settings)
    _captions(lines, labels, pages, settings)
    unreadable = _unreadable_pages(lines, labels, pages, quality) if quality.page_gate else ()

    zones = tuple(z if z is not None else Zone.BODY for z in labels)
    line_counts: Counter[Zone] = Counter(zones)
    word_counts: Counter[Zone] = Counter()
    for zone, line in zip(zones, lines, strict=True):
        word_counts[zone] += len(line.words)
    stats = ZoneStats(
        lines={z: line_counts[z] for z in Zone},
        words={z: word_counts[z] for z in Zone},
        code_rule_disabled=code_rule_disabled,
        content_rule=settings.code_content_rule,
        unreadable_pages=unreadable,
    )
    return ZoneLabels(zones, stats)


def page_ranges(lines: Sequence[Line], zones: Sequence[Zone]) -> dict[Zone, list[tuple[int, int]]]:
    """For each zone, the runs of consecutive pages holding at least one of its lines."""
    pages: dict[Zone, set[int]] = defaultdict(set)
    for line, zone in zip(lines, zones, strict=True):
        pages[zone].add(line.page)
    ranges: dict[Zone, list[tuple[int, int]]] = {}
    for zone in Zone:
        runs: list[tuple[int, int]] = []
        for page in sorted(pages.get(zone, ())):
            if runs and page == runs[-1][1] + 1:
                runs[-1] = (runs[-1][0], page)
            else:
                runs.append((page, page))
        if runs:
            ranges[zone] = runs
    return ranges
