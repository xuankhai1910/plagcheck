"""Inputs of make test-int: synthetic corpus ``<out>/corpus/{A,B}.pdf`` (mounted into the
worker), the submission ``<out>/check/check.pdf``, a long submission ``<out>/check/long.pdf``
(a child killed mid-check, PLAN M4 T5) and the gate fixtures of ``make_pdfs`` in
``<out>/fixtures`` (SCANNED_PDF, UNREADABLE_TEXT). Invented text only (AGENTS.md §2.6)."""

from __future__ import annotations

import sys
from pathlib import Path

from tests.fixtures.make_pdfs import build_all
from tests.fixtures.report_case import write_case_pdfs, write_long_pdf

LONG_REPEATS = 100  # ~200 pages: several seconds of extraction in the worker


def main(argv: list[str]) -> None:
    out = Path(argv[0] if argv else "storage/int")
    write_case_pdfs(out / "corpus", out / "check")
    write_long_pdf(out / "check" / "long.pdf", LONG_REPEATS)
    build_all(out / "fixtures")


if __name__ == "__main__":
    main(sys.argv[1:])
