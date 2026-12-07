"""Generate synthetic Vietnamese thesis PDFs with ground truth, for tests and the extraction spike.

Every PDF gets a sidecar ``<name>.truth.json`` listing each drawn line with its page and zone, so
later milestones can measure extraction and zone labelling against known answers. The truth also
holds the verdict of the quality gate (ARCHITECTURE.md §5.2): ``expected_error``,
``expected_reason`` and ``pages_without_text``.

Documents (expected verdict, and reason where the gate gives one):
  word_style      Word-like export: one text run per line, real space characters.       OK
  latex_style     LaTeX-like export: every word placed on its own, no space character.   OK
  figure_heavy    4 of 10 pages are a figure (image over 25-55% of the page) + caption.  OK
  blank_40        4 of 10 pages are empty, between text pages.                           OK
  blank_pages     2 text pages then 8 empty pages (truncated preview)   SCANNED_PDF  no_text_layer
  scanned         Every page is a single raster image, no text layer    SCANNED_PDF  image_pages
  vector_text     Lines of "glyphs" drawn as vector strokes, no text    SCANNED_PDF  no_text_layer
  legacy_tcvn3    Vietnamese typed in a TCVN3 (.VnTime) font: garbage   UNREADABLE_TEXT
  ascii_garbage   Each glyph extracts as a random ASCII letter          UNREADABLE_TEXT
  garbage_english ASCII-garbage body (>= 80% of tokens), English abstract and references
                                                                        UNREADABLE_TEXT
  english         ~85% English text, Vietnamese summary                                  OK
  code_heavy      Vietnamese with ~30% of the tokens in code listings                    OK
  encrypted       Needs a user password                                 ENCRYPTED_PDF
  owner_password  Owner password only (copying forbidden): opens without a password      OK

ReportLab is a dev-only dependency and may only be imported under tests/fixtures/ (DECISIONS.md).

Usage: python tests/fixtures/make_pdfs.py [OUT_DIR]   (default: tests/fixtures/out)
"""

from __future__ import annotations

import argparse
import io
import json
import random
import re
import string
import struct
import unicodedata
import zlib
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

import structlog
from reportlab.lib.pagesizes import A4
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

log = structlog.get_logger()

DEFAULT_OUT = Path(__file__).resolve().parent / "out"
ENCRYPTED_USER_PASSWORD = "fixture-user"

Zone = Literal[
    "cover",
    "toc",
    "list_of_figures",
    "header_footer",
    "caption",
    "body",
    "references",
    "appendix",
    "code",
]
Style = Literal["word", "latex"]
Align = Literal["left", "center", "right"]

# ----------------------------------------------------------------------------- fonts

FONT_CANDIDATES: dict[str, tuple[str, ...]] = {
    # Noto inside the project image, Times New Roman / Courier New on a Windows host.
    "Serif": (
        "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
        "C:/Windows/Fonts/times.ttf",
    ),
    "Serif-Bold": (
        "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
        "C:/Windows/Fonts/timesbd.ttf",
    ),
    "Mono": (
        "/usr/share/fonts/truetype/noto/NotoMono-Regular.ttf",
        "C:/Windows/Fonts/cour.ttf",
    ),
}


def register_fonts() -> dict[str, str]:
    """Register the first available Vietnamese-capable TTF for each role; return the paths."""
    chosen: dict[str, str] = {}
    for role, candidates in FONT_CANDIDATES.items():
        path = next((p for p in candidates if Path(p).is_file()), None)
        if path is None:
            raise FileNotFoundError(f"no font for {role}; tried {', '.join(candidates)}")
        if role not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(role, path))
        chosen[role] = path
    return chosen


# ----------------------------------------------------------------------------- content model


@dataclass(frozen=True, slots=True)
class Para:
    """A paragraph wrapped automatically to the text width."""

    text: str
    zone: Zone = "body"
    variant: str | None = None  # "nfd": drawn in Unicode NFD form


@dataclass(frozen=True, slots=True)
class Lines:
    """Pre-broken lines, e.g. to force a hyphenated line break."""

    lines: tuple[str, ...]
    zone: Zone = "body"
    variant: str | None = None


@dataclass(frozen=True, slots=True)
class Heading:
    text: str
    zone: Zone = "body"
    centered: bool = False
    variant: str | None = None


@dataclass(frozen=True, slots=True)
class Caption:
    text: str


@dataclass(frozen=True, slots=True)
class Code:
    lines: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Leader:
    """A table-of-contents style entry: title, dot leaders, page number at the right margin."""

    title: str
    page_no: int
    zone: Zone


@dataclass(frozen=True, slots=True)
class PageBreak:
    pass


Block = Para | Lines | Heading | Caption | Code | Leader | PageBreak


@dataclass(slots=True)
class TruthLine:
    page: int
    zone: Zone
    text: str
    variant: str | None = None


@dataclass(slots=True)
class Truth:
    name: str
    style: Style | None
    expected_error: str | None
    fonts: dict[str, str]
    page_count: int = 0
    lines: list[TruthLine] = field(default_factory=list)
    hyphenated_words: list[str] = field(default_factory=list)
    password: str | None = None  # user password of an encrypted fixture
    notes: str = ""
    expected_reason: str | None = None  # PlagcheckError.reason of the quality gate
    pages_without_text: int | None = None  # near-empty pages, when the gate gets that far
    garbage_pages: list[int] = field(default_factory=list)  # pages a per-page gate must drop

    def write(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=1), encoding="utf-8")


# ----------------------------------------------------------------------------- thesis text

HEADER_TEXT = "Đồ án tốt nghiệp \u2013 Xây dựng hệ thống quản lý thư viện"

COVER: tuple[str, ...] = (
    "TRƯỜNG ĐẠI HỌC MẪU",
    "KHOA CÔNG NGHỆ THÔNG TIN",
    "ĐỒ ÁN TỐT NGHIỆP",
    "XÂY DỰNG HỆ THỐNG QUẢN LÝ THƯ VIỆN",
    "Sinh viên thực hiện: Nguyễn Văn An",
    "Giảng viên hướng dẫn: ThS. Lê Thị Hoa",
    "TP. Hồ Chí Minh, 2026",
)

FRONT_MATTER: tuple[Block, ...] = (
    Heading("LỜI CẢM ƠN", centered=True),
    Para(
        "Em xin chân thành cảm ơn quý thầy cô trong khoa Công nghệ thông tin đã tận tình truyền "
        "đạt kiến thức trong suốt thời gian học tập tại trường. Đặc biệt, em xin gửi lời cảm ơn "
        "sâu sắc đến cô Lê Thị Hoa đã hướng dẫn em hoàn thành đồ án này."
    ),
    PageBreak(),
    Heading("MỤC LỤC", zone="toc", centered=True),
    Leader("LỜI CẢM ƠN", 2, "toc"),
    Leader("CHƯƠNG 1. TỔNG QUAN ĐỀ TÀI", 5, "toc"),
    Leader("1.1 Lý do chọn đề tài", 5, "toc"),
    Leader("1.2 Mục tiêu đề tài", 5, "toc"),
    Leader("CHƯƠNG 2. PHÂN TÍCH VÀ THIẾT KẾ HỆ THỐNG", 6, "toc"),
    Leader("2.1 Xác định tác nhân", 6, "toc"),
    Leader("2.2 Thiết kế cơ sở dữ liệu", 6, "toc"),
    Leader("CHƯƠNG 3. KẾT QUẢ THỰC NGHIỆM", 7, "toc"),
    Leader("TÀI LIỆU THAM KHẢO", 8, "toc"),
    Leader("PHỤ LỤC", 9, "toc"),
    PageBreak(),
    Heading("DANH MỤC HÌNH", zone="list_of_figures", centered=True),
    Leader("Hình 2.1: Sơ đồ use case tổng quát của hệ thống", 6, "list_of_figures"),
    Leader("Hình 2.2: Lớp Book trong mô hình dữ liệu", 7, "list_of_figures"),
    PageBreak(),
)

CHAPTER_1: tuple[Block, ...] = (
    Heading("CHƯƠNG 1. TỔNG QUAN ĐỀ TÀI"),
    Heading("1.1 Lý do chọn đề tài"),
    Para(
        "Trong những năm gần đây, nhu cầu tra cứu và mượn sách tại các thư viện trường học ngày "
        "càng tăng. Việc quản lý thủ công bằng sổ sách khiến thủ thư mất nhiều thời gian để tìm "
        "kiếm thông tin, đồng thời dễ xảy ra sai sót khi cập nhật số lượng sách tồn kho. Vì vậy, "
        "nhóm quyết định xây dựng một hệ thống quản lý thư viện trên nền tảng web nhằm hỗ trợ "
        "công việc hằng ngày của thủ thư và độc giả."
    ),
    Para(
        "Hệ thống hướng tới sự hoà hợp giữa giao diện thân thiện và hiệu năng ổn định, giúp người "
        "dùng ở mọi lứa tuổi đều có thể thao tác dễ dàng. Bên cạnh đó, dữ liệu được sao lưu định "
        "kỳ để bảo đảm an toàn khi có sự cố về điện hoặc thiết bị."
    ),
    Heading("1.2 Mục tiêu đề tài"),
    Para(
        "Mục tiêu chính của đề tài là xây dựng một ứng dụng cho phép quản lý sách, quản lý độc "
        "giả, lập phiếu mượn và phiếu trả, đồng thời thống kê tình hình mượn trả theo tháng. Ứng "
        "dụng được phát triển bằng ASP.NET Core kết hợp với SQL Server và Entity Framework Core. "
        "Ngoài ra, hệ thống đọc \ufb01le cấu hình để thay đổi số ngày mượn tối đa mà không cần "
        "biên dịch lại chương trình."
    ),
    Lines(
        (
            "Dữ liệu được lưu trong một cơ sở dữ liệu quan hệ (rela-",
            "tional database) gồm các bảng sách, độc giả và phiếu mượn.",
        ),
        variant="hyphen",
    ),
)

CHAPTER_2: tuple[Block, ...] = (
    Heading("CHƯƠNG 2. PHÂN TÍCH VÀ THIẾT KẾ HỆ THỐNG"),
    Heading("2.1 Xác định tác nhân"),
    Para(
        "Hệ thống có ba tác nhân chính gồm quản trị viên, thủ thư và độc giả. Quản trị viên chịu "
        "trách nhiệm phân quyền và cấu hình các tham số của hệ thống. Thủ thư thực hiện nghiệp vụ "
        "nhập sách, lập phiếu mượn và xử lý trả sách quá hạn. Độc giả có thể tra cứu sách, đặt "
        "trước sách và xem lịch sử mượn của mình."
    ),
    Caption("Bảng 2.1: Danh sách tác nhân của hệ thống"),
    Para(
        "Quy trình mượn sách bắt đầu khi độc giả xuất trình thẻ thư viện còn hiệu lực. Thủ thư "
        "kiểm tra tình trạng của sách, sau đó ghi nhận thông tin vào phiếu mượn và cập nhật số "
        "lượng sách còn lại trong kho. Khi độc giả trả sách, hệ thống tự động tính số ngày trễ "
        "hạn và mức phạt tương ứng."
    ),
    Caption("Hình 2.1: Sơ đồ use case tổng quát của hệ thống"),
    Heading("2.2 Thiết kế cơ sở dữ liệu"),
    Para(
        "Cơ sở dữ liệu được chuẩn hóa đến dạng chuẩn ba nhằm hạn chế dư thừa dữ liệu. Mỗi cuốn "
        "sách có mã định danh duy nhất, tên sách, tác giả, nhà xuất bản và năm xuất bản. Bảng độc "
        "giả lưu họ tên, ngày sinh, địa chỉ và ngày hết hạn của thẻ."
    ),
    Code(
        (
            "public class Book",
            "{",
            "    public int Id { get; set; }",
            "    public string Title { get; set; }",
            "}",
        )
    ),
    Caption("Hình 2.2: Lớp Book trong mô hình dữ liệu"),
)

CHAPTER_3: tuple[Block, ...] = (
    Heading("CHƯƠNG 3. KẾT QUẢ THỰC NGHIỆM"),
    Para(
        "Hệ thống được triển khai thử nghiệm tại thư viện của khoa trong vòng hai tháng. Kết quả "
        "cho thấy thời gian lập một phiếu mượn giảm từ khoảng năm phút xuống còn dưới một phút. "
        "Thủ thư đánh giá giao diện dễ sử dụng và các báo cáo thống kê giúp ích cho việc lập kế "
        "hoạch bổ sung sách."
    ),
    Para(
        "Thư viện của khoa nằm trong khuôn viên Viện Thuỷ lợi nên lượng độc giả đến từ nhiều đơn "
        "vị khác nhau. Ngoài ra, hệ thống còn được giới thiệu cho thư viện của Trung tâm Thủy văn "
        "để đánh giá khả năng mở rộng."
    ),
    Para(
        "Hướng phát triển tiếp theo là tích hợp chức năng gợi ý sách dựa trên lịch sử mượn của độc "
        "giả và hỗ trợ đọc mã vạch trên thiết bị di động.",
        variant="nfd",
    ),
)

BACK_MATTER: tuple[Block, ...] = (
    Heading("TÀI LIỆU THAM KHẢO", zone="references", centered=True),
    Para(
        "[1] Nguyễn Văn Bình (2020), Giáo trình Cơ sở dữ liệu, Nhà xuất bản Giáo dục.",
        zone="references",
    ),
    Para(
        "[2] Trần Thị Cúc (2021), Phân tích và thiết kế hệ thống thông tin, Nhà xuất bản Khoa "
        "học và Kỹ thuật.",
        zone="references",
    ),
    Para("[3] Microsoft (2024), ASP.NET Core documentation.", zone="references"),
    PageBreak(),
    Heading("PHỤ LỤC", zone="appendix", centered=True),
    Heading("Phụ lục A. Hướng dẫn cài đặt", zone="appendix"),
    Para(
        "Để cài đặt hệ thống, người dùng cần cài đặt .NET 8 SDK và SQL Server 2022. Sau đó, chạy "
        "lệnh cập nhật cơ sở dữ liệu và khởi động ứng dụng bằng lệnh dotnet run.",
        zone="appendix",
    ),
)

THESIS: tuple[Block, ...] = (
    *FRONT_MATTER,
    *CHAPTER_1,
    PageBreak(),
    *CHAPTER_2,
    PageBreak(),
    *CHAPTER_3,
    PageBreak(),
    *BACK_MATTER,
)

# ----------------------------------------------------------------------------- layout

PAGE_W, PAGE_H = A4
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = 85.0, 57.0, 70.0, 70.0
TEXT_W = PAGE_W - MARGIN_L - MARGIN_R
BODY_SIZE, LEADING = 13.0, 19.5
HEADER_SIZE = 10.0
WORD_RE = re.compile(r"\S+")


class Writer:
    """Draws blocks onto a canvas and records every drawn line as ground truth."""

    def __init__(self, canvas: Canvas, style: Style, truth: Truth, *, decorate: bool) -> None:
        self.c = canvas
        self.style = style
        self.truth = truth
        self.decorate = decorate  # running header + page number on pages after the cover
        self.page = 1
        self.y = PAGE_H - MARGIN_T
        self.page_has_content = False

    # -- primitives

    def _record(self, zone: Zone, text: str, variant: str | None = None) -> None:
        self.truth.lines.append(TruthLine(self.page, zone, text, variant))

    def draw(
        self, x: float, y: float, text: str, font: str, size: float, align: Align = "left"
    ) -> None:
        """Draw one line. Word style: a single run with spaces. LaTeX style: one run per word,
        positioned where the word would be, so the PDF holds no space character at all."""
        width = pdfmetrics.stringWidth(text, font, size)
        start = {"left": x, "center": x - width / 2, "right": x - width}[align]
        self.c.setFont(font, size)
        if self.style == "word":
            self.c.drawString(start, y, text)
            return
        for m in WORD_RE.finditer(text):
            offset = pdfmetrics.stringWidth(text[: m.start()], font, size)
            self.c.drawString(start + offset, y, m[0])

    def _new_line(self, needed: float = LEADING) -> None:
        if self.y - needed < MARGIN_B:
            self.break_page()
        self.y -= needed
        self.page_has_content = True

    def _decorate_page(self) -> None:
        if not self.decorate or self.page == 1:
            return
        self.draw(MARGIN_L, PAGE_H - 40, HEADER_TEXT, "Serif", HEADER_SIZE)
        self._record("header_footer", HEADER_TEXT)
        self.draw(PAGE_W / 2, 35, str(self.page), "Serif", HEADER_SIZE, "center")
        self._record("header_footer", str(self.page))

    def break_page(self) -> None:
        self._decorate_page()
        self.c.showPage()
        self.page += 1
        self.y = PAGE_H - MARGIN_T
        self.page_has_content = False

    def finish(self) -> int:
        """Close the current page and the file; return the page count."""
        self._decorate_page()
        self.c.showPage()
        self.c.save()
        return self.page

    # -- blocks

    @staticmethod
    def wrap(text: str, font: str, size: float, width: float = TEXT_W) -> list[str]:
        lines: list[str] = []
        current = ""
        for word in text.split():
            candidate = f"{current} {word}" if current else word
            if current and pdfmetrics.stringWidth(candidate, font, size) > width:
                lines.append(current)
                current = word
            else:
                current = candidate
        if current:
            lines.append(current)
        return lines

    def text_line(self, text: str, zone: Zone, variant: str | None = None) -> None:
        self._new_line()
        self.draw(MARGIN_L, self.y, text, "Serif", BODY_SIZE)
        self._record(zone, text, variant)

    def block(self, b: Block) -> None:
        match b:
            case PageBreak():
                if self.page_has_content:
                    self.break_page()
            case Heading(text, zone, centered, variant):
                self._new_line(LEADING * 1.5)
                if centered:
                    self.draw(PAGE_W / 2, self.y, text, "Serif-Bold", BODY_SIZE + 1, "center")
                else:
                    self.draw(MARGIN_L, self.y, text, "Serif-Bold", BODY_SIZE)
                self._record(zone, text, variant)
            case Para(text, zone, variant):
                drawn = unicodedata.normalize("NFD", text) if variant == "nfd" else text
                for line in self.wrap(drawn, "Serif", BODY_SIZE):
                    self.text_line(line, zone, variant)
            case Lines(lines, zone, variant):
                for line in lines:
                    self.text_line(line, zone, variant)
            case Caption(text):
                self._new_line()
                self.draw(PAGE_W / 2, self.y, text, "Serif", BODY_SIZE - 1, "center")
                self._record("caption", text)
            case Code(lines):
                for line in lines:
                    self._new_line(LEADING * 0.85)
                    self.draw(MARGIN_L + 20, self.y, line, "Mono", BODY_SIZE - 2)
                    self._record("code", line)
            case Leader(title, page_no, zone):
                self._new_line()
                number = str(page_no)
                start = MARGIN_L + pdfmetrics.stringWidth(title + " ", "Serif", BODY_SIZE)
                end = PAGE_W - MARGIN_R - pdfmetrics.stringWidth(" " + number, "Serif", BODY_SIZE)
                dot_w = pdfmetrics.stringWidth(". ", "Serif", BODY_SIZE)
                n_dots = max(int((end - start) / dot_w), 3)
                dots = " ".join(["."] * n_dots)
                self.draw(MARGIN_L, self.y, title, "Serif", BODY_SIZE)
                self.draw(start, self.y, dots, "Serif", BODY_SIZE)
                self.draw(PAGE_W - MARGIN_R, self.y, number, "Serif", BODY_SIZE, "right")
                self._record(zone, f"{title} {dots} {number}")

    def figure(self, caption: str, coverage: float) -> None:
        """A figure page: an image over ``coverage`` of the page area, a short caption below."""
        height = coverage * PAGE_W * PAGE_H / TEXT_W
        bottom = PAGE_H - MARGIN_T - height
        image = ImageReader(io.BytesIO(_gray_png(300, 200)))
        self.c.drawImage(image, MARGIN_L, bottom, width=TEXT_W, height=height)
        self.y = bottom - LEADING
        self.draw(PAGE_W / 2, self.y, caption, "Serif", BODY_SIZE - 1, "center")
        self._record("caption", caption)
        self.page_has_content = True

    def cover(self) -> None:
        self.y = PAGE_H - 140
        for i, text in enumerate(COVER):
            self.y -= LEADING * (4 if i in (2, 4) else 1.6)
            font = "Serif-Bold" if i < 4 else "Serif"
            self.draw(PAGE_W / 2, self.y, text, font, BODY_SIZE + (3 if i == 3 else 0), "center")
            self._record("cover", text)
        self.page_has_content = True


# ----------------------------------------------------------------------------- documents

Builder = Callable[[Path, dict[str, str]], Truth]


def _canvas(path: Path, encrypt: StandardEncryption | None = None) -> Canvas:
    c = Canvas(str(path), pagesize=A4, invariant=1, encrypt=encrypt)
    c.setCreator("plagcheck tests/fixtures/make_pdfs.py")
    c.setTitle(path.stem)
    return c


def _thesis(style: Style) -> Builder:
    def build(path: Path, fonts: dict[str, str]) -> Truth:
        truth = Truth(
            path.stem, style, None, fonts, hyphenated_words=["relational"], pages_without_text=0
        )
        w = Writer(_canvas(path), style, truth, decorate=True)
        w.cover()
        w.break_page()
        for block in THESIS:
            w.block(block)
        truth.page_count = w.finish()
        return truth

    return build


def _gray_png(width: int, height: int) -> bytes:
    """A small grayscale gradient PNG built with the standard library only."""
    rows = b"".join(
        b"\x00" + bytes(((x * 7 + y * 3) % 200) + 30 for x in range(width)) for y in range(height)
    )

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def build_scanned(path: Path, fonts: dict[str, str]) -> Truth:
    image = ImageReader(io.BytesIO(_gray_png(300, 420)))
    c = _canvas(path)
    pages = 3
    for _ in range(pages):
        c.drawImage(image, 30, 30, width=PAGE_W - 60, height=PAGE_H - 60)
        c.showPage()
    c.save()
    return Truth(
        path.stem,
        None,
        "SCANNED_PDF",
        fonts,
        pages,
        notes="image-only pages",
        expected_reason="image_pages",
        pages_without_text=pages,
    )


def build_blank_pages(path: Path, fonts: dict[str, str]) -> Truth:
    truth = Truth(
        path.stem,
        "word",
        "SCANNED_PDF",
        fonts,
        notes="2 text pages + 8 empty pages, like a truncated web preview printed to PDF",
        expected_reason="no_text_layer",
        pages_without_text=8,
    )
    w = Writer(_canvas(path), "word", truth, decorate=False)
    for block in CHAPTER_1:
        w.block(block)
    w.break_page()
    for block in CHAPTER_3:
        w.block(block)
    for _ in range(8):
        w.break_page()
    truth.page_count = w.finish()
    return truth


def build_encrypted(path: Path, fonts: dict[str, str]) -> Truth:
    enc = StandardEncryption(ENCRYPTED_USER_PASSWORD, ownerPassword="fixture-owner", strength=128)
    truth = Truth(
        path.stem,
        "word",
        "ENCRYPTED_PDF",
        fonts,
        password=ENCRYPTED_USER_PASSWORD,
        notes="user password required",
        expected_reason="password_required",
    )
    w = Writer(_canvas(path, enc), "word", truth, decorate=False)
    for block in CHAPTER_1:
        w.block(block)
    truth.page_count = w.finish()
    return truth


# TCVN3 (ABC) code points of the Vietnamese lowercase letters, in the order of TCVN3_LETTERS.
# A PDF typed with a .VnTime font extracts as these Latin-1 characters: "Hà Nội" -> "H\xb5 N\xe9i".
TCVN3_LETTERS = "àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
TCVN3_CODES = bytes.fromhex(
    "B5B8B6B7B9 A8BBBEBCBDC6 A9C7CAC8C9CB AE CCD0CECFD1 AAD2D5D3D4D6 D7DDD8DCDE"
    " DFE3E1E2E4 ABE5E8E6E7E9 ACEAEDEBECEE EFF3F1F2F4 ADF5F8F6F7F9 FAFDFBFCFE"
).decode("latin-1")
TCVN3 = dict(zip(TCVN3_LETTERS, TCVN3_CODES, strict=True))


def to_tcvn3(text: str) -> str:
    return "".join(TCVN3.get(ch, ch) for ch in unicodedata.normalize("NFC", text))


def build_legacy_tcvn3(path: Path, fonts: dict[str, str]) -> Truth:
    truth = Truth(
        path.stem,
        "word",
        "UNREADABLE_TEXT",
        fonts,
        notes="text drawn as TCVN3 byte values; truth lines hold the garbled text",
        expected_reason="low_syllable_ratio",
        pages_without_text=0,
    )
    w = Writer(_canvas(path), "word", truth, decorate=False)
    for block in (*CHAPTER_1, *CHAPTER_2, *CHAPTER_3):
        if isinstance(block, Para):
            w.block(Para(to_tcvn3(block.text)))
    truth.page_count = w.finish()
    return truth


# ----------------------------------------------------------------------------- M1 gate fixtures

# Seed of the random strokes of vector_text and of the broken-font map of ascii_garbage.
GARBAGE_SEED = 7

CHAPTER_PARAS: tuple[Para, ...] = tuple(
    b for b in (*CHAPTER_1, *CHAPTER_2, *CHAPTER_3) if isinstance(b, Para)
)
PARAS_PER_TEXT_PAGE = (2, 2, 2, 1, 1, 1)  # the 9 chapter paragraphs over 6 text pages

FIGURES: tuple[tuple[str, float], ...] = (  # caption (< 50 characters), image share of the page
    ("Hình 1.1: Giao diện trang chủ", 0.25),
    ("Hình 2.1: Sơ đồ use case tổng quát", 0.40),
    ("Hình 2.2: Sơ đồ lớp của hệ thống", 0.55),
    ("Hình 3.1: Biểu đồ lượt mượn theo tháng", 0.35),
)


def _paged(path: Path, truth: Truth, layout: str) -> Truth:
    """One page per letter of ``layout``: T = chapter paragraphs, F = figure page, B = blank."""
    w = Writer(_canvas(path), "word", truth, decorate=False)
    paras = iter(CHAPTER_PARAS)
    counts = iter(PARAS_PER_TEXT_PAGE)
    figures = iter(FIGURES)
    for i, kind in enumerate(layout):
        if i:
            w.break_page()
        if kind == "T":
            for _ in range(next(counts)):
                w.block(next(paras))
        elif kind == "F":
            w.figure(*next(figures))
    truth.page_count = w.finish()
    return truth


def build_figure_heavy(path: Path, fonts: dict[str, str]) -> Truth:
    truth = Truth(
        path.stem,
        "word",
        None,
        fonts,
        pages_without_text=4,
        notes="4 figure pages (image 25-55% of the page, caption only) out of 10",
    )
    return _paged(path, truth, "TFTFTFTFTT")


def build_blank_40(path: Path, fonts: dict[str, str]) -> Truth:
    truth = Truth(
        path.stem,
        "word",
        None,
        fonts,
        pages_without_text=4,
        notes="4 empty pages out of 10, between text pages",
    )
    return _paged(path, truth, "TBTBTBTBTT")


def build_vector_text(path: Path, fonts: dict[str, str]) -> Truth:
    """Text converted to outlines: every "glyph" is a few strokes, no text layer, no image."""
    rng = random.Random(GARBAGE_SEED)
    c = _canvas(path)
    pages = 3
    c.setLineWidth(0.7)
    for _ in range(pages):
        y = PAGE_H - MARGIN_T
        while y > MARGIN_B:
            x = MARGIN_L
            while x < PAGE_W - MARGIN_R - 40:
                for _letter in range(rng.randint(2, 7)):
                    c.line(x, y, x, y + 8)
                    c.line(x, y, x + 5, y + rng.choice((0, 4, 8)))
                    x += 6.5
                x += 5
            y -= LEADING
        c.showPage()
    c.save()
    return Truth(
        path.stem,
        None,
        "SCANNED_PDF",
        fonts,
        pages,
        expected_reason="no_text_layer",
        pages_without_text=pages,
        notes="glyphs drawn as vector strokes: no characters, no images",
    )


def glyph_garbage(texts: Sequence[str], seed: int = GARBAGE_SEED) -> Callable[[str], str]:
    """A broken font whose every glyph extracts as a random ASCII letter: a seeded map of each
    character of ``texts`` (lowercased). Findings 9.5: the hardest case for the readability rule,
    because some garbage spells valid unaccented syllables by chance."""
    rng = random.Random(seed)
    alphabet = sorted({c for t in texts for c in unicodedata.normalize("NFC", t.lower())})
    to_letter = {c: rng.choice(string.ascii_letters) for c in alphabet if not c.isspace()}

    def garble(text: str) -> str:
        return "".join(to_letter.get(c, c) for c in unicodedata.normalize("NFC", text.lower()))

    return garble


def _garbled_chapters(garble: Callable[[str], str]) -> list[Block]:
    blocks: list[Block] = []
    for b in (*CHAPTER_1, *CHAPTER_2, *CHAPTER_3):
        if isinstance(b, Heading):
            blocks.append(Heading(garble(b.text), variant="garbage"))
        elif isinstance(b, Para):
            blocks.append(Para(garble(b.text), variant="garbage"))
    return blocks


def _chapter_texts() -> list[str]:
    return [b.text for b in (*CHAPTER_1, *CHAPTER_2, *CHAPTER_3) if isinstance(b, Heading | Para)]


def _write(
    path: Path, truth: Truth, blocks: Sequence[Block], encrypt: StandardEncryption | None = None
) -> Truth:
    w = Writer(_canvas(path, encrypt), "word", truth, decorate=False)
    for block in blocks:
        w.block(block)
    truth.page_count = w.finish()
    return truth


def build_ascii_garbage(path: Path, fonts: dict[str, str]) -> Truth:
    truth = Truth(
        path.stem,
        "word",
        "UNREADABLE_TEXT",
        fonts,
        expected_reason="not_vietnamese_or_english",
        pages_without_text=0,
        notes="chapters 1-3 through a glyph -> random ASCII letter map; truth holds the garbage",
    )
    return _write(path, truth, _garbled_chapters(glyph_garbage(_chapter_texts())))


# Seed of the glyph -> printable map of mixed_garbage (its own map: not eval/ascii_garbage.py).
PRINTABLE_SEED = 11
_PRINTABLE = string.ascii_letters + string.digits + string.punctuation


def glyph_printable(texts: Sequence[str], seed: int = PRINTABLE_SEED) -> Callable[[str], str]:
    """A broken font whose every glyph extracts as a random printable ASCII character (letter,
    digit or punctuation): the second case that slips through the whole-document gate (9.8)."""
    rng = random.Random(seed)
    alphabet = sorted({c for t in texts for c in unicodedata.normalize("NFC", t.lower())})
    to_printable = {c: rng.choice(_PRINTABLE) for c in alphabet if not c.isspace()}

    def garble(text: str) -> str:
        return "".join(to_printable.get(c, c) for c in unicodedata.normalize("NFC", text.lower()))

    return garble


# One page per letter: T = chapter paragraphs (as _paged), L = one paragraph through the letter
# map, P = one paragraph through the printable map. Good pages hold most of the tokens, so the
# whole-document gate passes and only a per-page gate can drop the garbage.
MIXED_GARBAGE_LAYOUT = "TLTTPTLTPT"


def build_mixed_garbage(path: Path, fonts: dict[str, str]) -> Truth:
    truth = Truth(
        path.stem,
        "word",
        None,
        fonts,
        pages_without_text=0,
        notes="good chapter pages between garbage pages (glyph -> ASCII letter, -> printable)",
    )
    texts = _chapter_texts()
    maps = {
        "L": ("garbage", glyph_garbage(texts)),
        "P": ("garbage_printable", glyph_printable(texts)),
    }
    w = Writer(_canvas(path), "word", truth, decorate=False)
    paras = iter(CHAPTER_PARAS)
    counts = iter(PARAS_PER_TEXT_PAGE)
    garbled = iter(CHAPTER_PARAS[::-1])  # other paragraphs than the good page next to it
    for i, kind in enumerate(MIXED_GARBAGE_LAYOUT):
        if i:
            w.break_page()
        if kind == "T":
            for _ in range(next(counts)):
                w.block(next(paras))
        else:
            variant, garble = maps[kind]
            w.block(Para(garble(next(garbled).text), variant=variant))
            truth.garbage_pages.append(w.page)
    truth.page_count = w.finish()
    return truth


ENGLISH_ABSTRACT = (
    "This thesis presents a web application for managing the library of a university faculty. "
    "The system stores books, readers and loans in a relational database and is built with "
    "ASP.NET Core and SQL Server. Librarians can register new books, issue and return loans and "
    "produce monthly reports, while readers can search the catalogue and reserve a book from "
    "their phone. A trial of two months in the library of the faculty shows that the time "
    "needed to issue a loan fell from about five minutes to less than one minute."
)
ENGLISH_REFERENCES = (
    "[1] Elmasri, R. and Navathe, S. B. (2016), Fundamentals of Database Systems, Pearson.",
    "[2] Fowler, M. (2002), Patterns of Enterprise Application Architecture, Addison-Wesley.",
    "[3] Sommerville, I. (2015), Software Engineering, 10th edition, Pearson.",
    "[4] Microsoft (2024), ASP.NET Core documentation.",
)


def build_garbage_english(path: Path, fonts: dict[str, str]) -> Truth:
    """Q1, point 4: a garbage body must fail even with real English around it."""
    truth = Truth(
        path.stem,
        "word",
        "UNREADABLE_TEXT",
        fonts,
        expected_reason="not_vietnamese_or_english",
        pages_without_text=0,
        notes="English abstract and references around a glyph-garbage body (>= 80% of tokens)",
    )
    blocks: list[Block] = [
        Heading("ABSTRACT", centered=True, variant="english"),
        Para(ENGLISH_ABSTRACT, variant="english"),
        PageBreak(),
        *_garbled_chapters(glyph_garbage(_chapter_texts())),
        PageBreak(),
        Heading("REFERENCES", zone="references", centered=True, variant="english"),
        *(Para(ref, zone="references", variant="english") for ref in ENGLISH_REFERENCES),
    ]
    return _write(path, truth, blocks)


ENGLISH_BODY: tuple[Block, ...] = (
    Heading("CHAPTER 1. INTRODUCTION", variant="english"),
    Para(
        "Libraries in small faculties are often run with paper registers and spreadsheets. A "
        "librarian who wants to know whether a book is on the shelf has to look through several "
        "notebooks, and the number of copies in stock is rarely up to date. This project replaces "
        "these registers with a single web application that is used by the librarians at the "
        "desk and by the readers at home.",
        variant="english",
    ),
    Para(
        "The application is written in C# with ASP.NET Core, and its data is kept in SQL Server. "
        "Entity Framework Core maps the tables to classes, so that most of the code works with "
        "objects rather than with queries. The interface is a set of server pages that also "
        "work on a phone, which matters because many readers do not own a computer.",
        variant="english",
    ),
    Heading("CHAPTER 2. ANALYSIS AND DESIGN", variant="english"),
    Para(
        "There are three kinds of users. The administrator manages accounts and the settings of "
        "the system, such as the longest loan and the fine for each day of delay. The librarian "
        "registers books, issues loans and records returns. The reader searches the catalogue, "
        "reserves a book and can see the history of his or her own loans.",
        variant="english",
    ),
    Para(
        "A loan starts when the reader shows a valid card at the desk. The librarian checks the "
        "state of the book, fills in the loan and the system lowers the number of copies left. "
        "When the book comes back, the system computes the days of delay and the fine, if any, "
        "and the copy becomes available again for the next reader in the queue.",
        variant="english",
    ),
    Para(
        "The database is in third normal form to avoid storing the same fact twice. Each book "
        "has a unique code, a title, its authors, a publisher and a year. Each reader has a name, "
        "a date of birth, an address and the date on which the card expires.",
        variant="english",
    ),
    Heading("CHAPTER 3. RESULTS", variant="english"),
    Para(
        "The system was used in the library of the faculty for two months. Issuing a loan took "
        "less than one minute instead of about five, and the librarians found the monthly "
        "reports useful when they planned which books to buy. The next step is to suggest books "
        "to readers from their past loans and to read barcodes with the camera of a phone.",
        variant="english",
    ),
)
VIETNAMESE_SUMMARY: tuple[Block, ...] = (
    Heading("TÓM TẮT", centered=True),
    Para(
        "Đồ án xây dựng hệ thống quản lý thư viện cho khoa trên nền tảng web. Hệ thống giúp thủ "
        "thư quản lý sách, lập phiếu mượn và phiếu trả, đồng thời giúp độc giả tra cứu và đặt "
        "trước sách. Kết quả thử nghiệm cho thấy thời gian lập phiếu mượn giảm rõ rệt."
    ),
    PageBreak(),
)


def build_english(path: Path, fonts: dict[str, str]) -> Truth:
    truth = Truth(
        path.stem,
        "word",
        None,
        fonts,
        pages_without_text=0,
        notes="~85% English text (variant english) after a Vietnamese summary",
    )
    return _write(path, truth, [*VIETNAMESE_SUMMARY, *ENGLISH_BODY])


CODE_LISTINGS: tuple[Code, ...] = (
    Code(
        (
            "public class LoanService",
            "{",
            "    private readonly LibraryContext _context;",
            "    public LoanService(LibraryContext context) => _context = context;",
            "    public async Task<Loan> CreateAsync(int readerId, int bookId)",
            "    {",
            "        var book = await _context.Books.FindAsync(bookId);",
            "        if (book == null || book.Copies <= 0) return null;",
            "        book.Copies -= 1;",
            "        var loan = new Loan { ReaderId = readerId, BookId = bookId };",
            "        _context.Loans.Add(loan);",
            "        await _context.SaveChangesAsync();",
            "        return loan;",
            "    }",
            "}",
        )
    ),
    Code(
        (
            "SELECT b.Title, COUNT(l.Id) AS Loans",
            "FROM Books b JOIN Loans l ON l.BookId = b.Id",
            "WHERE l.CreatedAt >= @from AND l.CreatedAt < @to",
            "GROUP BY b.Title ORDER BY Loans DESC;",
        )
    ),
    Code(
        (
            "public decimal Fine(Loan loan, DateTime returnedAt)",
            "{",
            "    var late = (returnedAt - loan.DueAt).Days;",
            "    return late > 0 ? late * _settings.FinePerDay : 0m;",
            "}",
        )
    ),
)


def build_code_heavy(path: Path, fonts: dict[str, str]) -> Truth:
    """Q1: code listings must not make a readable Vietnamese thesis fail the gate."""
    truth = Truth(
        path.stem,
        "word",
        None,
        fonts,
        pages_without_text=0,
        notes="Vietnamese chapters with code listings, ~30% of the tokens in zone code",
    )
    p = CHAPTER_PARAS
    listing = CODE_LISTINGS
    # The page break keeps both pages full with either font set (Noto or Times/Courier).
    blocks: list[Block] = [p[0], p[1], listing[0], PageBreak(), p[2], listing[1], p[3], listing[2]]
    return _write(path, truth, blocks)


def build_owner_password(path: Path, fonts: dict[str, str]) -> Truth:
    """Copying forbidden by an owner password: common in theses, opens without a password."""
    enc = StandardEncryption(
        "",
        ownerPassword="fixture-owner",
        canPrint=1,
        canModify=0,
        canCopy=0,
        canAnnotate=0,
        strength=128,
    )
    truth = Truth(
        path.stem,
        "word",
        None,
        fonts,
        pages_without_text=0,
        notes="owner password only, copy and modify not allowed",
    )
    return _write(path, truth, CHAPTER_1, encrypt=enc)


BUILDERS: dict[str, Builder] = {
    "word_style": _thesis("word"),
    "latex_style": _thesis("latex"),
    "figure_heavy": build_figure_heavy,
    "blank_40": build_blank_40,
    "blank_pages": build_blank_pages,
    "scanned": build_scanned,
    "vector_text": build_vector_text,
    "legacy_tcvn3": build_legacy_tcvn3,
    "ascii_garbage": build_ascii_garbage,
    "garbage_english": build_garbage_english,
    "mixed_garbage": build_mixed_garbage,
    "english": build_english,
    "code_heavy": build_code_heavy,
    "encrypted": build_encrypted,
    "owner_password": build_owner_password,
}


def build_all(out_dir: Path) -> dict[str, Path]:
    """Write every fixture PDF and its truth JSON into ``out_dir``; return name -> pdf path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    fonts = register_fonts()
    paths: dict[str, Path] = {}
    for name, builder in BUILDERS.items():
        pdf = out_dir / f"{name}.pdf"
        builder(pdf, fonts).write(out_dir / f"{name}.truth.json")
        paths[name] = pdf
    return paths


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic Vietnamese fixture PDFs.")
    parser.add_argument("out_dir", nargs="?", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    for name, pdf in build_all(args.out_dir).items():
        log.info("fixture_written", name=name, path=str(pdf))


if __name__ == "__main__":
    main()
