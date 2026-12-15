"""GET /v1/checks/{id}/result body (PLAN M4 T4, contract ``CheckResult``), built by the worker
from the report model: valid against the contract with no extra key, numbered as report.pdf,
no text, sources beyond the palette listed one by one as the report's 'Nguồn khác' row."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any

import pytest

from plagcheck.config import ReportSettings, Settings
from plagcheck.engine.models import BBox, SourceShare, Word
from plagcheck.engine.pipeline import PIPELINE_VERSION
from plagcheck.report.model import TENTHS, ReportData, SourceView, build, largest_remainder
from plagcheck.service.api.schemas import CONTRACT_SUMMARY, RESULT_FORMAT
from plagcheck.service.checks import result_of, summary_of
from tests.fixtures.report_case import ReportCase, build_report_case, check_texts
from tests.support.contract import errors

SETTINGS = Settings(_env_file=None)
CHECK_ID = "chk_01JEXAMPLE0000000000000000"


@pytest.fixture(scope="module")
def case(tmp_path_factory: pytest.TempPathFactory) -> ReportCase:
    return build_report_case(tmp_path_factory.mktemp("result_case"), SETTINGS)


def report_of(case: ReportCase, settings: Settings = SETTINGS) -> ReportData:
    return build(
        case.result,
        case.layout,
        case.corpus.__getitem__,
        settings,
        "check.pdf",
        datetime(2026, 12, 15, 9, 0),
        PIPELINE_VERSION,
    )


def body_of(case: ReportCase, report: ReportData, settings: Settings = SETTINGS) -> dict[str, Any]:
    """What GET /result answers: check_id, the contract's summary, the stored result."""
    stored = result_of(case.result, report, settings)
    assert stored.pop("format") == RESULT_FORMAT
    summary = summary_of(case.result, report)
    return {
        "check_id": CHECK_ID,
        "summary": {k: summary[k] for k in CONTRACT_SUMMARY},
        **stored,
    }


def strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in [k, *strings(v)]]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


def test_body_is_valid_against_the_contract_without_extra_keys(case: ReportCase) -> None:
    body = body_of(case, report_of(case))
    assert body["passages"] and body["sources"]  # not a vacuous pass
    assert errors("CheckResult", body) == []


def test_body_has_no_text(case: ReportCase) -> None:
    """Keys and values are ids, colors, labels and zone names: no word of the submission."""
    found = strings(body_of(case, report_of(case)))
    assert not [s for s in found if " " in s]
    words = {w for text in check_texts() for w in text.split() if len(w) > 3}
    assert not words & set(found)


def test_passages_are_numbered_as_the_report(case: ReportCase) -> None:
    report = report_of(case)
    body = body_of(case, report)
    assert [(p["number"], p["source_ref"], p["color"]) for p in body["passages"]] == [
        (p.number, p.source_id, p.color) for p in report.passages
    ]
    for got, view in zip(body["passages"], report.passages, strict=True):
        assert got["check_pages"] == sorted({w.page for w in view.words})
        assert got["words"] == sum(span.hit for pair in view.pairs for span in pair.check)
        assert len(got["matches"]) == len(view.pairs)


def test_passage_words_add_up_to_their_source(case: ReportCase) -> None:
    body = body_of(case, report_of(case))
    for source in body["sources"]:
        mine = [p for p in body["passages"] if p["source_ref"] == source["source_ref"]]
        assert sum(p["words"] for p in mine) == source["words"]
        assert len(mine) == source["passages"]


def test_named_sources_equal_the_report_rows(case: ReportCase) -> None:
    report = report_of(case)
    body = body_of(case, report)
    assert [
        (s["number"], s["source_ref"], s["color"], round(s["coverage"] * TENTHS))
        for s in body["sources"]
    ] == [(n, v.source_id, v.color, v.tenths) for n, v in enumerate(report.sources, start=1)]
    assert not any(s["grouped_as_other"] for s in body["sources"])
    assert round(sum(s["coverage"] for s in body["sources"]) * TENTHS) == report.total_tenths


def test_a_grouped_source_takes_the_other_row(case: ReportCase) -> None:
    """A one-color palette: the larger source keeps it, the other is the 'Nguồn khác' row."""
    one_color = SETTINGS.model_copy(update={"report": ReportSettings(palette=("#ffd54f",))})
    report = report_of(case, one_color)
    body = body_of(case, report, one_color)
    first, grouped = body["sources"]
    assert (first["number"], first["color"], first["grouped_as_other"]) == (1, "#ffd54f", False)
    assert (grouped["number"], grouped["grouped_as_other"]) == (2, True)
    assert grouped["color"] == one_color.report.other_color == report.sources[1].color
    assert round(grouped["coverage"] * TENTHS) == report.sources[1].tenths
    assert errors("CheckResult", body) == []


def test_sources_beyond_the_palette_are_listed_one_by_one(case: ReportCase) -> None:
    """18 sources, 16 colors: rows 1..16, then two entries of row 17 whose shares split the
    row's share and add up to it; order: words desc, then id."""
    n = len(SETTINGS.report.palette)
    eligible = 10_000
    shares = tuple(
        SourceShare(f"src{i:02d}", words, words / eligible, words // 10, 1)
        for i, words in enumerate([400 - 10 * i for i in range(n)] + [37, 37])
    )
    stats = replace(case.result.stats, sources=shares, eligible_words=eligible)
    result = replace(case.result, stats=stats)
    named = [(s.words * TENTHS) // eligible for s in shares[:n]]
    other_tenths = 8  # 74 words of 10 000: 0.74 % -> as the report rounds its row
    rows = [
        SourceView(s.source_id, s.source_id, SETTINGS.report.palette[i], s.words, t, 1)
        for i, (s, t) in enumerate(zip(shares[:n], named, strict=True))
    ]
    rows.append(SourceView("other", "Nguồn khác (2 nguồn)", "#bdbdbd", 74, other_tenths, 0, 2))
    report = replace(report_of(case), sources=tuple(rows), passages=())
    got = result_of(result, report, SETTINGS)["sources"]
    assert [s["number"] for s in got] == [*range(1, n + 1), n + 1, n + 1]
    assert [s["source_ref"] for s in got] == [s.source_id for s in shares]
    tail = got[n:]
    assert all(s["grouped_as_other"] and s["color"] == "#bdbdbd" for s in tail)
    assert [round(s["coverage"] * TENTHS) for s in tail] == largest_remainder(
        [37, 37], eligible, other_tenths
    )
    assert sum(round(s["coverage"] * TENTHS) for s in tail) == other_tenths
    assert [s["sentences"] for s in tail] == [3, 3]


def test_check_pages_are_the_highlighted_pages_not_a_range(case: ReportCase) -> None:
    report = report_of(case)
    first = report.passages[0]
    spread = tuple(Word("x", page, BBox(0, 0, 1, 1)) for page in (2, 3, 4))
    moved = replace(report, passages=(replace(first, words=spread, check_pages=(2, 4)),))
    (got,) = result_of(case.result, moved, SETTINGS)["passages"]
    assert got["check_pages"] == [2, 3, 4]
