"""Word -> token normalization, keeping the token -> source word map (ARCHITECTURE.md §3.7).

Per word: NFC; ``(cid:N)`` glyph placeholders and private-use characters removed (counted);
invisible format characters (zero-width space, BOM, soft hyphen inside a word) removed;
ligatures U+FB00-FB06 expanded (pdftotext keeps them, pdfplumber expands them); punctuation
stripped at both ends; numbers -> ``<num>``; lowercase; one tone-mark placement for every
syllable (old style: ``hoà`` -> ``hòa``, ``thuỷ`` -> ``thủy``, ``khoẻ`` -> ``khỏe``); legacy-font
look-alikes replaced (``ƣ`` U+01A3 -> ``ư``), with the same table as the quality gate.

A word broken across two lines by a hyphen (``rela-`` / ``tional``) becomes one token with two
source words, so the highlight covers both pieces. Two Vietnamese syllables (``kinh-`` / ``tế``)
are not joined: Vietnamese is not hyphenated inside a syllable, so the hyphen is part of the
text. Tokens are syllables: no word segmentation.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from plagcheck.engine.extract.quality import (
    ONSETS,
    RHYMES,
    fix_legacy_chars,
    is_syllable,
    strip_tone,
)
from plagcheck.engine.models import Line, Token, Zone

NUM_TOKEN = "<num>"

_CID = re.compile(r"\(cid:\d+\)")
_EDGE_PUNCT = re.compile(r"^[\W_]+|[\W_]+$")  # "___" fill-in blanks too
_NUMBER = re.compile(r"\d+(?:[.,:/-]\d+)*")
_LIGATURES = {
    "ﬀ": "ff",
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬅ": "st",
    "ﬆ": "st",
}
_SOFT_HYPHEN = "\u00ad"
_LINE_END_HYPHENS = ("-", _SOFT_HYPHEN, "\u2010")  # hyphen-minus, soft hyphen, hyphen
_VOWELS = frozenset("aăâeêioôơuưy")
_QUALITY_VOWELS = frozenset("ăâêôơư")


def _is_invisible(ch: str) -> bool:
    """Format characters (zero-width space and joiners, BOM...), except the soft hyphen, which
    marks a line-end break and is removed after the join."""
    return ch != _SOFT_HYPHEN and unicodedata.category(ch) == "Cf"


def _is_private_use(ch: str) -> bool:
    code = ord(ch)
    return 0xE000 <= code <= 0xF8FF or 0xF0000 <= code <= 0xFFFFD or 0x100000 <= code <= 0x10FFFD


def _split_syllable(base: str) -> tuple[str, str] | None:
    """(onset, rhyme) of a toneless lowercase syllable, or None if it is not one."""
    for onset in ONSETS:
        if base.startswith(onset) and base[len(onset) :] in RHYMES:
            return onset, base[len(onset) :]
    return ("", base) if base in RHYMES else None


def _tone_index(rhyme: str) -> int:
    """Index in ``rhyme`` of the vowel that carries the tone, old-style placement."""
    cluster = len(rhyme) - len(rhyme.lstrip("".join(_VOWELS)))
    vowels = rhyme[:cluster]
    marked = [i for i, ch in enumerate(vowels) if ch in _QUALITY_VOWELS]
    if marked:
        return marked[-1]  # ươ -> ơ, iê -> ê, uô -> ô
    if cluster < len(rhyme):
        return cluster - 1  # closed syllable: last vowel (hoàng, toán)
    if cluster == 3:
        return 1  # oai, oay, uyu, oeo: middle vowel
    return 0  # a, ai, ao, ia, ua, oa, oe, uy: first vowel (hòa, khỏe, thủy)


def unify_tone(word: str) -> str:
    """Put the tone mark of a lowercase NFC syllable on the canonical vowel; other words as is."""
    base, tones = strip_tone(word)
    if len(tones) != 1:
        return word
    parts = _split_syllable(base)
    if parts is None:
        return word
    onset, rhyme = parts  # every rhyme has a vowel
    i = _tone_index(rhyme)
    decomposed = unicodedata.normalize("NFD", rhyme[: i + 1]) + tones
    return unicodedata.normalize("NFC", onset + decomposed + rhyme[i + 1 :])


@dataclass(slots=True)
class NormalizeStats:
    """Counts only: never the text (AGENTS.md §6)."""

    words: int = 0
    tokens: int = 0
    cid_tokens: int = 0
    private_use_chars: int = 0
    ligatures: int = 0
    hyphen_joins: int = 0


def clean_word(text: str, stats: NormalizeStats | None = None) -> str:
    """NFC text of one word without glyph placeholders, private-use characters or ligatures;
    legacy look-alike letters replaced (``quality.LEGACY_CHARS``, shared with the gate)."""
    text = fix_legacy_chars(text)
    cids = len(_CID.findall(text))
    text = _CID.sub("", text)
    private = sum(1 for ch in text if _is_private_use(ch))
    text = "".join(ch for ch in text if not _is_private_use(ch) and not _is_invisible(ch))
    ligatures = sum(1 for ch in text if ch in _LIGATURES)
    text = "".join(_LIGATURES.get(ch, ch) for ch in text)
    if stats is not None:
        stats.cid_tokens += cids
        stats.private_use_chars += private
        stats.ligatures += ligatures
    return unicodedata.normalize("NFC", text)


def token_text(cleaned: str) -> str | None:
    """Normalized token of a cleaned word, or None if nothing is left (punctuation only)."""
    word = _EDGE_PUNCT.sub("", cleaned.replace(_SOFT_HYPHEN, ""))
    if not word:
        return None
    if _NUMBER.fullmatch(word):
        return NUM_TOKEN
    return unify_tone(word.lower())


def _ends_with_hyphen(text: str) -> bool:
    return len(text) > 1 and text.endswith(_LINE_END_HYPHENS) and text[-2].isalpha()


def _joins(left: str, right: str) -> bool:
    """A line-end hyphen joins ``left`` (without the hyphen) and ``right`` unless both are
    Vietnamese syllables (a compound such as ``kinh-tế``, not a broken word)."""
    a, b = _EDGE_PUNCT.sub("", left), _EDGE_PUNCT.sub("", right)
    return not (is_syllable(a) and is_syllable(b))


def normalize(
    lines: Sequence[Line], zones: Sequence[Zone] | None = None
) -> tuple[list[Token], NormalizeStats]:
    """Tokens of ``lines`` (document reading order). ``Token.words`` index the flattened words.

    With ``zones`` (one per line), a line-end hyphen joins the next line of the same zone,
    skipping running headers and footers; without, it joins the next line.
    """
    stats = NormalizeStats()
    words = [w for line in lines for w in line.words]
    stats.words = len(words)
    line_of_word = [i for i, line in enumerate(lines) for _ in line.words]
    first_word = []
    count = 0
    for line in lines:
        first_word.append(count)
        count += len(line.words)
    last_word = {first + len(line.words) - 1 for first, line in zip(first_word, lines, strict=True)}

    def continuation(index: int) -> int | None:
        """Index of the word that continues a hyphenated word ending line ``index``'s line."""
        line_no = line_of_word[index]
        for nxt in range(line_no + 1, len(lines)):
            if zones is not None and zones[nxt] is Zone.HEADER_FOOTER:
                continue
            if zones is not None and zones[nxt] is not zones[line_no]:
                return None
            candidate = first_word[nxt]
            first_char = clean_word(words[candidate].text)[:1]
            return candidate if first_char.isalpha() and first_char.islower() else None
        return None

    tokens: list[Token] = []
    consumed: set[int] = set()
    for i, word in enumerate(words):
        if i in consumed:
            continue
        cleaned = clean_word(word.text, stats)
        sources: tuple[int, ...] = (i,)
        if i in last_word and _ends_with_hyphen(cleaned):
            j = continuation(i)
            if j is not None and _joins(cleaned[:-1], clean_word(words[j].text)):
                cleaned = cleaned[:-1] + clean_word(words[j].text, stats)
                sources = (i, j)
                consumed.add(j)
                stats.hyphen_joins += 1
        text = token_text(cleaned)
        if text is not None:
            tokens.append(Token(text, sources))
    stats.tokens = len(tokens)
    return tokens, stats
