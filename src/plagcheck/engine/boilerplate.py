"""Boilerplate sentences (M2 task 13, DECISIONS 2026-12-07): tagged when indexed, matched like
any sentence, but a match on them is listed and not counted.

Kinds (``Boilerplate``), from the rules measured on the cross-check (findings/common-filter.md):

- ``toc``: a table-of-contents line that reached the matched zone (dot leaders);
- ``heading``: short, no final punctuation, numbered / ``Chương …`` / all capitals;
- ``use_case``: a short step (optional number, actor, optional auxiliary, step verb) or a short
  sentence naming a use-case field;
- ``thanks``: acknowledgement or declaration phrase.

A match is boilerplate when a switched-on kind applies: ``toc`` and ``heading`` on either side
(check or source sentence), ``use_case`` and ``thanks`` on the check sentence.

Gap filling (``boilerplate.gap_fill``) lets a copied passage keep its short use-case steps. A run
is the matches of one source on check sentences at most ``align.merge_max_gap_sentences`` apart;
counted matches (not boilerplate, not on a common sentence) anchor it. A boilerplate match of the
run counts after all when:

- ``sandwich``: it lies between two counted matches of the run;
- ``adjacent``: walking from it through the boilerplate matches of the run, the first counted
  match reached on either side lies in a block of at least ``gap_fill_min_counted`` counted
  matches next to each other in the run (with 1: the run holds a counted match);
- ``off``: never.

Phrase lists live in ``Settings.boilerplate``; text is compared after NFC, case ignored.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache

from plagcheck.config import BoilerplateSettings, GapFill, Settings
from plagcheck.engine.models import Boilerplate, IndexedDocument, IndexedSentence, Match

_FINAL = (".", "?", "!", ";", ":")
_NUMBERED = re.compile(r"^\s*(?:\d+(?:\s*\.\s*\d+)*\s*\.?|[IVX]+\s*\.)\s*\S")
_STEP_NUMBER = r"(?:\d+[a-z]?\s*[.)]\s*)?"


def _alternatives(phrases: Iterable[str]) -> str:
    """Regex alternation of NFC phrases, longest first, inner spaces matching any whitespace."""
    ordered = sorted({unicodedata.normalize("NFC", p) for p in phrases}, key=len, reverse=True)
    if not ordered:
        return "(?!)"  # an empty list matches nothing
    return "|".join(r"\s+".join(re.escape(w) for w in p.split()) for p in ordered)


@dataclass(frozen=True, slots=True)
class Rules:
    """Compiled rules of one ``BoilerplateSettings``."""

    settings: BoilerplateSettings
    leaders: re.Pattern[str]
    heading_word: re.Pattern[str]
    step: re.Pattern[str]
    field: re.Pattern[str]
    thanks: re.Pattern[str]

    @classmethod
    @lru_cache(maxsize=8)
    def of(cls, s: BoilerplateSettings) -> Rules:
        aux = _alternatives(s.use_case_auxiliaries) if s.use_case_auxiliaries else ""
        return cls(
            settings=s,
            leaders=re.compile(rf"(?:\.\s*){{{s.toc_min_leader_dots},}}|…{{2,}}"),
            heading_word=re.compile(rf"^\s*(?:{_alternatives(s.heading_words)})(?!\w)", re.I),
            step=re.compile(
                rf"^\s*{_STEP_NUMBER}(?:{_alternatives(s.use_case_actors)})\s+"
                + (rf"(?:(?:{aux})\s+)?" if aux else "")
                + rf"(?:{_alternatives(s.use_case_verbs)})(?!\w)",
                re.I,
            ),
            field=re.compile(_alternatives(s.use_case_fields), re.I),
            thanks=re.compile(_alternatives(s.thanks_phrases), re.I),
        )


def _is_heading(text: str, tokens: int, rules: Rules) -> bool:
    s = rules.settings
    if tokens > s.heading_max_tokens or text.endswith(_FINAL):
        return False
    letters = "".join(ch for ch in text if ch.isalpha())
    caps = len(letters) >= s.heading_min_caps_letters and letters.isupper()
    return bool(_NUMBERED.match(text) or rules.heading_word.match(text) or caps)


def tags(text: str, tokens: int, rules: Rules) -> frozenset[Boilerplate]:
    """Boilerplate kinds of a sentence: its original words (``text``) and token count."""
    text = unicodedata.normalize("NFC", text).strip()
    s = rules.settings
    out: set[Boilerplate] = set()
    if rules.leaders.search(text):
        out.add(Boilerplate.TOC)
    if _is_heading(text, tokens, rules):
        out.add(Boilerplate.HEADING)
    if tokens <= s.use_case_max_tokens and (rules.step.match(text) or rules.field.search(text)):
        out.add(Boilerplate.USE_CASE)
    if rules.thanks.search(text):
        out.add(Boilerplate.THANKS)
    return frozenset(out)


def _switched(settings: BoilerplateSettings) -> tuple[frozenset[Boilerplate], ...]:
    """(kinds on either side, kinds on the check side) that are switched on."""
    either = {Boilerplate.TOC: settings.toc, Boilerplate.HEADING: settings.heading}
    check = {Boilerplate.USE_CASE: settings.use_case, Boilerplate.THANKS: settings.thanks}
    return (
        frozenset(k for k, on in either.items() if on),
        frozenset(k for k, on in check.items() if on),
    )


def is_boilerplate(check: IndexedSentence, source: IndexedSentence, settings: Settings) -> bool:
    either, check_only = _switched(settings.boilerplate)
    return bool((check.boilerplate | source.boilerplate) & either or check.boilerplate & check_only)


def boilerplate_matches(
    check: IndexedDocument,
    matches: Sequence[Match],
    source_of: Callable[[str], IndexedDocument],
    counted_elsewhere: Collection[int],
    settings: Settings,
) -> set[tuple[int, str]]:
    """(check sentence, source id) of the matches not counted as boilerplate, after gap
    filling. ``counted_elsewhere``: check sentences already left out for another reason
    (common sentences); they neither count as boilerplate nor anchor a gap."""
    flagged = {
        (m.check_sentence, m.source_id)
        for m in matches
        if is_boilerplate(
            check.sentences[m.check_sentence],
            source_of(m.source_id).sentences[m.source_sentence],
            settings,
        )
    }
    mode = settings.boilerplate.gap_fill
    if mode is GapFill.OFF or not flagged:
        return flagged
    step = 1 + settings.align.merge_max_gap_sentences
    by_source: defaultdict[str, list[int]] = defaultdict(list)
    for m in matches:
        if m.check_sentence not in counted_elsewhere:
            by_source[m.source_id].append(m.check_sentence)
    for source_id, sentences in by_source.items():
        sentences.sort()
        run: list[int] = []
        for i in [*sentences, None]:
            if run and (i is None or i - run[-1] > step):
                _fill(run, source_id, flagged, settings.boilerplate)
                run = []
            if i is not None:
                run.append(i)
    return flagged


def _fill(
    run: list[int], source_id: str, flagged: set[tuple[int, str]], s: BoilerplateSettings
) -> None:
    """Unflag the boilerplate matches of ``run`` that ``s.gap_fill`` lets count."""
    is_counted = [(i, source_id) not in flagged for i in run]
    if not any(is_counted):
        return
    if s.gap_fill is GapFill.SANDWICH:
        counted = [i for i, c in zip(run, is_counted, strict=True) if c]
        flagged.difference_update((i, source_id) for i in run if counted[0] < i < counted[-1])
        return
    block = _blocks(is_counted)
    rescued = []
    for k, c in enumerate(is_counted):
        if c:
            continue
        for direction in (-1, 1):
            j = k + direction
            while 0 <= j < len(run) and not is_counted[j]:
                j += direction
            if 0 <= j < len(run) and block[j] >= s.gap_fill_min_counted:
                rescued.append(run[k])
                break
    flagged.difference_update((i, source_id) for i in rescued)


def _blocks(is_counted: list[bool]) -> list[int]:
    """Length of the block of counted matches next to each other that each position lies in
    (0 for a boilerplate match)."""
    out = [0] * len(is_counted)
    start = 0
    for k in range(len(is_counted) + 1):
        if k == len(is_counted) or not is_counted[k]:
            out[start:k] = [k - start] * (k - start)
            start = k + 1
    return out
