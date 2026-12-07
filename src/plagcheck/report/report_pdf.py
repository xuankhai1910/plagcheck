"""report.pdf from a Jinja2 template rendered by WeasyPrint (ARCHITECTURE.md §6.1).

M5-lite (demo 2026-12-09) renders parts 1, 2, 4, 5 and 7: document, result, sources, passages
and the footer. Parts 3 (excluded words) and 6 (common sentences), ``private`` sources, logo
and school template are in the M5 backlog. Fonts: Noto Sans / Noto Serif of the Docker image;
WeasyPrint needs pango, so rendering runs in the image (``make check``, ``make demo``).
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, PackageLoader, select_autoescape

from plagcheck.report.model import LABELS, ReportData, page_range, pct

FOOTER = "Trùng lặp không đồng nghĩa với đạo văn; kết luận thuộc về người đánh giá."


def _environment() -> Environment:
    env = Environment(
        loader=PackageLoader("plagcheck.report", "templates"),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["pct"] = pct
    env.filters["pages"] = page_range
    env.filters["label"] = lambda value: LABELS[value]
    env.filters["ratio"] = lambda x: pct(round(x * 1000))
    return env


def render_html(data: ReportData) -> str:
    return _environment().get_template("report.html").render(r=data, footer=FOOTER)


def write_report(data: ReportData, out: Path) -> None:
    from weasyprint import HTML  # imported here: needs pango (Docker image)

    HTML(string=render_html(data)).write_pdf(out)
