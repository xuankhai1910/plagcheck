"""Frozen dataclasses shared by the engine, and the business exception.

Coordinates are PDF points with the origin at the top-left of the page (pdfplumber ``top`` /
``bottom``, pdftotext ``yMin`` / ``yMax``, PyMuPDF rects all use this convention). Pages are
numbered from 1. Every token keeps the indices of the words it came from, so a match can be
traced back to (page, bbox) for the highlight file (AGENTS.md §2.4).

M2 adds the matching models: Fingerprint, IndexedSentence, IndexedDocument, Match, Passage,
CheckStats.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum

# Rounding noise between extractors: a word may stick out of the page by this much.
BBOX_PAGE_TOLERANCE = 1.0


class ErrorCode(StrEnum):
    """``error_code`` of a failed check or ingest (ARCHITECTURE.md §8)."""

    SCANNED_PDF = "SCANNED_PDF"
    UNREADABLE_TEXT = "UNREADABLE_TEXT"
    ENCRYPTED_PDF = "ENCRYPTED_PDF"
    TOO_LARGE = "TOO_LARGE"
    INTERNAL = "INTERNAL"


class Extractor(StrEnum):
    PDFPLUMBER = "pdfplumber"
    PDFTOTEXT = "pdftotext"


class CodeDetection(StrEnum):
    """How the ``code`` zone was found (reports say which, DECISIONS 2026-12-04).

    ``font``: monospace font names (pdfplumber), and the content rule when it is on.
    ``content``: the content rule only (pdftotext gives no font names). ``off``: neither, code
    lines are ``body``.
    """

    FONT = "font"
    CONTENT = "content"
    OFF = "off"

    @classmethod
    def of(cls, extractor: Extractor, content_rule: bool = True) -> CodeDetection:
        if extractor is not Extractor.PDFTOTEXT:
            return cls.FONT
        return cls.CONTENT if content_rule else cls.OFF


class Branch(StrEnum):
    """Step 5 of the quality gate (ARCHITECTURE.md §5.2)."""

    VIETNAMESE = "vi"
    OTHER = "other"


class Zone(StrEnum):
    """Line labels of the structure analyzer (ARCHITECTURE.md §3.6)."""

    COVER = "cover"
    TOC = "toc"
    LIST_OF_FIGURES = "list_of_figures"
    HEADER_FOOTER = "header_footer"
    CAPTION = "caption"
    BODY = "body"
    REFERENCES = "references"
    APPENDIX = "appendix"
    CODE = "code"
    UNREADABLE = "unreadable"  # body/caption of a page that fails the per-page gate


# ----------------------------------------------------------------------------- layout


@dataclass(frozen=True, slots=True)
class BBox:
    x0: float
    top: float
    x1: float
    bottom: float

    def __post_init__(self) -> None:
        if self.x1 < self.x0 or self.bottom < self.top:
            raise ValueError(f"inverted bbox {self}")

    def within(self, width: float, height: float, tolerance: float = BBOX_PAGE_TOLERANCE) -> bool:
        """True if the box lies on a ``width`` x ``height`` page, up to ``tolerance`` points."""
        return (
            self.x0 >= -tolerance
            and self.top >= -tolerance
            and self.x1 <= width + tolerance
            and self.bottom <= height + tolerance
        )

    def union(self, other: BBox) -> BBox:
        return BBox(
            min(self.x0, other.x0),
            min(self.top, other.top),
            max(self.x1, other.x1),
            max(self.bottom, other.bottom),
        )

    @property
    def height(self) -> float:
        return self.bottom - self.top


@dataclass(frozen=True, slots=True)
class Word:
    """One extracted word. ``font`` and ``size`` are None for pdftotext (no font information)."""

    text: str
    page: int
    bbox: BBox
    font: str | None = None
    size: float | None = None


@dataclass(frozen=True, slots=True)
class Line:
    """Words on one text line, in reading order."""

    words: tuple[Word, ...]

    def __post_init__(self) -> None:
        if not self.words:
            raise ValueError("a line has at least one word")
        if len({w.page for w in self.words}) != 1:
            raise ValueError("a line lies on one page")

    @property
    def page(self) -> int:
        return self.words[0].page

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def bbox(self) -> BBox:
        box = self.words[0].bbox
        for w in self.words[1:]:
            box = box.union(w.bbox)
        return box


@dataclass(frozen=True, slots=True)
class Page:
    """One page. ``image_coverage`` is None when the extractor does not measure it (pdftotext)."""

    number: int
    width: float
    height: float
    lines: tuple[Line, ...]
    chars: int  # non-whitespace characters on the page
    near_empty: bool  # fewer than quality.near_empty_page_chars characters
    image_coverage: float | None = None

    def __post_init__(self) -> None:
        if self.number < 1 or self.width <= 0 or self.height <= 0:
            raise ValueError(f"bad page geometry: {self.number} {self.width}x{self.height}")
        if any(line.page != self.number for line in self.lines):
            raise ValueError("every line of a page carries its page number")

    @property
    def words(self) -> Iterator[Word]:
        for line in self.lines:
            yield from line.words


# ----------------------------------------------------------------------------- quality gate


@dataclass(frozen=True, slots=True)
class TextQuality:
    """Token counts of one extraction and its step-5 outcome (ARCHITECTURE.md §5.2). No text.

    L = ``letter_tokens`` (a letter, no digit); D = L - ``ascii_other``.
    """

    extractor: Extractor
    letter_tokens: int
    valid: int
    ascii_other: int
    glued: int
    accented: int  # valid syllables with a non-ASCII letter
    function_words: int  # English function words
    low_valid_pages: int  # text pages whose valid / D is below the threshold (stats only)
    branch: Branch
    failure: str | None  # None: passes step 5
    # INVALID tokens and ASCII non-syllables of <= 2 letters ("c", "n", "ng"): pieces of split
    # syllables or missing glyphs (findings/split-syllables.md). Warning only, never a failure.
    invalid_syllables: int = 0

    @property
    def passed(self) -> bool:
        return self.failure is None

    @property
    def denominator(self) -> int:
        return self.letter_tokens - self.ascii_other

    def _over_letters(self, count: int) -> float | None:
        return count / self.letter_tokens if self.letter_tokens else None

    @property
    def raw_valid(self) -> float | None:
        return self._over_letters(self.valid)

    @property
    def glued_share(self) -> float | None:
        return self._over_letters(self.glued)

    @property
    def denominator_share(self) -> float | None:
        return self._over_letters(self.denominator)

    @property
    def accented_share(self) -> float | None:
        return self._over_letters(self.accented)

    @property
    def function_word_share(self) -> float | None:
        return self._over_letters(self.function_words)

    @property
    def valid_share(self) -> float | None:
        return self.valid / self.denominator if self.denominator else None

    @property
    def invalid_syllable_share(self) -> float | None:
        return self._over_letters(self.invalid_syllables)

    def ratios(self) -> dict[str, float | None]:
        """Every ratio of ARCHITECTURE.md §5.2, for stats and logs."""
        return {
            "raw_valid": self.raw_valid,
            "glued": self.glued_share,
            "denominator": self.denominator_share,
            "accented": self.accented_share,
            "valid": self.valid_share,
            "function_words": self.function_word_share,
            "invalid_syllables": self.invalid_syllable_share,
        }


@dataclass(frozen=True, slots=True)
class QualityReport:
    """What the gate measured, kept with the result and with a rejection (stats, error_detail).

    ``kept`` is the extraction the verdict is about; ``other`` the one not kept, when pdftotext
    ran. Both are None when the gate stopped before step 5.
    """

    pages: int
    pages_without_text: int  # near-empty pages (pdfplumber)
    scan_like_pages: int
    kept: TextQuality | None = None
    other: TextQuality | None = None
    warnings: tuple[str, ...] = ()  # e.g. "high_invalid_syllables": the text passed, but look

    @property
    def extractor(self) -> Extractor | None:
        return self.kept.extractor if self.kept else None


class PlagcheckError(Exception):
    """Business error with an ``error_code`` of the API contract and a machine-readable reason."""

    def __init__(
        self, error_code: ErrorCode, reason: str, report: QualityReport | None = None
    ) -> None:
        super().__init__(f"{error_code.value}: {reason}")
        self.error_code = error_code
        self.reason = reason
        self.report = report


# ----------------------------------------------------------------------------- results


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    """Pages of the extraction kept by the quality gate, with what the gate measured.

    ``words`` and ``lines`` are the document-wide reading order; ``Token.words`` index ``words``.
    """

    pages: tuple[Page, ...]
    report: QualityReport
    extractor: Extractor
    words: tuple[Word, ...] = field(init=False, repr=False)
    lines: tuple[Line, ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        lines = tuple(line for page in self.pages for line in page.lines)
        object.__setattr__(self, "lines", lines)
        object.__setattr__(self, "words", tuple(w for line in lines for w in line.words))

    @property
    def pages_without_text(self) -> int:
        return self.report.pages_without_text

    @property
    def code_rule_disabled(self) -> bool:
        """pdftotext gives no font names, so the monospace (font) rule of the code zone is off;
        the content rule still runs when enabled."""
        return self.extractor is Extractor.PDFTOTEXT


@dataclass(frozen=True, slots=True)
class Token:
    """A normalized syllable (or ``<num>``) and the indices of the words it came from.

    A word broken by a line-end hyphen gives one token with two source words (two bboxes).
    """

    text: str
    words: tuple[int, ...]

    def __post_init__(self) -> None:
        if not self.text or not self.words:
            raise ValueError("a token has text and at least one source word")


# Words of every document token, by token position (``IndexedSentence.positions``).
TokenWords = tuple[tuple[Word, ...], ...]


@dataclass(frozen=True, slots=True)
class Sentence:
    """Consecutive tokens of one zone; ``start`` is the index of the first token in the document."""

    start: int
    tokens: tuple[Token, ...]
    zone: Zone

    def __post_init__(self) -> None:
        if not self.tokens:
            raise ValueError("a sentence has at least one token")


# ----------------------------------------------------------------------------- matching (M2)


@dataclass(frozen=True, slots=True)
class Fingerprint:
    """A winnowed shingle hash and the document token index where its shingle starts."""

    hash: int  # unsigned 64-bit xxh64
    pos: int


class Boilerplate(StrEnum):
    """Boilerplate kinds of a sentence (M2 task 13): a match on one is listed, not counted,
    when its switch is on (``Settings.boilerplate``)."""

    TOC = "toc"  # table-of-contents line that reached the matched zone (dot leaders)
    HEADING = "heading"  # short numbered / chapter / all-capitals title
    USE_CASE = "use_case"  # step or field of a use-case specification
    THANKS = "thanks"  # acknowledgement or declaration


@dataclass(frozen=True, slots=True)
class IndexedSentence:
    """A sentence ready for matching. ``text`` is the original words, for display only: it never
    goes to logs (AGENTS.md §6)."""

    positions: tuple[int, ...]  # document token index of every token
    tokens: tuple[str, ...]
    page: int  # page of the first token
    zone: Zone
    sent_hash: int  # xxh64 of the normalized tokens joined by spaces
    text: str
    boilerplate: frozenset[Boilerplate] = frozenset()  # tags, set when the sentence is indexed

    def __post_init__(self) -> None:
        if not self.tokens or len(self.tokens) != len(self.positions):
            raise ValueError("a sentence has tokens, one position each")


@dataclass(frozen=True, slots=True)
class DocumentStats:
    """Counts only. ``tokens_by_zone`` counts tokens of every zone (excluded words in reports)."""

    pages: int
    pages_without_text: int
    extractor: Extractor
    code_detection: CodeDetection
    tokens: int
    tokens_by_zone: dict[Zone, int]
    pages_unreadable: int = 0  # pages that failed the per-page gate (zone unreadable)


@dataclass(frozen=True, slots=True)
class IndexedDocument:
    """What matching needs of one document: the matched sentences (``body``, and ``caption``
    when enabled) in reading order, their fingerprints and counts.

    The same structure serves corpus documents and the document being checked; only corpus
    documents are ever put in a retriever (ARCHITECTURE.md §1).
    """

    doc_id: str
    sentences: tuple[IndexedSentence, ...]
    fingerprints: tuple[Fingerprint, ...]
    stats: DocumentStats
    sentence_at: dict[int, int] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        at = {pos: i for i, s in enumerate(self.sentences) for pos in s.positions}
        object.__setattr__(self, "sentence_at", at)
        if any(fp.pos not in at for fp in self.fingerprints):
            raise ValueError("every fingerprint starts on a token of a matched sentence")


class MatchLabel(StrEnum):
    VERBATIM = "verbatim"  # sim >= align.sim_verbatim
    NEAR_VERBATIM = "near_verbatim"  # sim >= align.sim_near_verbatim


@dataclass(frozen=True, slots=True)
class Match:
    """A check sentence and its best sentence in one corpus document.

    Sentences are indices into ``IndexedDocument.sentences``; ``matched`` are the offsets of the
    check sentence's tokens inside the LCS (the words to highlight). ``source_span``: the
    ``[start, end)`` token span of the source sentence that was scored (a window when the source
    sentence is much longer); None means the whole sentence. Source words are highlighted only
    inside it.
    """

    check_sentence: int
    source_id: str
    source_sentence: int
    sim: float
    label: MatchLabel
    matched: tuple[int, ...]
    source_span: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class Passage:
    """Consecutive matches with one source document (ARCHITECTURE.md §4.3)."""

    source_id: str
    matches: tuple[Match, ...]

    def __post_init__(self) -> None:
        if not self.matches or any(m.source_id != self.source_id for m in self.matches):
            raise ValueError("a passage has matches of its own source only")


class Level(StrEnum):
    """Alert level on ``word_coverage`` (ARCHITECTURE.md §4.5)."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass(frozen=True, slots=True)
class SourceShare:
    """Words of the check document attributed to one source (each word to one source only)."""

    source_id: str
    words: int
    coverage: float
    sentences: int
    passages: int


@dataclass(frozen=True, slots=True)
class CheckStats:
    """Scores of one check. Counts only, never text (AGENTS.md §6).

    ``excluded`` counts tokens left out of the score: every zone that is not matched (by zone
    name), ``short_sentences``, ``common_sentences`` and ``boilerplate_sentences`` (check
    sentences whose every match is boilerplate; they stay in the denominators, like common
    sentences). ``excluded_ratio``: the tokens of each zone that is not matched over every token
    of the document; ``high_exclusion`` when their sum is above ``scoring.high_exclusion_above``
    (a report must say most of the text was not compared).
    """

    eligible_sentences: int
    eligible_words: int
    matched_sentences: int
    matched_words: int
    verbatim_words: int
    near_verbatim_words: int
    word_coverage: float
    sentence_ratio: float
    level: Level
    sources: tuple[SourceShare, ...]
    common_sentences: tuple[int, ...]
    excluded: dict[str, int]
    excluded_ratio: dict[str, float]
    high_exclusion: bool
    # (check sentence, source id) of matches not counted as boilerplate (Settings.boilerplate)
    boilerplate_matches: tuple[tuple[int, str], ...] = ()


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One check. ``document`` is the checked document, never part of the corpus; ``matches``
    include those on common sentences (listed, not counted)."""

    document: IndexedDocument
    stats: CheckStats
    matches: tuple[Match, ...]
    passages: tuple[Passage, ...]
    corpus_size: int
    candidates: int
    seconds: dict[str, float]
