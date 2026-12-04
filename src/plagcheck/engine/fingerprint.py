"""k-syllable shingles, xxhash64, winnowing with window w (ARCHITECTURE.md §4.1).

The input is the token stream of the sentences that are matched (``body``), with the document
token index of every element. A shingle is ``k`` consecutive tokens; its hash is xxh64 of the
tokens joined by spaces. Winnowing keeps, in every window of ``w`` consecutive shingle hashes,
the smallest one (the rightmost one on ties: "robust winnowing", Schleimer et al. 2003), and
records it once per position. Guarantee: two streams sharing a run of at least ``w + k - 1``
tokens share at least one fingerprint hash; runs shorter than ``k`` never do.
"""

from __future__ import annotations

from collections.abc import Sequence

import xxhash

from plagcheck.engine.models import Fingerprint


def shingle_hash(tokens: Sequence[str]) -> int:
    """xxh64 of the tokens joined by single spaces (tokens never contain spaces)."""
    return xxhash.xxh64_intdigest(" ".join(tokens).encode("utf-8"))


def shingle_hashes(tokens: Sequence[str], k: int) -> list[int]:
    """Hash of every run of ``k`` consecutive tokens; empty when there are fewer than ``k``."""
    return [shingle_hash(tokens[i : i + k]) for i in range(len(tokens) - k + 1)]


def winnow(hashes: Sequence[int], w: int) -> list[int]:
    """Indices into ``hashes`` selected by robust winnowing, in increasing order.

    Fewer hashes than ``w`` make one short window: its minimum is kept.
    """
    if not hashes:
        return []
    if len(hashes) <= w:
        best = min(range(len(hashes)), key=lambda i: (hashes[i], -i))
        return [best]
    selected: list[int] = []
    previous = -1
    for start in range(len(hashes) - w + 1):
        window = range(start, start + w)
        if previous in window and all(hashes[i] > hashes[previous] for i in window if i > previous):
            continue  # the previous choice is still the rightmost minimum of this window
        best = min(window, key=lambda i: (hashes[i], -i))
        if best != previous:
            selected.append(best)
            previous = best
    return selected


def fingerprints(
    tokens: Sequence[str], positions: Sequence[int], k: int, w: int
) -> tuple[Fingerprint, ...]:
    """Fingerprints of a token stream; ``positions[i]`` is the document index of ``tokens[i]``."""
    if len(tokens) != len(positions):
        raise ValueError("one position per token")
    hashes = shingle_hashes(tokens, k)
    return tuple(Fingerprint(hashes[i], positions[i]) for i in winnow(hashes, w))
