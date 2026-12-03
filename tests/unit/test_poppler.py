"""pdftotext -bbox-layout extractor: XHTML parsing, failure handling, poppler check."""

from __future__ import annotations

import json
import subprocess
import unicodedata
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from plagcheck.config import Settings
from plagcheck.engine.extract import plumber, poppler
from plagcheck.engine.models import BBox, ErrorCode, PlagcheckError, Word
from tests.fixtures.make_pdfs import ENCRYPTED_USER_PASSWORD

SETTINGS = Settings(_env_file=None)

# Shape of poppler 25.03 output (head of the latex_style fixture), one word made up per case.
_HEAD = (
    '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" '
    '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">'
    '<html xmlns="http://www.w3.org/1999/xhtml">\n<head>\n<title>t</title>\n'
    '<meta name="Producer" content="ReportLab PDF Library - (opensource)"/>\n'
    "</head>\n<body>\n<doc>\n"
)
_TAIL = "</doc>\n</body>\n</html>\n"


def _word(text: str, x0: float, top: float, x1: float, bottom: float) -> str:
    return f'<word xMin="{x0}" yMin="{top}" xMax="{x1}" yMax="{bottom}">{text}</word>'


def _line(*words: str) -> str:
    return f'<line xMin="0" yMin="0" xMax="1" yMax="1">{"".join(words)}</line>'


def _page(*lines: str, width: float = 595.2756, height: float = 841.8898) -> str:
    block = f'<block xMin="0" yMin="0" xMax="1" yMax="1">{"".join(lines)}</block>'
    return f'<page width="{width}" height="{height}"><flow>{block}</flow></page>\n'


def _xhtml(*pages: str) -> str:
    return _HEAD + "".join(pages) + _TAIL


SAMPLE = _xhtml(
    _page(
        _line(
            _word("TRƯỜNG", 219.3778, 157.303, 279.3468, 175.009),
            _word("ĐẠI", 282.7268, 157.303, 307.6998, 175.009),
        ),
        _line(_word("Kết", 72, 200, 90, 212), _word("quả", 93, 200, 115, 212)),
    ),
    _page(),  # a page without text
)


def test_parse_pages_lines_and_words() -> None:
    pages = poppler.parse_bbox_layout(SAMPLE, SETTINGS)
    assert [p.number for p in pages] == [1, 2]
    first, blank = pages
    assert (first.width, first.height) == (595.2756, 841.8898)
    assert [line.text for line in first.lines] == ["TRƯỜNG ĐẠI", "Kết quả"]
    assert next(first.words) == Word("TRƯỜNG", 1, BBox(219.3778, 157.303, 279.3468, 175.009))
    assert all(w.font is None and w.size is None for w in first.words)
    assert first.image_coverage is None  # not measured on this path
    assert first.chars == len("TRƯỜNGĐẠIKếtquả")
    assert first.near_empty  # 15 characters < near_empty_page_chars
    assert (blank.lines, blank.chars, blank.near_empty) == ((), 0, True)


def test_text_is_taken_as_poppler_wrote_it() -> None:
    # No NFC here: normalize.py does it for both extractors. Escaped XML characters come back.
    nfd = unicodedata.normalize("NFD", "hòa")
    pages = poppler.parse_bbox_layout(
        _xhtml(_page(_line(_word(nfd, 1, 1, 2, 2), _word("A&amp;B", 3, 1, 4, 2)))), SETTINGS
    )
    assert [w.text for w in pages[0].words] == [nfd, "A&B"]


def test_control_characters_from_broken_fonts_do_not_break_parsing() -> None:
    pages = poppler.parse_bbox_layout(
        _xhtml(_page(_line(_word("a\x01b\x1f", 1, 1, 2, 2)))), SETTINGS
    )
    assert [w.text for w in pages[0].words] == ["a�b�"]


def test_boxes_are_clipped_to_the_page_and_empty_words_dropped() -> None:
    xhtml = _xhtml(
        _page(
            _line(_word("out", -3, -2, 130, 50), _word("  ", 5, 5, 6, 6)),
            _line(_word("", 1, 1, 2, 2)),  # nothing left: no line
            width=100,
            height=40,
        )
    )
    (page,) = poppler.parse_bbox_layout(xhtml, SETTINGS)
    assert [line.text for line in page.lines] == ["out"]
    assert next(page.words).bbox == BBox(0, 0, 100, 40)


def test_touching_pieces_of_a_word_are_joined() -> None:
    """-bbox-layout splits a word where the font changes; plain pdftotext does not (9.10)."""
    line = _line(
        _word("Trư", 10, 100, 25, 112),
        _word("ờng", 25, 100, 40, 112),  # gap 0
        _word("hợp", 39, 100, 55, 112),  # overlap 1
        _word("lý", 56, 100, 65, 112),  # gap 1 <= 0.1 x 12
        _word("Đại", 68, 100, 85, 112),  # gap 3: a space
        _word("học", 88, 101, 105, 113),
        _word("x", 70, 100, 75, 112),  # back by more than the height: not one word
    )
    (page,) = poppler.parse_bbox_layout(_xhtml(_page(line)), SETTINGS)
    assert [w.text for w in page.words] == ["Trườnghợplý", "Đại", "học", "x"]
    assert next(page.words).bbox == BBox(10, 100, 65, 112)
    assert page.chars == len("TrườnghợplýĐạihọcx")

    strict = Settings(_env_file=None, extraction={"pdftotext_join_gap": 0})  # type: ignore[arg-type]
    (page,) = poppler.parse_bbox_layout(_xhtml(_page(line)), strict)
    assert [w.text for w in page.words] == ["Trườnghợp", "lý", "Đại", "học", "x"]


def test_join_touching_keeps_lines_without_pieces() -> None:
    words = [Word("a", 1, BBox(0, 0, 5, 10)), Word("b", 1, BBox(8, 0, 12, 10))]
    assert poppler.join_touching(words, 0.1) == words
    assert poppler.join_touching([], 0.1) == []


# ----------------------------------------------------------------------------- running pdftotext

_POPPLER_BANNER = "pdftotext version 25.03.0\nCopyright 2005-2025 The Poppler Developers\n"
_XPDF_BANNER = "pdftotext version 4.04 [www.xpdfreader.com]\nCopyright 1996-2022 Glyph & Cog, LLC\n"


@pytest.fixture(autouse=True)
def _fresh_poppler_check() -> Iterator[None]:
    poppler.require_poppler.cache_clear()
    yield
    poppler.require_poppler.cache_clear()


class FakeRun:
    """Stands in for subprocess.run: answers ``-v`` with a banner, the extraction as told."""

    def __init__(self, *, banner: str | BaseException = _POPPLER_BANNER, **extraction: Any) -> None:
        self.banner = banner
        self.extraction = extraction
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        self.calls.append(cmd)
        if cmd[1:] == ["-v"]:
            if isinstance(self.banner, BaseException):
                raise self.banner
            return subprocess.CompletedProcess(cmd, 0, "", self.banner)  # poppler prints to stderr
        if "raise" in self.extraction:
            raise self.extraction["raise"]
        out = self.extraction.get("out", SAMPLE).encode("utf-8")
        return subprocess.CompletedProcess(cmd, self.extraction.get("rc", 0), out, b"")


def _patch(monkeypatch: pytest.MonkeyPatch, fake: FakeRun) -> FakeRun:
    monkeypatch.setattr(subprocess, "run", fake)  # the module poppler calls
    return fake


def test_extract_runs_bbox_layout_and_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _patch(monkeypatch, FakeRun())
    pages = poppler.extract(Path("doc.pdf"), SETTINGS)
    assert pages is not None and len(pages) == 2
    assert fake.calls[-1] == ["pdftotext", "-bbox-layout", "-enc", "UTF-8", "doc.pdf", "-"]
    poppler.extract(Path("doc.pdf"), SETTINGS, password="pw")
    assert fake.calls[-1][-4:] == ["-upw", "pw", "doc.pdf", "-"]
    assert sum(call[1:] == ["-v"] for call in fake.calls) == 1  # version checked once


@pytest.mark.parametrize(
    ("extraction", "event"),
    [
        ({"raise": subprocess.TimeoutExpired("pdftotext", 120)}, "pdftotext_timeout"),
        ({"rc": 1}, "pdftotext_failed"),
        ({"out": "<html><doc><page"}, "pdftotext_unparsable"),  # truncated
        ({"out": _xhtml('<page width="1"></page>')}, "pdftotext_unparsable"),  # no height
        ({"out": _xhtml('<page width="1" height="x"></page>')}, "pdftotext_unparsable"),
    ],
)
def test_failures_return_none_and_log_no_text(
    monkeypatch: pytest.MonkeyPatch, extraction: dict[str, Any], event: str
) -> None:
    _patch(monkeypatch, FakeRun(**extraction))
    with capture_logs() as logs:
        assert poppler.extract(Path("doc.pdf"), SETTINGS) is None
    assert [entry["event"] for entry in logs] == [event]
    assert "doc.pdf" not in json.dumps(logs, default=str)


@pytest.mark.parametrize(
    ("banner", "reason"),
    [
        (_XPDF_BANNER, "pdftotext_not_poppler"),
        ("", "pdftotext_not_poppler"),
        (FileNotFoundError("pdftotext"), "pdftotext_missing"),
        (subprocess.TimeoutExpired("pdftotext", 30), "pdftotext_missing"),
    ],
)
def test_only_poppler_is_accepted(
    monkeypatch: pytest.MonkeyPatch, banner: Any, reason: str
) -> None:
    _patch(monkeypatch, FakeRun(banner=banner))
    with pytest.raises(PlagcheckError) as caught:
        poppler.extract(Path("doc.pdf"), SETTINGS)
    assert (caught.value.error_code, caught.value.reason) == (ErrorCode.INTERNAL, reason)


def test_require_poppler_returns_the_version_line(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, FakeRun())
    assert poppler.require_poppler("pdftotext") == "pdftotext version 25.03.0"


# ----------------------------------------------------------------------------- in the image


def _key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).replace("ﬁ", "fi").split())


@pytest.mark.docker
@pytest.mark.parametrize("name", ["word_style", "latex_style"])
def test_poppler_agrees_with_pdfplumber(synthetic_pdfs: dict[str, Path], name: str) -> None:
    """Same pages and lines as the drawn truth; boxes agree with pdfplumber within 1 pt on x0,
    x1 and bottom. The top edge differs: pdftotext sizes the box by the font's ascent
    (1.2-1.4 x the font size for Noto), pdfplumber by the font size (DECISIONS.md)."""
    pdf = synthetic_pdfs[name]
    theirs = poppler.extract(pdf, SETTINGS)
    ours = plumber.extract(pdf, SETTINGS)
    assert theirs is not None and len(theirs) == len(ours)
    truth = json.loads(pdf.with_suffix(".truth.json").read_text(encoding="utf-8"))
    extracted = sorted((p.number, _key(line.text)) for p in theirs for line in p.lines)
    assert extracted == sorted((line["page"], _key(line["text"])) for line in truth["lines"])
    compared = 0
    for a, b in zip(ours, theirs, strict=True):
        assert (a.width, a.height) == pytest.approx((b.width, b.height), abs=0.1)
        by_text: dict[str, list[list[Word]]] = defaultdict(lambda: [[], []])
        for side, page in enumerate((a, b)):
            for w in page.words:
                by_text[_key(w.text)][side].append(w)
        for mine, other in by_text.values():
            if len(mine) != 1 or len(other) != 1:
                continue  # the word repeats on the page: no unambiguous pair
            p, q = mine[0], other[0]
            assert abs(p.bbox.x0 - q.bbox.x0) <= 1 and abs(p.bbox.x1 - q.bbox.x1) <= 1
            assert abs(p.bbox.bottom - q.bbox.bottom) <= 1
            assert q.bbox.top <= p.bbox.top + 1  # pdftotext's box contains pdfplumber's
            assert p.size is not None and q.bbox.height <= 1.5 * p.size
            compared += 1
    assert compared >= 100


@pytest.mark.docker
def test_poppler_uses_the_user_password(synthetic_pdfs: dict[str, Path]) -> None:
    pdf = synthetic_pdfs["encrypted"]
    assert poppler.extract(pdf, SETTINGS) is None
    pages = poppler.extract(pdf, SETTINGS, password=ENCRYPTED_USER_PASSWORD)
    assert pages and pages[0].lines


@pytest.mark.docker
def test_poppler_ignores_the_copy_restriction_of_an_owner_password(
    synthetic_pdfs: dict[str, Path],
) -> None:
    pages = poppler.extract(synthetic_pdfs["owner_password"], SETTINGS)
    assert pages and pages[0].lines
