"""Rule-based sentence splitting over normalized tokens (ARCHITECTURE.md §3.7).

A sentence ends after a word ending in ``. ? ! ; …`` unless the word is a known abbreviation
(``TS.``, ``ThS.``, ``PGS.``, ``v.v.``, ``Tp.``, ``TP.``...), an initial (``A.``) or a number at
the start of a line or after a chapter word (``1.``, ``Chương 1.``). Sentences also break
before a bullet or numbered item, around headings (all-capital lines; a numbered or chapter line
without final punctuation followed by a capitalised line, the number possibly glued onto the
first word: ``1.1.2.Tại``), and where the zone changes. Running
headers and footers become sentences of their own without cutting the body sentence that
continues across the page break. Short sentences are kept here: ``min_sentence_tokens`` is
applied when matching (M2).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from plagcheck.engine.models import Line, Sentence, Token, Zone

_ABBREVIATIONS_TEXT = """
ts. ths. pgs. gs. ks. bs. ths.bs. v.v. tp. tt. q. p. nxb. tr. vd. đ/c.
e.g. i.e. etc. fig. al. vol. no. pp. ed. eds. dr. mr. ms.
"""
ABBREVIATIONS = frozenset(_ABBREVIATIONS_TEXT.split())  # compared in lowercase
_SENTENCE_END = ".?!;…"
_CLOSERS = "\"'\u201d\u2019)]}\u00bb"
_DASHES = "-\u2013\u2014"  # hyphen-minus, en dash, em dash
_BULLETS = frozenset("•●○◦▪▫■□◆◇►▸➢➤✓✔+*\u00b7" + _DASHES)
# 1. 1) (1) a) A. IV. and section numbers 2.3 / 2.3.1; roman numerals in capitals only.
_ENUMERATOR = re.compile(r"\(?(?:\d+(?:\.\d+)*|[a-zđA-Z]|[IVXLC]+)[.)]|\d+(?:\.\d+)+")
_CHAPTER_WORDS = frozenset({"chương", "phần", "chapter", "part"})
# A section number glued onto the first word of a heading: "1.1.2.Tại", "2.Giới".
_GLUED_NUMBER = re.compile(r"\(?\d+(?:\.\d+)*\.(?=[^\W\d_])")
_INITIAL = re.compile(r"[^\W\d_]\.", re.UNICODE)


def _word(text: str) -> str:
    return unicodedata.normalize("NFC", text).strip()


def is_list_marker(text: str) -> bool:
    """A bullet or an item / section number: ``•``, ``-``, ``1.``, ``a)``, ``(2)``, ``IV.``,
    ``2.3``."""
    word = _word(text)
    if not word:
        return False
    glued_bullet = word[0] in _BULLETS and len(word) > 1 and word[1].isalpha()  # "•Quản"
    return word in _BULLETS or glued_bullet or bool(_ENUMERATOR.fullmatch(word))


def ends_sentence(text: str, *, numbering: bool = False) -> bool:
    """True if a sentence ends after the word ``text``. ``numbering``: the word opens a line or
    follows a chapter word, where ``1.`` / ``IV.`` number an item or a chapter."""
    word = _word(text).rstrip(_CLOSERS)
    if not word or word[-1] not in _SENTENCE_END:
        return False
    if word[-1] == ".":
        if word.lower().lstrip("(\"'\u201c\u2018") in ABBREVIATIONS or _INITIAL.fullmatch(word):
            return False
        if numbering and _ENUMERATOR.fullmatch(word):
            return False  # "1." opening a list item, "Chương 1."
    return True


def _starts_block(line: Line) -> bool:
    first = _word(line.words[0].text)
    return (
        is_list_marker(first) or first.lower() in _CHAPTER_WORDS or bool(_GLUED_NUMBER.match(first))
    )


def is_capital_heading(line: Line) -> bool:
    letters = [ch for ch in line.text if ch.isalpha()]
    return len(letters) >= 2 and all(ch.isupper() for ch in letters)


def _starts_capitalised(line: Line) -> bool:
    letters = [ch for ch in line.text if ch.isalpha()]
    return bool(letters) and letters[0].isupper()


def _breaks_after(line: Line, following: Line | None) -> bool:
    if is_capital_heading(line):
        return True
    return (
        _starts_block(line)
        and not ends_sentence(line.words[-1].text)
        and following is not None
        and _starts_capitalised(following)
    )


def segment(
    tokens: Sequence[Token], lines: Sequence[Line], zones: Sequence[Zone]
) -> list[Sentence]:
    """Sentences of ``tokens`` in document order; ``zones`` has one label per line."""
    if len(zones) != len(lines):
        raise ValueError("one zone per line")
    token_at = {t.words[0]: (k, t) for k, t in enumerate(tokens)}
    body_lines = [i for i, z in enumerate(zones) if z is not Zone.HEADER_FOOTER]
    next_body = dict(zip(body_lines, [*body_lines[1:], None], strict=True))

    sentences: list[Sentence] = []
    current: list[tuple[int, Token]] = []
    current_zone: Zone | None = None

    def close() -> None:
        if current and current_zone is not None:
            sentences.append(Sentence(current[0][0], tuple(t for _, t in current), current_zone))
        current.clear()

    first = 0
    for line_no, line in enumerate(lines):
        indices = range(first, first + len(line.words))
        first += len(line.words)
        zone = zones[line_no]
        if zone is Zone.HEADER_FOOTER:
            own = [token_at[i] for i in indices if i in token_at]
            if own:
                sentences.append(Sentence(own[0][0], tuple(t for _, t in own), zone))
            continue
        if zone is not current_zone or _starts_block(line) or is_capital_heading(line):
            close()
        current_zone = zone
        previous = ""
        for i, word in zip(indices, line.words, strict=True):
            if i in token_at:
                current.append(token_at[i])
            numbering = i == indices.start or _word(previous).lower() in _CHAPTER_WORDS
            if ends_sentence(word.text, numbering=numbering):
                close()
            previous = word.text
        following = next_body[line_no]
        if _breaks_after(line, lines[following] if following is not None else None):
            close()
    close()
    sentences.sort(key=lambda s: s.start)
    return sentences
