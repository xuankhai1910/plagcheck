"""error_code + error_detail of a failed check (contract D4, PLAN M4 T5), from the engine's
real rejections of the synthetic fixtures, checked against the contract's ErrorDetail schemas.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from plagcheck.config import Settings
from plagcheck.engine.models import ErrorCode, PlagcheckError
from plagcheck.engine.pipeline import index_pdf_with_layout
from plagcheck.service.failures import CORRUPT_PDF, Failure, failure_of

SPEC = Path(__file__).parents[2] / "docs" / "api" / "openapi-v0.json"
SETTINGS = Settings(_env_file=None)


def schemas() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(SPEC.read_text(encoding="utf-8"))
    return data["components"]["schemas"]  # type: ignore[no-any-return]


def conforms(detail: dict[str, Any], name: str) -> None:
    """Required keys, no key outside the schema, enums and integer / number types respected."""
    schema = schemas()[name]
    props: dict[str, Any] = schema["properties"]
    assert set(schema["required"]) <= set(detail)
    assert set(detail) <= set(props)
    for key, value in detail.items():
        prop = props[key]
        if "enum" in prop:
            assert value in prop["enum"], (key, value)
        if prop.get("type") == "integer":
            assert isinstance(value, int) and value >= prop.get("minimum", 0)
        if prop.get("type") == "object":
            assert set(value) <= set(prop["properties"])
            assert all(isinstance(v, float | int) and 0 <= v <= 1 for v in value.values())


def rejection(path: Path) -> PlagcheckError:
    with pytest.raises(PlagcheckError) as caught:
        index_pdf_with_layout(path, "chk_test", SETTINGS)
    return caught.value


def test_scanned_pdf_detail_is_the_contract_shape(synthetic_pdfs: dict[str, Path]) -> None:
    failure = failure_of(rejection(synthetic_pdfs["scanned"]), SETTINGS.limits)
    assert failure.error_code == "SCANNED_PDF"
    assert failure.error_detail is not None
    conforms(failure.error_detail, "ScannedPdfDetail")
    assert failure.error_detail["reason"] == "image_pages"
    assert set(failure.error_detail) == {"reason", "pages", "scan_like_pages", "pages_without_text"}


@pytest.mark.docker  # step 5 may call pdftotext: poppler only (the host's may be xpdf)
@pytest.mark.parametrize(
    ("fixture", "reason", "branch"),
    [
        ("ascii_garbage", "not_vietnamese_or_english", "en"),
        ("legacy_tcvn3", "low_syllable_ratio", "vi"),
    ],
)
def test_unreadable_text_detail_is_the_contract_shape(
    synthetic_pdfs: dict[str, Path], fixture: str, reason: str, branch: str
) -> None:
    failure = failure_of(rejection(synthetic_pdfs[fixture]), SETTINGS.limits)
    assert failure.error_code == "UNREADABLE_TEXT"
    assert failure.error_detail is not None
    conforms(failure.error_detail, "UnreadableTextDetail")
    assert failure.error_detail["reason"] == reason
    assert failure.error_detail["branch"] == branch
    assert failure.error_detail["ratios"]  # numbers only, never text


@pytest.mark.parametrize(
    "content",
    [b"%PDF-1.4\n" + b"0" * 2000, None],
    ids=["magic-then-junk", "truncated-real-pdf"],
)
def test_pdf_the_parser_cannot_read_is_corrupt_pdf(
    tmp_path: Path, synthetic_pdfs: dict[str, Path], content: bytes | None
) -> None:
    path = tmp_path / "broken.pdf"
    whole = synthetic_pdfs["word_style"].read_bytes()
    path.write_bytes(content if content is not None else whole[: len(whole) // 2])
    assert failure_of(rejection(path), SETTINGS.limits) == Failure(CORRUPT_PDF, None)


def test_corrupt_pdf_is_a_contract_error_code() -> None:
    assert CORRUPT_PDF in schemas()["ErrorCode"]["enum"]


def test_too_large_in_the_worker_names_the_limit() -> None:
    failure = failure_of(PlagcheckError(ErrorCode.TOO_LARGE, "too_many_pages"), SETTINGS.limits)
    assert failure.error_detail == {"reason": "too_many_pages", "limit": SETTINGS.limits.max_pages}
    conforms(failure.error_detail, "TooLargeDetail")


def test_other_internal_errors_have_no_detail() -> None:
    failure = failure_of(PlagcheckError(ErrorCode.INTERNAL, "something_else"), SETTINGS.limits)
    assert failure == Failure("INTERNAL", None)
