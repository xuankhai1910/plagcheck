"""Broken-font ASCII garbage made from Vietnamese fixture text, for the readability gates.

A font without a usable ToUnicode map yields glyph codes instead of letters. The transforms
below imitate four such cases; the extraction spike runs the quality gates on their output.
Seeded, so every run of ``make spike`` gives the same numbers.
"""

from __future__ import annotations

import random
import string
import unicodedata
from collections.abc import Callable, Sequence

SEED = 7
_LOWER = string.ascii_lowercase
_PRINTABLE = [c for c in string.printable if not c.isspace()]


def strip_marks(word: str) -> str:
    """Vietnamese letters to their bare ASCII base: ``đường`` -> ``duong``."""
    word = word.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", word) if not unicodedata.combining(c))


def _caesar(word: str) -> str:
    return "".join(
        chr((ord(c.lower()) - 97 + 3) % 26 + 97) if c.lower() in _LOWER else c
        for c in strip_marks(word)
    )


def garbage_transforms(words: Sequence[str], seed: int = SEED) -> dict[str, Callable[[str], str]]:
    """Name -> transform of one token. Glyph maps cover every character of ``words``."""
    rng = random.Random(seed)
    permutation = dict(zip(_LOWER, rng.sample(_LOWER, len(_LOWER)), strict=True))
    alphabet = sorted({c for w in words for c in unicodedata.normalize("NFC", w.lower())})
    to_printable = {c: rng.choice(_PRINTABLE) for c in alphabet}
    to_letter = {c: rng.choice(string.ascii_letters) for c in alphabet}

    def permute(word: str) -> str:
        return "".join(permutation.get(c.lower(), c) for c in strip_marks(word))

    def glyph_to_letter(word: str) -> str:
        return "".join(to_letter.get(c, c) for c in word.lower())

    def glyph_to_printable(word: str) -> str:
        return "".join(to_printable.get(c, c) for c in word.lower())

    return {
        "Caesar shift +3, marks lost": _caesar,
        "letter permutation, marks lost": permute,
        "each glyph -> random ASCII letter": glyph_to_letter,
        "each glyph -> random printable ASCII": glyph_to_printable,
    }
