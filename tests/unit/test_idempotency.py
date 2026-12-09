"""params_sha256, canonical form p1 (DECISIONS 2026-12-09). The vectors are fixed on purpose:
changing the canonical form must turn this test red (and needs a new prefix)."""

from __future__ import annotations

import unicodedata

from plagcheck.service.idempotency import canonical_params, params_sha256

FULL = {
    "title": "Hệ thống quản lý thư viện",
    "author_name": "Nguyễn Văn A",
    "sources": ["thesis", "paper"],
    "exclude_external_ids": ["DA-2025-17"],
}

# input -> sha256 hex, computed once and frozen
VECTORS = [
    ({}, "e05f1283594c25f56ee5eb91c93cdda6c514356d7a55ddc0126ddfa76072fbd8"),
    (FULL, "7a1476bd163ec600812ffde9398afab0e6ce9cd42a54b4b033067ddee7a6dbd2"),
    ({"title": " x "}, "904d014b372fdc62151683dae4b236c0042bd5359aaafe1022947d1607c5b249"),
]


def test_frozen_vectors() -> None:
    for given, expected in VECTORS:
        assert params_sha256(**given) == expected  # type: ignore[arg-type]


def test_canonical_json() -> None:
    assert canonical_params(**FULL) == (  # type: ignore[arg-type]
        '{"author_name":"Nguyễn Văn A","exclude_external_ids":["DA-2025-17"],'
        '"sources":["paper","thesis"],"title":"Hệ thống quản lý thư viện"}'
    )


def test_missing_null_and_empty_are_the_same() -> None:
    empty = params_sha256()
    assert params_sha256(title=None, author_name=None, sources=None) == empty
    assert params_sha256(title="", author_name="", sources=[], exclude_external_ids=[]) == empty


def test_nfd_order_and_duplicates_do_not_matter() -> None:
    nfd = {k: unicodedata.normalize("NFD", v) if isinstance(v, str) else v for k, v in FULL.items()}
    assert nfd["title"] != FULL["title"]
    assert params_sha256(**nfd) == params_sha256(**FULL)  # type: ignore[arg-type]
    shuffled = {**FULL, "sources": ["paper", "thesis", "paper"]}
    assert params_sha256(**shuffled) == params_sha256(**FULL)  # type: ignore[arg-type]
    ids = ["b", unicodedata.normalize("NFD", "đề-á"), "b", "đề-á"]
    assert canonical_params(exclude_external_ids=ids).count("đề-á") == 1


def test_whitespace_and_values_matter() -> None:
    assert params_sha256(title="x") != params_sha256(title=" x ")
    assert params_sha256(title="x") != params_sha256(author_name="x")
    assert params_sha256(sources=["thesis"]) != params_sha256(sources=["paper"])
