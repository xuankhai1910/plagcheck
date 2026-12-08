"""Text quality: Vietnamese syllable classifier and the quality gates (ARCHITECTURE.md §5.2).

The syllable check is deliberately lenient (DECISIONS.md, CHỐT): onset + rhyme against the
orthography, at most one tone mark, no k/gh/ngh spelling rules. English words that spell a
Vietnamese syllable ("the", "do") count as valid; that is fine for a text-quality ratio.

``extract_checked`` runs the five steps of §5.2 on a PDF. The token-level pieces (``TokenCounts``,
``judge``, ``needs_fallback``, ``choose_extraction``, ``scan_verdict``) are public so the
extraction spike measures real samples with the same code.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

import structlog

from plagcheck.config import ExtractionSettings, QualitySettings, Settings
from plagcheck.engine.extract import plumber, poppler
from plagcheck.engine.models import (
    Branch,
    CodeDetection,
    ErrorCode,
    ExtractionResult,
    Extractor,
    Line,
    Page,
    PlagcheckError,
    QualityReport,
    TextQuality,
    Word,
)

log = structlog.get_logger(__name__)

TONE_MARKS = frozenset("̣̀́̃̉")  # huyền sắc ngã hỏi nặng (combining)

_ONSETS = "b c ch d đ g gh gi h k kh l m n ng ngh nh p ph qu r s t th tr v x"
ONSETS = tuple(sorted(_ONSETS.split(), key=len, reverse=True))  # longest match first

_RHYMES = """
a ac ach ai am an ang anh ao ap at au ay
ăc ăm ăn ăng ăp ăt
âc âm ân âng âp ât âu ây
e ec em en eng eo ep et
ê êch êm ên ênh êp êt êu
i ia ich im in inh ip it iu iêc iêm iên iêng iêp iêt iêu
o oa oac oach oai oam oan oang oanh oao oap oat oay oc oe oen oeo oet oi om on ong ooc oong op
ot oăc oăm oăn oăng oăt
ô ôc ôi ôm ôn ông ôp ôt
ơ ơi ơm ơn ơp ơt
u ua uân uâng uât uây uc uê uêch uênh ui um un ung uơ up ut uy uya uych uyên uyêt uynh uyt uyu
uôc uôi uôm uôn uông uôt
ư ưa ưc ưi ưm ưn ưng ưt ưu ươc ươi ươm ươn ương ươp ươt ươu
y yêm yên yêng yêt yêu
"""
RHYMES = frozenset(_RHYMES.split())

# English function words for step 5, branch "other". Fixed list (the one measured in the spike):
# English prose has many of them, broken-font ASCII garbage almost none (findings 9.5, 9.8).
_ENGLISH_FUNCTION_WORDS_TEXT = """
the of and to a in is it that for on with as are was be by this an at from or not have has
which can we you they their its these will but all if more also used use when there been
other one each such than into
"""
ENGLISH_FUNCTION_WORDS = frozenset(_ENGLISH_FUNCTION_WORDS_TEXT.split())

_EDGE_PUNCT = re.compile(r"^[^\w]+|[^\w]+$")
_INNER_PUNCT = re.compile(r"[-/]")
_HAS_DIGIT = re.compile(r"\d")
MAX_SYLLABLE_LEN = 7  # "nghiêng" is the longest Vietnamese syllable
SHORT_FRAGMENT_LEN = 2  # ASCII non-syllables this short count as invalid syllables ("c", "ng")


class TokenKind(StrEnum):
    VALID = "valid"  # a Vietnamese syllable
    ASCII_OTHER = "ascii_other"  # plain ASCII letters, not a syllable: English, code identifiers
    GLUED = "glued"  # not a syllable, but splits into >= 2 syllables and has Vietnamese letters
    INVALID = "invalid"  # anything else with letters: legacy-font garbage, broken extraction
    SKIP = "skip"  # no letters, or contains digits: not counted in ratios


def strip_tone(syllable: str) -> tuple[str, str]:
    """Split off tone marks, keep vowel-quality marks (ă â ê ô ơ ư): (base NFC, tone marks)."""
    decomposed = unicodedata.normalize("NFD", syllable)
    base = "".join(ch for ch in decomposed if ch not in TONE_MARKS)
    tones = "".join(ch for ch in decomposed if ch in TONE_MARKS)
    return unicodedata.normalize("NFC", base), tones


@lru_cache(maxsize=65536)
def is_syllable(token: str) -> bool:
    """True if ``token`` (any case, NFC or NFD) is an orthographically valid Vietnamese syllable."""
    base, tones = strip_tone(token.lower())
    if len(tones) > 1 or not base or len(base) > MAX_SYLLABLE_LEN:
        return False
    if base in RHYMES:
        return True
    return any(base.startswith(o) and base[len(o) :] in RHYMES for o in ONSETS)


def split_glued(token: str) -> list[str] | None:
    """Split ``token`` into >= 2 syllables (fewest pieces), or None if impossible."""
    word = unicodedata.normalize("NFC", token.lower())
    n = len(word)
    best: list[list[str] | None] = [None] * (n + 1)
    best[0] = []
    for end in range(1, n + 1):
        for start in range(max(0, end - MAX_SYLLABLE_LEN), end):
            prefix = best[start]
            if prefix is not None and is_syllable(word[start:end]):
                candidate = [*prefix, word[start:end]]
                current = best[end]
                if current is None or len(candidate) < len(current):
                    best[end] = candidate
    pieces = best[n]
    return pieces if pieces is not None and len(pieces) >= 2 else None


# Look-alike characters that legacy-font (VNI/TCVN) conversions put in place of Vietnamese
# letters. One table for the gate and for normalize.py, so that both read the same text
# (DECISIONS 2026-12-04). Only add entries the project owner approved.
LEGACY_CHARS: dict[str, str] = {
    "ƣ": "ư",  # LATIN SMALL LETTER OI -> u with horn
    "Ƣ": "Ư",  # LATIN CAPITAL LETTER OI -> U with horn
    "Ð": "Đ",  # LATIN CAPITAL LETTER ETH -> D with stroke
    "ð": "đ",  # LATIN SMALL LETTER ETH -> d with stroke
}
_LEGACY_TABLE = str.maketrans(LEGACY_CHARS)


def fix_legacy_chars(text: str) -> str:
    """``text`` with legacy look-alike characters replaced, then NFC (a replaced letter may
    carry a combining tone mark)."""
    return unicodedata.normalize("NFC", text.translate(_LEGACY_TABLE))


def clean(token: str) -> str:
    """NFC with legacy look-alikes replaced, without punctuation at either end."""
    return _EDGE_PUNCT.sub("", fix_legacy_chars(token))


@lru_cache(maxsize=65536)
def classify(token: str) -> TokenKind:
    word = clean(token)
    if not word or _HAS_DIGIT.search(word) or not any(ch.isalpha() for ch in word):
        return TokenKind.SKIP
    if all(is_syllable(part) for part in _INNER_PUNCT.split(word) if part):  # "và/hoặc"
        return TokenKind.VALID
    if word.isascii():
        return TokenKind.ASCII_OTHER
    if word.isalpha() and split_glued(word) is not None:
        return TokenKind.GLUED
    return TokenKind.INVALID


def is_function_word(token: str) -> bool:
    """An English function word (``The``, ``of,``), after stripping edge punctuation."""
    return clean(token).lower() in ENGLISH_FUNCTION_WORDS


def is_accented_syllable(token: str) -> bool:
    """A valid syllable with a non-ASCII letter (tone mark, â ă ê ô ơ ư, đ)."""
    return classify(token) is TokenKind.VALID and not clean(token).isascii()


# ----------------------------------------------------------------------------- split syllables


def split_pairs(words: Sequence[str]) -> int:
    """Neighbouring words that spell one syllable together ("c ần", "hi ển"), whatever the gap:
    the text-only signature of a split syllable (rare in clean text: "và C")."""
    n = 0
    for a, b in pairwise(words):
        if a[-1:].isalpha() and b[:1].isalpha():
            left, right = clean(a), clean(b)
            n += left.isalpha() and right.isalpha() and is_syllable(left + right)
    return n


def _size(word: Word) -> float:
    return word.size if word.size else word.bbox.height


def joinable(a: Word, b: Word, settings: ExtractionSettings) -> bool:
    """True if ``a`` and its right neighbour ``b`` on one line are pieces of one syllable split by
    the extractor ("c" + "ần", "hi" + "ển"): no punctuation at the junction, both pieces letters
    only, together one valid syllable, a gap close to zero and the same font size."""
    if not (a.text and b.text and a.text[-1].isalpha() and b.text[0].isalpha()):
        return False
    left, right = clean(a.text), clean(b.text)
    if not (left.isalpha() and right.isalpha()) or not is_syllable(left + right):
        return False
    small, large = sorted((_size(a), _size(b)))
    if large <= 0 or small / large < settings.split_join_min_size_ratio:
        return False
    gap = (b.bbox.x0 - a.bbox.x1) / large
    return settings.split_join_min_gap <= gap <= settings.split_join_max_gap


def join_split_syllables(
    pages: Sequence[Page], settings: ExtractionSettings
) -> tuple[tuple[Page, ...], int]:
    """``pages`` with the pieces of split syllables joined into one word (union bbox, text of
    the pieces, font of the first) and the number of joins. Left to right, so a joined word can
    take the next piece too. A word that is not joined is kept as is."""
    if not settings.split_join:
        return tuple(pages), 0
    out: list[Page] = []
    joins = 0
    for page in pages:
        lines: list[Line] = []
        for line in page.lines:
            words: list[Word] = [line.words[0]]
            for word in line.words[1:]:
                last = words[-1]
                if joinable(last, word, settings):
                    words[-1] = replace(
                        last, text=last.text + word.text, bbox=last.bbox.union(word.bbox)
                    )
                    joins += 1
                else:
                    words.append(word)
            lines.append(line if len(words) == len(line.words) else Line(tuple(words)))
        out.append(replace(page, lines=tuple(lines)))
    return tuple(out), joins


# ----------------------------------------------------------------------------- step 5: readability


@dataclass(frozen=True, slots=True)
class TokenCounts:
    """Counts behind the ratios of ARCHITECTURE.md §5.2 (L, valid, ASCII non-syllables...)."""

    letter_tokens: int = 0  # L: a letter and no digit
    valid: int = 0
    ascii_other: int = 0
    glued: int = 0
    accented: int = 0  # valid syllables with a non-ASCII letter
    function_words: int = 0  # English function words, garbage tokens included in L
    invalid_syllables: int = 0  # INVALID + ASCII non-syllables of <= 2 letters (TextQuality)

    @classmethod
    def of(cls, tokens: Iterable[str]) -> TokenCounts:
        kinds: Counter[TokenKind] = Counter()
        accented = function_words = invalid = 0
        for token in tokens:
            kind = classify(token)
            kinds[kind] += 1
            if kind is TokenKind.SKIP:
                continue
            if kind is TokenKind.INVALID or (
                kind is TokenKind.ASCII_OTHER and len(clean(token)) <= SHORT_FRAGMENT_LEN
            ):
                invalid += 1
            if kind is TokenKind.VALID and not clean(token).isascii():
                accented += 1
            if is_function_word(token):
                function_words += 1
        return cls(
            letter_tokens=kinds.total() - kinds[TokenKind.SKIP],
            valid=kinds[TokenKind.VALID],
            ascii_other=kinds[TokenKind.ASCII_OTHER],
            glued=kinds[TokenKind.GLUED],
            accented=accented,
            function_words=function_words,
            invalid_syllables=invalid,
        )

    def __add__(self, other: TokenCounts) -> TokenCounts:
        return TokenCounts(
            self.letter_tokens + other.letter_tokens,
            self.valid + other.valid,
            self.ascii_other + other.ascii_other,
            self.glued + other.glued,
            self.accented + other.accented,
            self.function_words + other.function_words,
            self.invalid_syllables + other.invalid_syllables,
        )

    @property
    def denominator(self) -> int:
        """D = L - ASCII tokens that are not syllables."""
        return self.letter_tokens - self.ascii_other


def judge(
    counts: TokenCounts, extractor: Extractor, quality: QualitySettings, low_valid_pages: int = 0
) -> TextQuality:
    """Step 5 (Q1, P1) on one extraction: branch ``vi`` when accented syllables and D are a large
    enough share of L, judged by valid / D and the glued share; otherwise the branch ``other``,
    judged by English function words over every letter token."""
    letters = counts.letter_tokens

    def share(n: int) -> float:
        return n / letters if letters else 0.0

    vietnamese = (
        share(counts.accented) >= quality.min_accented_syllable_ratio
        and share(counts.denominator) >= quality.min_syllable_denominator_ratio
    )
    failure: str | None = None
    if vietnamese:
        d = counts.denominator  # > 0 unless both branch thresholds are configured to 0
        if (counts.valid / d if d else 0.0) < quality.min_valid_syllable_ratio:
            failure = "low_syllable_ratio"
        elif share(counts.glued) > quality.max_glued_token_ratio:
            failure = "glued_tokens"
    elif share(counts.function_words) < quality.min_function_word_ratio:
        failure = "not_vietnamese_or_english"
    return TextQuality(
        extractor=extractor,
        letter_tokens=letters,
        valid=counts.valid,
        ascii_other=counts.ascii_other,
        glued=counts.glued,
        accented=counts.accented,
        function_words=counts.function_words,
        low_valid_pages=low_valid_pages,
        branch=Branch.VIETNAMESE if vietnamese else Branch.OTHER,
        failure=failure,
        invalid_syllables=counts.invalid_syllables,
    )


def page_readable(counts: TokenCounts, quality: QualitySettings) -> bool:
    """Per-page gate (PLAN M2 task 12, TẠM): a page is readable when one signal that broken-font
    ASCII garbage cannot reach is high enough: accented syllables (garbage <= 0.4%), English
    function words (garbage <= 0.4%) or raw valid / L (letter garbage <= ~34%, unaccented
    Vietnamese 67-91%). A page with fewer than ``page_min_letters`` letter tokens is readable.
    Not step 5 per page: valid / D and the glued share fail readable pages (findings)."""
    letters = counts.letter_tokens
    if letters < quality.page_min_letters:
        return True
    return (
        counts.accented / letters >= quality.min_accented_syllable_ratio
        or counts.function_words / letters >= quality.min_function_word_ratio
        or counts.valid / letters >= quality.page_min_raw_valid_ratio
    )


def is_vietnamese_prose(tokens: Iterable[str], quality: QualitySettings, min_tokens: int) -> bool:
    """At least ``min_tokens`` letter tokens that step 5 would pass on the Vietnamese branch,
    with the gate's own thresholds: a line of Vietnamese prose (DECISIONS 2026-12-07)."""
    counts = TokenCounts.of(tokens)
    if counts.letter_tokens < min_tokens:
        return False
    verdict = judge(counts, Extractor.PDFPLUMBER, quality)  # the extractor is only recorded
    return verdict.branch is Branch.VIETNAMESE and verdict.failure is None


def measure(pages: Sequence[Page], extractor: Extractor, quality: QualitySettings) -> TextQuality:
    """Step 5 on the words of ``pages``, with the number of text pages whose valid / D is below
    the threshold (stats only: it does not change the verdict)."""
    total = TokenCounts()
    low_valid_pages = 0
    for page in pages:
        counts = TokenCounts.of(w.text for w in page.words)
        total += counts
        d = counts.denominator
        if not page.near_empty and d > 0 and counts.valid / d < quality.min_valid_syllable_ratio:
            low_valid_pages += 1
    return judge(total, extractor, quality, low_valid_pages)


# ----------------------------------------------------------------------------- steps 2 and 4


def needs_fallback(first: TextQuality, quality: QualitySettings) -> bool:
    """Step 4: re-extract with pdftotext when the raw ratio is low or words are glued."""
    return (first.raw_valid or 0.0) < quality.min_valid_syllable_ratio or (
        first.glued_share or 0.0
    ) > quality.max_glued_token_ratio


def choose_extraction(
    first: TextQuality, second: TextQuality | None, quality: QualitySettings
) -> tuple[TextQuality, TextQuality | None]:
    """Step 4 (Q6): (kept, other). Keep the only extraction that passes step 5; if both or
    neither pass, keep pdftotext (``second``) only when its raw ratio is higher by at least
    ``extractor_switch_min_gain``, else pdfplumber (it has font names for the code zone)."""
    if second is None:
        return first, None
    if first.passed != second.passed:
        return (first, second) if first.passed else (second, first)
    gain = (second.raw_valid or 0.0) - (first.raw_valid or 0.0)
    if gain >= quality.extractor_switch_min_gain:
        return second, first
    return first, second


def scan_like(page: Page, quality: QualitySettings) -> bool:
    """A near-empty page mostly covered by images (pdfplumber measures the coverage)."""
    return page.near_empty and (page.image_coverage or 0.0) >= quality.scan_like_image_coverage


def scan_verdict(
    pages: int, near_empty: int, scan_like_pages: int, quality: QualitySettings
) -> str | None:
    """Step 2: the SCANNED_PDF reason (``image_pages`` / ``no_text_layer``), or None."""
    if not pages:
        return "no_text_layer"
    if scan_like_pages / pages > quality.scanned_page_ratio:
        return "image_pages"
    if near_empty / pages > quality.no_text_page_ratio:
        return "no_text_layer"
    return None


def quality_warnings(kept: TextQuality, quality: QualitySettings) -> tuple[str, ...]:
    """Warnings on a text that passed step 5 (they never reject it): ``high_invalid_syllables``
    when the Vietnamese branch has more invalid syllables than ``warn_invalid_syllable_ratio``."""
    share = kept.invalid_syllable_share
    vietnamese = kept.branch is Branch.VIETNAMESE
    if vietnamese and share is not None and share > quality.warn_invalid_syllable_ratio:
        return ("high_invalid_syllables",)
    return ()


# ----------------------------------------------------------------------------- the gate


def _log_report(
    report: QualityReport,
    error_code: ErrorCode | None,
    reason: str | None,
    content_rule: bool = True,
) -> None:
    """Counts and ratios only: never text of the document (AGENTS.md §6)."""
    fields: dict[str, object] = {
        "pages": report.pages,
        "pages_without_text": report.pages_without_text,
        "scan_like_pages": report.scan_like_pages,
        "error_code": error_code.value if error_code else None,
        "reason": reason,
    }
    for name, quality in (("kept", report.kept), ("other", report.other)):
        if quality is None:
            continue
        fields[f"{name}_extractor"] = quality.extractor.value
        fields[f"{name}_branch"] = quality.branch.value
        fields[f"{name}_failure"] = quality.failure
        fields[f"{name}_low_valid_pages"] = quality.low_valid_pages
        for ratio, value in quality.ratios().items():
            fields[f"{name}_{ratio}"] = None if value is None else round(value, 4)
    if report.kept is not None:
        fields["code_detection"] = CodeDetection.of(report.kept.extractor, content_rule).value
    log.info("quality_gate", **fields)


def extract_checked(pdf: Path, settings: Settings, password: str | None = None) -> ExtractionResult:
    """Extract ``pdf`` through the quality gate of ARCHITECTURE.md §5.2.

    Raises PlagcheckError: TOO_LARGE, ENCRYPTED_PDF, INTERNAL (step 1, from the extractors),
    SCANNED_PDF (step 2) or UNREADABLE_TEXT (step 5); the last two carry the QualityReport.
    """
    quality = settings.quality
    pages, joins = join_split_syllables(
        plumber.extract(pdf, settings, password), settings.extraction
    )
    report = QualityReport(
        pages=len(pages),
        pages_without_text=sum(p.near_empty for p in pages),
        scan_like_pages=sum(scan_like(p, quality) for p in pages),
    )
    reason = scan_verdict(report.pages, report.pages_without_text, report.scan_like_pages, quality)
    if reason is not None:
        _log_report(report, ErrorCode.SCANNED_PDF, reason)
        raise PlagcheckError(ErrorCode.SCANNED_PDF, reason, report)

    first = measure(pages, Extractor.PDFPLUMBER, quality)
    fallback: tuple[Page, ...] | None = None
    second: TextQuality | None = None
    if needs_fallback(first, quality):
        fallback = poppler.extract(pdf, settings, password)
        if fallback is not None:
            second = measure(fallback, Extractor.PDFTOTEXT, quality)
    kept, other = choose_extraction(first, second, quality)
    report = replace(report, kept=kept, other=other)
    if kept.failure is not None:
        _log_report(report, ErrorCode.UNREADABLE_TEXT, kept.failure)
        raise PlagcheckError(ErrorCode.UNREADABLE_TEXT, kept.failure, report)
    report = replace(report, warnings=quality_warnings(kept, quality))
    _log_report(report, None, None, settings.zones.code_content_rule)
    for warning in report.warnings:
        log.warning(
            "quality_warning", warning=warning, invalid_syllables=kept.invalid_syllable_share
        )
    if joins:
        log.info("split_syllables_joined", joins=joins)  # a count, never the words
    if kept.extractor is Extractor.PDFTOTEXT:
        assert fallback is not None  # measured only when pdftotext returned pages
        pages = fallback
    return ExtractionResult(pages, report, kept.extractor)
