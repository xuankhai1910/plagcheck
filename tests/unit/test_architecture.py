"""Import-boundary rules from AGENTS.md §2.7 and §3, checked statically on the source tree.

- ``plagcheck.engine`` is pure: no service/report/cli, no DB, queue, web or PDF-rendering libs.
- PyMuPDF may only be imported by ``plagcheck.report.highlight_pdf``: its text extraction glues
  ~11% of syllable boundaries on LaTeX PDFs, so it must never be used to extract text.
- ReportLab is a dev dependency: only ``tests/fixtures/`` may import it.
- Word segmenters (underthesea, pyvi) are not used: tokens are syllables.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCANNED_DIRS = ("src", "eval", "tests")

ENGINE_PKG = "plagcheck.engine"
ENGINE_FORBIDDEN = (
    "plagcheck.service",
    "plagcheck.report",
    "plagcheck.cli",
    "sqlalchemy",
    "alembic",
    "psycopg",
    "celery",
    "redis",
    "fastapi",
    "starlette",
    "uvicorn",
    "weasyprint",
    "jinja2",
)
PYMUPDF = ("fitz", "pymupdf")
PYMUPDF_ALLOWED_MODULES = frozenset({"plagcheck.report.highlight_pdf"})
REPORTLAB = ("reportlab",)
REPORTLAB_ALLOWED_PREFIX = "tests.fixtures"
WORD_SEGMENTERS = ("underthesea", "pyvi")


@dataclass(frozen=True, slots=True)
class SourceFile:
    module: str
    is_package: bool
    text: str


def _matches(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == p or name.startswith(p + ".") for p in prefixes)


def imported_modules(src: SourceFile) -> set[str]:
    """Absolute names of every module imported by ``src`` (relative imports resolved)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(src.text)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = node.module or ""
            else:
                parts = src.module.split(".")
                if not src.is_package:
                    parts = parts[:-1]
                parts = parts[: len(parts) - (node.level - 1)]
                base = ".".join([*parts, node.module] if node.module else parts)
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return names


def find_violations(files: list[SourceFile]) -> list[str]:
    violations: list[str] = []
    for f in files:
        in_engine = _matches(f.module, (ENGINE_PKG,))
        for name in sorted(imported_modules(f)):
            if in_engine and _matches(name, ENGINE_FORBIDDEN):
                violations.append(f"{f.module}: engine must not import {name}")
            if _matches(name, PYMUPDF) and f.module not in PYMUPDF_ALLOWED_MODULES:
                violations.append(f"{f.module}: PyMuPDF only allowed in report/highlight_pdf.py")
            if _matches(name, REPORTLAB) and not _matches(f.module, (REPORTLAB_ALLOWED_PREFIX,)):
                violations.append(f"{f.module}: reportlab only allowed in tests/fixtures/")
            if _matches(name, WORD_SEGMENTERS):
                violations.append(f"{f.module}: word segmenter {name} is not used")
    return violations


def _module_of(path: Path) -> SourceFile:
    rel = path.relative_to(REPO)
    if rel.parts[0] == "src":
        rel = rel.relative_to("src")
    parts = list(rel.with_suffix("").parts)
    is_package = parts[-1] == "__init__"
    if is_package:
        parts = parts[:-1]
    return SourceFile(".".join(parts), is_package, path.read_text(encoding="utf-8"))


def repo_sources() -> list[SourceFile]:
    files: list[SourceFile] = []
    for top in SCANNED_DIRS:
        root = REPO / top
        if root.is_dir():
            files.extend(_module_of(p) for p in sorted(root.rglob("*.py")))
    return files


# ------------------------------------------------------------------ the real checks

# Repository layout required by AGENTS.md §3.
REQUIRED_MODULES = (
    "plagcheck.config",
    "plagcheck.cli",
    "plagcheck.engine",
    "plagcheck.engine.models",
    "plagcheck.engine.extract",
    "plagcheck.engine.extract.quality",
    "plagcheck.engine.zones",
    "plagcheck.engine.normalize",
    "plagcheck.engine.segment",
    "plagcheck.engine.fingerprint",
    "plagcheck.engine.retrieval",
    "plagcheck.engine.align",
    "plagcheck.engine.scoring",
    "plagcheck.engine.pipeline",
    "plagcheck.report.report_pdf",
    "plagcheck.report.highlight_pdf",
    "plagcheck.service.api",
    "plagcheck.service.db",
    "plagcheck.service.worker",
    "plagcheck.service.storage",
    "plagcheck.service.webhook",
)


def test_repo_layout_matches_agents_md() -> None:
    modules = {f.module for f in repo_sources()}
    assert [m for m in REQUIRED_MODULES if m not in modules] == []


def test_repo_respects_import_boundaries() -> None:
    files = repo_sources()
    assert any(f.module == "plagcheck.engine" for f in files), "scanner did not find the engine"
    assert find_violations(files) == []


# ------------------------------------------------------------------ checker self-tests


def test_flags_engine_importing_service_absolute() -> None:
    f = SourceFile("plagcheck.engine.align", False, "from plagcheck.service.db import repo\n")
    assert find_violations([f]) == [
        "plagcheck.engine.align: engine must not import plagcheck.service.db",
        "plagcheck.engine.align: engine must not import plagcheck.service.db.repo",
    ]


def test_flags_engine_importing_service_relative() -> None:
    f = SourceFile("plagcheck.engine.extract.plumber", False, "from ...service import storage\n")
    assert "plagcheck.engine.extract.plumber: engine must not import plagcheck.service" in (
        find_violations([f])
    )


def test_flags_engine_importing_infrastructure_libs() -> None:
    f = SourceFile("plagcheck.engine", True, "import sqlalchemy\nimport celery.app\n")
    assert len(find_violations([f])) == 2


def test_engine_may_import_engine() -> None:
    f = SourceFile("plagcheck.engine.align", False, "from .models import Match\nimport rapidfuzz\n")
    assert find_violations([f]) == []


def test_pymupdf_only_in_highlight_module() -> None:
    ok = SourceFile("plagcheck.report.highlight_pdf", False, "import pymupdf\n")
    bad = SourceFile("plagcheck.report.report_pdf", False, "import fitz\n")
    assert find_violations([ok]) == []
    assert find_violations([bad]) == [
        "plagcheck.report.report_pdf: PyMuPDF only allowed in report/highlight_pdf.py"
    ]


def test_reportlab_only_in_fixtures() -> None:
    ok = SourceFile("tests.fixtures.make_pdfs", False, "from reportlab.pdfgen import canvas\n")
    bad = SourceFile("eval.extract_spike", False, "import reportlab\n")
    assert find_violations([ok]) == []
    assert len(find_violations([bad])) == 1


def test_word_segmenters_banned_everywhere() -> None:
    f = SourceFile("tests.unit.test_x", False, "from underthesea import word_tokenize\n")
    assert len(find_violations([f])) == 2  # 'underthesea' and 'underthesea.word_tokenize'
