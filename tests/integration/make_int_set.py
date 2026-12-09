"""Inputs of make test-int: synthetic corpus ``<out>/corpus/{A,B}.pdf`` (mounted into the
worker) and the submission ``<out>/check/check.pdf``. Invented text only (AGENTS.md §2.6)."""

from __future__ import annotations

import sys
from pathlib import Path

from tests.fixtures.report_case import write_case_pdfs


def main(argv: list[str]) -> None:
    out = Path(argv[0] if argv else "storage/int")
    write_case_pdfs(out / "corpus", out / "check")


if __name__ == "__main__":
    main(sys.argv[1:])
