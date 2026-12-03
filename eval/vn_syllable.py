"""Vietnamese syllable validity and token classification for the extraction spike.

Prototype for ``engine/extract/quality.py`` (M1 moves it there). Deliberately lenient: it checks
onset + rhyme against the orthography, ignores spelling rules such as k/gh/ngh before front
vowels, and accepts at most one tone mark. English words that happen to spell a Vietnamese
syllable ("the", "do") count as valid; that is acceptable for a text-quality ratio.
"""

from __future__ import annotations

import re
import unicodedata
from enum import StrEnum
from functools import lru_cache

TONE_MARKS = frozenset("\u0300\u0301\u0303\u0309\u0323")  # huyền sắc ngã hỏi nặng (combining)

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

# English function words for the readability gate (ARCHITECTURE 5.2, "other" branch). Fixed list:
# common English text has many of them, broken-font ASCII garbage almost none (findings 9.5).
_ENGLISH_FUNCTION_WORDS_TEXT = """
the of and to a in is it that for on with as are was be by this an at from or not have has
which can we you they their its these will but all if more also used use when there been
other one each such than into
"""
ENGLISH_FUNCTION_WORDS = frozenset(_ENGLISH_FUNCTION_WORDS_TEXT.split())

_EDGE_PUNCT = re.compile(r"^[^\w]+|[^\w]+$")
_INNER_PUNCT = re.compile(r"[-/]")
_HAS_DIGIT = re.compile(r"\d")
_MAX_SYLLABLE_LEN = 7  # "nghiêng" is the longest Vietnamese syllable
_ASCII_VOWELS = frozenset("aeiouyAEIOUY")


class TokenKind(StrEnum):
    VALID = "valid"  # a Vietnamese syllable
    ASCII_OTHER = "ascii_other"  # plain ASCII letters, not a syllable: English, code identifiers
    GLUED = "glued"  # not a syllable, but splits into >= 2 syllables and has Vietnamese letters
    INVALID = "invalid"  # anything else with letters: legacy-font garbage, broken extraction
    SKIP = "skip"  # no letters, or contains digits: not counted in ratios


def _strip_tone(syllable: str) -> tuple[str, int]:
    """Remove tone marks, keep vowel-quality marks (ă â ê ô ơ ư); return (base, tone count)."""
    decomposed = unicodedata.normalize("NFD", syllable)
    base = "".join(ch for ch in decomposed if ch not in TONE_MARKS)
    tones = len(decomposed) - len(base)
    return unicodedata.normalize("NFC", base), tones


@lru_cache(maxsize=65536)
def is_syllable(token: str) -> bool:
    """True if ``token`` (any case, NFC or NFD) is an orthographically valid Vietnamese syllable."""
    base, tones = _strip_tone(token.lower())
    if tones > 1 or not base or len(base) > _MAX_SYLLABLE_LEN:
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
        for start in range(max(0, end - _MAX_SYLLABLE_LEN), end):
            prefix = best[start]
            if prefix is not None and is_syllable(word[start:end]):
                candidate = [*prefix, word[start:end]]
                current = best[end]
                if current is None or len(candidate) < len(current):
                    best[end] = candidate
    pieces = best[n]
    return pieces if pieces is not None and len(pieces) >= 2 else None


def clean(token: str) -> str:
    return _EDGE_PUNCT.sub("", unicodedata.normalize("NFC", token))


def is_function_word(token: str) -> bool:
    """An English function word (``The``, ``of,``), after stripping edge punctuation."""
    return clean(token).lower() in ENGLISH_FUNCTION_WORDS


def is_accented_syllable(token: str) -> bool:
    """A valid syllable with a non-ASCII letter (tone mark, â ă ê ô ơ ư, đ)."""
    return classify(token) is TokenKind.VALID and not clean(token).isascii()


def is_ascii_wordlike(token: str, max_len: int) -> bool:
    """Retired rule 5.2(a), kept to describe samples: ASCII letters only, a vowel, short."""
    word = clean(token)
    return (
        word.isascii()
        and word.isalpha()
        and len(word) <= max_len
        and any(ch in _ASCII_VOWELS for ch in word)
    )


_INNER_WORD_PUNCT = frozenset(".-_/:'")


def ascii_nonword_kind(token: str, max_len: int) -> str:
    """Why an ASCII token is not word-like: no_vowel, too_long, inner_punct or symbol."""
    word = clean(token)
    if word.isalpha():
        return "too_long" if len(word) > max_len else "no_vowel"
    if all(ch.isalpha() or ch in _INNER_WORD_PUNCT for ch in word):
        return "inner_punct"  # ASP.NET, e-commerce, user_id, client/server
    return "symbol"  # brackets, operators, quotes: code or garbage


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
