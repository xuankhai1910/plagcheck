"""Shingles, xxhash64 and winnowing (engine/fingerprint.py, ARCHITECTURE.md §4.1)."""

from __future__ import annotations

import random

import pytest

from plagcheck.config import Settings
from plagcheck.engine.fingerprint import fingerprints, shingle_hash, shingle_hashes, winnow

SETTINGS = Settings(_env_file=None)
K, W = SETTINGS.fingerprint.k, SETTINGS.fingerprint.w
VOCAB = [f"âm{i}" for i in range(400)]


def _stream(rng: random.Random, n: int) -> list[str]:
    return [rng.choice(VOCAB) for _ in range(n)]


def _hashes(tokens: list[str]) -> set[int]:
    return {f.hash for f in fingerprints(tokens, range(len(tokens)), K, W)}


def test_shingle_hash_is_xxh64_of_the_joined_tokens() -> None:
    assert shingle_hash(["hệ", "thống"]) == shingle_hash(["hệ", "thống"])
    assert shingle_hash(["hệ", "thống"]) != shingle_hash(["hệthống"])
    assert 0 <= shingle_hash(["a"]) < 2**64
    assert len(shingle_hashes(list("abcdef"), 5)) == 2
    assert shingle_hashes(list("abcd"), 5) == []  # shorter than k: no shingle


def test_winnow_picks_the_rightmost_minimum_once() -> None:
    assert winnow([5, 3, 4, 3, 9, 9, 1], 3) == [1, 3, 6]
    assert winnow([2, 2, 2, 2], 2) == [1, 2, 3]
    assert winnow([7, 1, 7], 8) == [1]  # one short window
    assert winnow([], 8) == []


def _brute_force(hashes: list[int], w: int) -> list[int]:
    chosen: list[int] = []
    for start in range(len(hashes) - w + 1):
        best = min(range(start, start + w), key=lambda i: (hashes[i], -i))
        if not chosen or chosen[-1] != best:
            chosen.append(best)
    return chosen


def test_winnow_matches_the_definition() -> None:
    rng = random.Random(3)
    for _ in range(300):
        hashes = [rng.randrange(6) for _ in range(rng.randrange(W, 60))]
        assert winnow(hashes, W) == _brute_force(hashes, W)


def test_positions_are_document_indices_of_the_shingle_start() -> None:
    tokens = _stream(random.Random(1), 40)
    positions = list(range(100, 140))
    for fp in fingerprints(tokens, positions, K, W):
        assert 100 <= fp.pos <= 140 - K
        start = fp.pos - 100
        assert fp.hash == shingle_hash(tokens[start : start + K])
    with pytest.raises(ValueError, match="position"):
        fingerprints(tokens, positions[:-1], K, W)


@pytest.mark.parametrize("seed", range(1000))
def test_a_shared_run_of_w_plus_k_minus_1_tokens_always_shares_a_fingerprint(seed: int) -> None:
    rng = random.Random(seed)
    run = _stream(rng, SETTINGS.fingerprint.guaranteed_match_tokens)  # 12 tokens
    a = _stream(rng, rng.randrange(0, 60)) + run + _stream(rng, rng.randrange(0, 60))
    b = _stream(rng, rng.randrange(0, 60)) + run + _stream(rng, rng.randrange(0, 60))
    assert _hashes(a) & _hashes(b)


def test_runs_shorter_than_k_share_nothing() -> None:
    rng = random.Random(9)
    a = [f"x{i}" for i in range(50)]
    b = [f"y{i}" for i in range(50)]
    b[20 : 20 + K - 1] = a[10 : 10 + K - 1]
    assert not _hashes(a) & _hashes(b)
    assert _hashes(_stream(rng, 30))  # sanity: a stream has fingerprints


def test_deterministic_and_density_close_to_two_over_w_plus_one() -> None:
    tokens = _stream(random.Random(5), 20_000)
    first = fingerprints(tokens, range(len(tokens)), K, W)
    assert first == fingerprints(tokens, range(len(tokens)), K, W)
    density = len(first) / (len(tokens) - K + 1)
    assert density == pytest.approx(2 / (W + 1), rel=0.1)
