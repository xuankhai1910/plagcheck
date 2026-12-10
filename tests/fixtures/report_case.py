"""A small check with two corpus sources, for report.pdf / highlight.pdf tests (M5-lite).

Text comes from the synthetic thesis of ``make_pdfs`` (invented): source A holds chapters 1-2,
source B chapter 3. The checked document copies paragraphs of both, across two pages, between
paragraphs of its own (written here, matching nothing).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from plagcheck.config import Settings
from plagcheck.engine.models import CheckResult, IndexedDocument, TokenWords
from plagcheck.engine.pipeline import check_document, index_pdf, index_pdf_with_layout
from plagcheck.engine.retrieval import InMemoryRetriever
from tests.fixtures.make_pdfs import (
    CHAPTER_1,
    CHAPTER_2,
    CHAPTER_3,
    Block,
    Lines,
    PageBreak,
    Para,
    Truth,
    Writer,
    _canvas,
    register_fonts,
)

OWN: tuple[Para, ...] = (
    Para(
        "Đề tài này tìm hiểu cách các hợp tác xã nông nghiệp ở đồng bằng ghi chép sản lượng lúa "
        "theo từng vụ. Nhóm khảo sát mười hai hộ dân và ghi nhận rằng phần lớn vẫn dùng sổ tay "
        "giấy, nên số liệu giữa các vụ thường không khớp nhau."
    ),
    Para(
        "Phần mềm đề xuất cho phép nhập sản lượng bằng điện thoại ngay tại ruộng, tự động quy đổi "
        "đơn vị đo và gửi bảng tổng hợp cho ban điều hành hợp tác xã vào cuối mỗi tuần."
    ),
    Para(
        "Trong giai đoạn tiếp theo, nhóm dự định bổ sung dữ liệu thời tiết để dự báo thời điểm "
        "thu hoạch thích hợp cho từng cánh đồng, giúp nông dân chủ động thuê máy gặt."
    ),
)


@dataclass(frozen=True, slots=True)
class ReportCase:
    check_pdf: Path
    result: CheckResult
    layout: TokenWords
    corpus: dict[str, IndexedDocument]
    settings: Settings


def _write(path: Path, blocks: list[Block], fonts: dict[str, str]) -> Path:
    w = Writer(_canvas(path), "word", Truth(path.stem, "word", None, fonts), decorate=False)
    for b in blocks:
        w.block(b)
    w.finish()
    return path


def write_case_pdfs(corpus_dir: Path, check_dir: Path) -> tuple[Path, Path, Path]:
    """Corpus sources ``A.pdf``, ``B.pdf`` into ``corpus_dir`` and ``check.pdf`` into
    ``check_dir``."""
    fonts = register_fonts()
    corpus_dir.mkdir(parents=True, exist_ok=True)
    check_dir.mkdir(parents=True, exist_ok=True)
    a = _write(corpus_dir / "A.pdf", [*CHAPTER_1, PageBreak(), *CHAPTER_2], fonts)
    b = _write(corpus_dir / "B.pdf", list(CHAPTER_3), fonts)
    # chapter 1 holds "hoà", the ligature "ﬁle" and the hyphen-broken "rela- tional"
    ch1 = [p for p in CHAPTER_1 if isinstance(p, Para | Lines)]
    ch3 = [p for p in CHAPTER_3 if isinstance(p, Para)]
    check = _write(
        check_dir / "check.pdf",
        [OWN[0], *ch1, OWN[1], PageBreak(), *ch3[:2], OWN[2]],
        fonts,
    )
    return a, b, check


def write_long_pdf(path: Path, repeats: int) -> Path:
    """A long submission (the check of ``write_case_pdfs`` ``repeats`` times, two pages each):
    keeps a worker busy for seconds (PLAN M4 T5, a child killed in the middle of a check)."""
    fonts = register_fonts()
    path.parent.mkdir(parents=True, exist_ok=True)
    ch1 = [p for p in CHAPTER_1 if isinstance(p, Para | Lines)]
    ch3 = [p for p in CHAPTER_3 if isinstance(p, Para)]
    one: list[Block] = [OWN[0], *ch1, OWN[1], PageBreak(), *ch3[:2], OWN[2], PageBreak()]
    return _write(path, one * repeats, fonts)


def check_texts() -> list[str]:
    """Paragraph texts of check.pdf (to prove none of it leaks into logs or the database)."""
    ch1 = [p for p in CHAPTER_1 if isinstance(p, Para | Lines)]
    ch3 = [p for p in CHAPTER_3 if isinstance(p, Para)]
    out = []
    for block in [OWN[0], *ch1, OWN[1], *ch3[:2], OWN[2]]:
        out.append(block.text if isinstance(block, Para) else " ".join(block.lines))
    return out


def build_report_case(out: Path, settings: Settings) -> ReportCase:
    a, b, check = write_case_pdfs(out, out)
    corpus = {i: index_pdf(p, i, settings) for i, p in (("A", a), ("B", b))}
    doc, layout = index_pdf_with_layout(check, "Q", settings)
    result = check_document(doc, InMemoryRetriever(corpus.values(), settings.retrieval), settings)
    return ReportCase(check, result, layout, corpus, settings)
