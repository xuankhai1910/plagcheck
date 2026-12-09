"""``checks.params_sha256``: the hash that makes a repeated request idempotent (D1, M4-Q1).

Canonical form, version ``p1`` (DECISIONS 2026-12-09, TẠM). Changing it breaks idempotency for
every stored check: a new form gets a new prefix and the test vectors change on purpose.

- Fields: ``title``, ``author_name``, ``sources``, ``exclude_external_ids``. Not ``file_name``:
  the file is already identified by its sha256, and multipart names differ between clients.
- Strings in Unicode NFC; whitespace is kept as sent (no strip).
- Missing or null: ``""`` for a text field, ``[]`` for a list.
- Lists: NFC, then de-duplicated and sorted (code point order).
- JSON with sorted keys, ``(",", ":")`` separators, ``ensure_ascii=False``; UTF-8; the hashed
  string is ``"p1:" + json``.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Iterable

PARAMS_VERSION = "p1"


def _nfc(text: str | None) -> str:
    return unicodedata.normalize("NFC", text or "")


def canonical_params(
    *,
    title: str | None = None,
    author_name: str | None = None,
    sources: Iterable[str] | None = None,
    exclude_external_ids: Iterable[str] | None = None,
) -> str:
    """The JSON that ``params_sha256`` hashes (without the version prefix)."""
    data = {
        "title": _nfc(title),
        "author_name": _nfc(author_name),
        "sources": sorted({_nfc(s) for s in sources or ()}),
        "exclude_external_ids": sorted({_nfc(s) for s in exclude_external_ids or ()}),
    }
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def params_sha256(
    *,
    title: str | None = None,
    author_name: str | None = None,
    sources: Iterable[str] | None = None,
    exclude_external_ids: Iterable[str] | None = None,
) -> str:
    text = canonical_params(
        title=title,
        author_name=author_name,
        sources=sources,
        exclude_external_ids=exclude_external_ids,
    )
    return hashlib.sha256(f"{PARAMS_VERSION}:{text}".encode()).hexdigest()
