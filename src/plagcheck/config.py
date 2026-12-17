"""Settings: every threshold, path and secret, read from the environment.

All tunable numbers of the system live here (AGENTS.md §2.5); logic modules receive them as
arguments and never hard-code them. Values marked TẠM in docs/DECISIONS.md are provisional.

Environment variables use the ``PLAGCHECK_`` prefix and ``__`` for nesting, e.g.
``PLAGCHECK_FINGERPRINT__K=6`` or ``PLAGCHECK_RETENTION__RESULT_TTL=P3D``.
See ARCHITECTURE.md §4 (algorithm), §5 (extraction), §8 (retention, webhook).
"""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

Ratio = float  # documented alias: a value in [0, 1]


class _Group(BaseModel):
    # extra="forbid": a typo such as PLAGCHECK_FINGERPRINT__KK=6 fails loudly.
    model_config = ConfigDict(frozen=True, extra="forbid")


class ExtractionSettings(_Group):
    """PDF text extraction (ARCHITECTURE.md §3.5, §5)."""

    x_tolerance: float = Field(1.5, gt=0, description="pdfplumber extract_words x_tolerance.")
    use_text_flow: bool = Field(
        True,
        description="pdfplumber keeps the PDF content-stream order instead of re-sorting by "
        "position. TẠM: re-measure on tables, text boxes and two columns of Word PDFs.",
    )
    pdftotext_bin: str = Field(
        "pdftotext", description="poppler pdftotext binary; xpdf is refused (DECISIONS.md)."
    )
    pdftotext_timeout_s: float = Field(120.0, gt=0, description="Per-file timeout. TẠM.")
    pdftotext_join_gap: Ratio = Field(
        0.1,
        ge=0,
        le=1,
        description="pdftotext -bbox-layout emits pieces of one word (font changes, stacked marks) "
        "as separate words; neighbours on a line closer than this share of the word height are "
        "joined, like plain pdftotext does. TẠM.",
    )
    split_join: bool = Field(
        True,
        description="pdfplumber: join two neighbouring words of a line into one when they are "
        "pieces of one split syllable ('c ần', 'hi ển'; findings/split-syllables.md): no "
        "punctuation at the junction, the two pieces spell one valid syllable, the gap is within "
        "[split_join_min_gap, split_join_max_gap] of the font size and the sizes match. Repeats, "
        "so a syllable split in three is joined too.",
    )
    split_join_max_gap: float = Field(
        0.1,
        ge=0,
        le=1,
        description="Largest gap between the pieces, as a share of the larger font size. A word "
        "space is ~0.2 on the samples, split pieces ~0. TẠM.",
    )
    split_join_min_gap: float = Field(
        -0.1,
        ge=-1,
        le=0,
        description="Smallest (most overlapping) gap, as a share of the larger font size: words "
        "overlapping more are overprinted text, not pieces. TẠM.",
    )
    split_join_min_size_ratio: Ratio = Field(
        0.9,
        ge=0,
        le=1,
        description="Smaller / larger font size of the pieces at least this (a subscript is "
        "smaller and is not joined). TẠM.",
    )


class QualitySettings(_Group):
    """Text-quality gates applied before any matching (ARCHITECTURE.md §5.2).

    Ratios are over letter tokens L (tokens with a letter and no digit) unless stated otherwise.
    The denominator D = L minus ASCII tokens that are not Vietnamese syllables.
    """

    min_valid_syllable_ratio: Ratio = Field(
        0.80,
        ge=0,
        le=1,
        description="Raw ratio valid / L below this: re-extract with pdftotext. Vietnamese branch: "
        "valid / D below this -> UNREADABLE_TEXT. TẠM.",
    )
    warn_invalid_syllable_ratio: Ratio = Field(
        0.04,
        ge=0,
        le=1,
        description="Vietnamese branch: invalid syllables (INVALID tokens and ASCII non-syllables "
        "of <= 2 letters, over L) above this -> warning high_invalid_syllables in the quality "
        "report and the log; never rejects (findings/split-syllables.md 6). TẠM.",
    )
    scanned_page_ratio: Ratio = Field(
        0.30, ge=0, le=1, description="More than this share of scan-like pages -> SCANNED_PDF."
    )
    scan_like_image_coverage: Ratio = Field(
        0.80,
        gt=0,
        le=1,
        description="A near-empty page whose images cover at least this share of it is scan-like.",
    )
    no_text_page_ratio: Ratio = Field(
        0.70,
        ge=0,
        le=1,
        description="More than this share of near-empty pages -> SCANNED_PDF (no text layer). TẠM.",
    )
    near_empty_page_chars: PositiveInt = Field(
        50, description="A page with fewer non-space characters counts as near-empty. TẠM."
    )
    min_syllable_denominator_ratio: Ratio = Field(
        0.30,
        ge=0,
        le=1,
        description="Vietnamese branch needs D / L at least this; otherwise the other branch "
        "(English function words) decides. TẠM.",
    )
    min_accented_syllable_ratio: Ratio = Field(
        0.10,
        ge=0,
        le=1,
        description="Vietnamese branch needs valid syllables with a non-ASCII letter (tone mark, "
        "â ă ê ô ơ ư, đ) at least this share of L. TẠM: re-measure on real English PDFs.",
    )
    min_function_word_ratio: Ratio = Field(
        0.10,
        ge=0,
        le=1,
        description="Other branch: English function words / L below this -> UNREADABLE_TEXT. "
        "TẠM: re-measure on real English PDFs.",
    )
    max_glued_token_ratio: Ratio = Field(
        0.02,
        ge=0,
        le=1,
        description="Glued tokens / L above this: re-extract with pdftotext; in the Vietnamese "
        "branch also -> UNREADABLE_TEXT. TẠM.",
    )
    page_gate: bool = Field(
        True,
        description="Per-page gate (PLAN M2 task 12): body/caption lines of an unreadable page "
        "become zone unreadable and are not matched.",
    )
    page_min_letters: PositiveInt = Field(
        10,
        description="Per-page gate: a page with fewer letter tokens (outside code and "
        "header/footer lines) is not judged. TẠM.",
    )
    page_min_raw_valid_ratio: Ratio = Field(
        0.50,
        ge=0,
        le=1,
        description="Per-page gate: a page is readable when valid / L reaches this (unaccented "
        "Vietnamese), when accented / L reaches min_accented_syllable_ratio or when function "
        "words / L reach min_function_word_ratio. TẠM.",
    )
    extractor_switch_min_gain: Ratio = Field(
        0.02,
        ge=0,
        le=1,
        description="When pdfplumber and pdftotext both pass or both fail the gate, pdftotext is "
        "kept only if its raw ratio valid / L is at least this much higher. TẠM.",
    )


class ZoneSettings(_Group):
    """Line labels of the structure analyzer (ARCHITECTURE.md §3.6). Every value is TẠM."""

    edge_band: Ratio = Field(
        0.10,
        gt=0,
        lt=0.5,
        description="A header/footer line lies wholly within this share of the page height from "
        "the top or the bottom edge (page numbers of 4 real samples sit 8-10% from it). TẠM.",
    )
    min_repeat_pages: PositiveInt = Field(
        3,
        description="A header/footer line (digits ignored) or a URL/e-mail watermark line repeats "
        "on at least this many pages. TẠM.",
    )
    watermark_y_tolerance: Ratio = Field(
        0.01,
        ge=0,
        lt=0.5,
        description="A URL/e-mail watermark outside the edge bands repeats at the same height: "
        "tops within this share of the page height (ARCHITECTURE 3.6, same y). TẠM.",
    )
    watermark_min_page_share: Ratio = Field(
        0.5,
        gt=0,
        le=1,
        description="... and on at least this share of the pages (a site watermark is on every "
        "page; a code listing repeating a link is not). TẠM.",
    )
    max_cover_pages: PositiveInt = Field(
        5, description="The cover ends before the first front-matter heading, at most this. TẠM."
    )
    toc_entry_page_share: Ratio = Field(
        0.5,
        ge=0,
        le=1,
        description="A table of contents goes on to the next page when at least this share of "
        "that page's lines end with a page number. TẠM.",
    )
    appendix_min_page_share: Ratio = Field(
        0.5,
        ge=0,
        le=1,
        description="Without a references heading before it, an appendix heading counts only "
        "from this share of the pages on. TẠM.",
    )
    code_font_share: Ratio = Field(
        0.5,
        gt=0,
        le=1,
        description="A line is code when at least this share of its characters are in a "
        "monospace font (pdfplumber only). TẠM.",
    )
    code_content_rule: bool = Field(
        True,
        description="Also find code by content (both extractors; pdfplumber: font OR content). "
        "TẠM.",
    )
    code_content_min_signals: PositiveInt = Field(
        3,
        description="A line is code by content with at least this many signals: ends with ; { }, "
        "symbol density, keyword first, keyword second, code identifier, no Vietnamese word, "
        "indented. TẠM.",
    )
    code_symbol_density: Ratio = Field(
        0.08,
        gt=0,
        le=1,
        description="Signal: at least this share of the line's characters are in {}()[];=<>. TẠM.",
    )
    code_max_vietnamese_share: Ratio = Field(
        0.2,
        ge=0,
        le=1,
        description="Never code by content: more than this share of the words are Vietnamese "
        "(a diacritic or đ). TẠM.",
    )
    code_prose_guard: bool = Field(
        True,
        description="A line of Vietnamese prose (at least code_prose_min_tokens letter tokens "
        "that the quality gate's Vietnamese branch passes) is never code, by font, content or "
        "smoothing: prose stuffed into a table stays body. CHỐT 2026-12-07.",
    )
    code_prose_min_tokens: PositiveInt = Field(
        8, description="Letter tokens a line needs to count as Vietnamese prose. CHỐT 2026-12-07."
    )
    code_indent_share: Ratio = Field(
        0.03,
        gt=0,
        le=1,
        description="Signal: the line starts at least this share of the page width right of the "
        "page's usual left edge. TẠM.",
    )
    caption_center_tolerance: Ratio = Field(
        0.05,
        ge=0,
        le=1,
        description="A centred line: its centre is within this share of the page width from the "
        "page centre. A caption without a separator must be centred. TẠM.",
    )
    caption_max_width_share: Ratio = Field(
        0.85,
        gt=0,
        le=1,
        description="A centred caption line is at most this share of the usual full line width. "
        "TẠM.",
    )
    heading_max_words: PositiveInt = Field(
        12, description="Longest line read as a section heading. TẠM."
    )


class LimitSettings(_Group):
    """Upload limits (ARCHITECTURE.md §3.1, §5)."""

    max_file_bytes: PositiveInt = 50 * 1024 * 1024
    max_pages: PositiveInt = 400
    max_form_bytes: PositiveInt = Field(
        1024 * 1024,
        description="POST /v1/checks: multipart bytes besides the PDF (text fields, part "
        "headers, boundaries). A Content-Length above max_file_bytes + this is refused with 413 "
        "before the body is read; text fields above it are a 400.",
    )
    max_form_parts: PositiveInt = Field(
        64,
        description="POST /v1/checks: most multipart parts, the file included (a list field "
        "sends one part per item, so the lists hold at most 64 - 1 - the scalar fields sent). "
        "More is a 400 with fields [body].",
    )


class FingerprintSettings(_Group):
    """Shingling + winnowing (ARCHITECTURE.md §4.1)."""

    k: PositiveInt = Field(5, description="Shingle length in syllables.")
    w: PositiveInt = Field(8, description="Winnowing window in hashes.")

    @property
    def guaranteed_match_tokens(self) -> int:
        """Shared runs at least this long always share a fingerprint (w + k - 1)."""
        return self.w + self.k - 1


class RetrievalSettings(_Group):
    """Candidate retrieval (ARCHITECTURE.md §4.2)."""

    top_k: PositiveInt = 50
    min_shared_hashes: PositiveInt = Field(3, description="Keep candidates with >= this.")
    hash_df_keep_max_abs: PositiveInt = Field(
        5, description="A hash is kept while df <= max(abs, ratio * corpus_size)."
    )
    hash_df_keep_max_ratio: Ratio = Field(0.01, ge=0, le=1)

    def hash_df_limit(self, corpus_size: int) -> float:
        """Largest document frequency a hash may have and still be used for retrieval."""
        return max(float(self.hash_df_keep_max_abs), self.hash_df_keep_max_ratio * corpus_size)


class AlignSettings(_Group):
    """Sentence alignment and passage merging (ARCHITECTURE.md §4.3)."""

    sim_near_verbatim: Ratio = Field(0.70, gt=0, le=1, description="sim >= this -> near-verbatim.")
    sim_verbatim: Ratio = Field(0.90, gt=0, le=1, description="sim >= this -> verbatim.")
    anchor_neighbors: int = Field(2, ge=0, description="Also try +-N sentences around anchors.")
    merge_max_gap_sentences: int = Field(1, ge=0, description="Merge when source gap <= this.")
    min_sentence_tokens: PositiveInt = Field(8, description="Shorter check sentences are skipped.")
    window_length_ratio: float = Field(
        1.5,
        ge=1,
        description="Also compare windows of the longer sentence when it is >= this times the "
        "shorter one (a heading or a line glued onto a copied sentence). TẠM.",
    )
    window_min_tokens: PositiveInt = Field(
        12,
        description="Windows only when the shorter sentence has >= this many tokens (a shared "
        "run of 12 always holds a fingerprint: k=5, w=8). TẠM.",
    )
    window_slack_tokens: int = Field(
        2, ge=0, description="Window lengths: shorter sentence length +- this. TẠM."
    )
    window_needs_fingerprint: bool = Field(
        True,
        description="Only windows holding a fingerprint shared by the two sentences (on both "
        "sides) are scored. TẠM.",
    )

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.sim_near_verbatim < self.sim_verbatim:
            raise ValueError("sim_near_verbatim must be < sim_verbatim")
        return self


class FilterSettings(_Group):
    """Noise filters (ARCHITECTURE.md §3.6, §4.4)."""

    sentence_df_common_min: PositiveInt = Field(
        5, description="A sentence is 'common' when its df >= this; excluded from scores."
    )
    include_captions: bool = Field(False, description="Also match the caption zone. TẠM.")


class GapFill(StrEnum):
    """When a boilerplate match inside a copied run counts after all (``engine.boilerplate``)."""

    OFF = "off"  # never
    SANDWICH = "sandwich"  # a counted match of the same run on both sides
    ADJACENT = "adjacent"  # a counted block of the same run on either side


_TRUE = frozenset({"true", "1", "yes", "on"})
_FALSE = frozenset({"false", "0", "no"})


class BoilerplateSettings(_Group):
    """Boilerplate sentences: matched and listed, not counted (M2 task 13, DECISIONS 2026-12-07).

    Every sentence is tagged when it is indexed (the phrase lists below are part of the index);
    the switches apply when a check is scored. Table-of-contents and heading tags count on
    either side of a match (check or source sentence); use-case and acknowledgement tags on the
    check sentence only. ``gap_fill`` (``GapFill``) decides when a boilerplate match inside a
    copied run counts after all; a run is the matches of one source on check sentences at most
    ``align.merge_max_gap_sentences`` apart.
    """

    toc: bool = Field(True, description="Filter matches on table-of-contents lines (dot leaders).")
    heading: bool = Field(True, description="Filter matches on section headings.")
    use_case: bool = Field(True, description="Filter matches on use-case steps and fields.")
    thanks: bool = Field(True, description="Filter matches on acknowledgements / declarations.")
    gap_fill: GapFill = Field(
        GapFill.ADJACENT,
        description="When a filtered match inside a run of matches of the same source counts "
        "after all: off | sandwich | adjacent (true = sandwich, false = off).",
    )
    gap_fill_min_counted: PositiveInt = Field(
        2,
        description="adjacent: the counted match reached must lie in a block of at least this "
        "many counted matches next to each other in the run.",
    )
    toc_min_leader_dots: PositiveInt = Field(
        4, description="Dots (or 2 ellipses) in a row that make a table-of-contents line."
    )
    heading_max_tokens: PositiveInt = Field(20, description="Longest heading, in tokens.")
    heading_min_caps_letters: PositiveInt = Field(
        2, description="An all-capitals heading has at least this many letters."
    )
    heading_words: tuple[str, ...] = Field(
        ("chương", "phần", "chapter", "part"),
        description="A heading may start with one of these words (case ignored).",
    )
    use_case_max_tokens: PositiveInt = Field(
        25, description="Longest use-case step or field, in tokens."
    )
    use_case_actors: tuple[str, ...] = Field(
        (
            "hệ thống",
            "admin",
            "quản trị viên",
            "người dùng",
            "người sử dụng",
            "khách hàng",
            "nhân viên",
            "actor",
            "tác nhân",
        ),
        description="Subjects that start a use-case step (after an optional step number).",
    )
    use_case_auxiliaries: tuple[str, ...] = Field(
        ("sẽ",), description="Optional words between the subject and the verb of a step."
    )
    use_case_verbs: tuple[str, ...] = Field(
        (
            "hiển thị",
            "hiện",
            "kiểm tra",
            "chọn",
            "nhập",
            "yêu cầu",
            "xác nhận",
            "lưu",
            "thông báo",
            "cập nhật",
            "nhấn",
            "click",
            "gửi",
            "đăng nhập",
            "đăng ký",
            "tìm kiếm",
            "xóa",
            "xoá",
            "sửa",
            "thêm",
            "điền",
            "truy cập",
        ),
        description="Verbs of a use-case step (case ignored).",
    )
    use_case_fields: tuple[str, ...] = Field(
        (
            "use case",
            "use-case",
            "usecase",
            "trạng thái của hệ thống",
            "luồng sự kiện",
            "điều kiện trước",
            "điều kiện sau",
            "điều kiện tiên quyết",
        ),
        description="Phrases of a use-case field anywhere in a short sentence (case ignored).",
    )
    thanks_phrases: tuple[str, ...] = Field(
        ("cảm ơn", "cám ơn", "cam đoan"),
        description="Acknowledgement / declaration phrases anywhere in a sentence (case ignored).",
    )

    @field_validator("gap_fill", mode="before")
    @classmethod
    def _gap_fill_bool(cls, v: object) -> object:
        """``gap_fill`` was a bool before m2.10: true is the sandwich rule, false is off."""
        if isinstance(v, bool):
            return GapFill.SANDWICH if v else GapFill.OFF
        if isinstance(v, str) and v.strip().lower() in _TRUE | _FALSE:
            return GapFill.SANDWICH if v.strip().lower() in _TRUE else GapFill.OFF
        return v

    def index_part(self) -> dict[str, object]:
        """The settings that change the tags stored in the index (not the switches)."""
        switches = {"toc", "heading", "use_case", "thanks", "gap_fill", "gap_fill_min_counted"}
        return self.model_dump(mode="json", exclude=switches)


class ScoringSettings(_Group):
    """Alert levels on word_coverage (ARCHITECTURE.md §4.5)."""

    level_low_below: Ratio = Field(0.02, ge=0, le=1, description="coverage < this -> low.")
    level_high_above: Ratio = Field(0.15, ge=0, le=1, description="coverage > this -> high.")
    high_exclusion_above: Ratio = Field(
        0.40,
        ge=0,
        le=1,
        description="Flag high_exclusion when the zones left out of matching (code, toc, ...) hold "
        "more than this share of the document's tokens. TẠM (DECISIONS 2026-12-07).",
    )

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.level_low_below < self.level_high_above:
            raise ValueError("level_low_below must be < level_high_above")
        return self


class ReportSettings(_Group):
    """report.pdf and highlight.pdf (ARCHITECTURE.md §6, M5-lite for the 2026-12-09 demo)."""

    palette: tuple[str, ...] = Field(
        (
            "#ffd54f",  # yellow
            "#4fc3f7",  # light blue
            "#81c784",  # green
            "#f06292",  # pink
            "#ba68c8",  # purple
            "#ff8a65",  # orange
            "#4db6ac",  # teal
            "#dce775",  # lime
            "#9575cd",  # violet
            "#e57373",  # red
            "#64b5f6",  # blue
            "#aed581",  # light green
            "#ffb74d",  # amber
            "#a1887f",  # brown
            "#f8bbd0",  # light pink
            "#80deea",  # cyan
        ),
        min_length=1,
        description="Source colors (#rrggbb), one per source in the order of the source table. "
        "Sources beyond the palette are grouped as 'Nguồn khác' in other_color.",
    )
    other_color: str = Field(
        "#bdbdbd", description="Color of the 'Nguồn khác' group (not in the palette)."
    )
    margin_number_size: float = Field(
        7.0, gt=0, description="Font size of the [n] passage numbers in the highlight margin."
    )
    highlight_opacity: Ratio = Field(
        0.45, gt=0, le=1, description="Opacity of the highlight annotations. TẠM."
    )
    line_overlap_min: Ratio = Field(
        0.5,
        gt=0,
        le=1,
        description="Two words are on one line when their vertical overlap is at least this "
        "share of the lower word height. TẠM.",
    )
    word_gap_max: float = Field(
        1.5,
        ge=0,
        description="Words on one line merge into one rectangle when the gap between them is at "
        "most this many word heights. TẠM.",
    )

    @model_validator(mode="after")
    def _colors(self) -> Self:
        for color in (*self.palette, self.other_color):
            if len(color) != 7 or color[0] != "#" or not all(c in _HEX for c in color[1:].lower()):
                raise ValueError(f"not a #rrggbb color: {color!r}")
        lower = [c.lower() for c in self.palette]
        if len(set(lower)) != len(lower) or self.other_color.lower() in lower:
            raise ValueError("palette colors must differ from each other and from other_color")
        return self


_HEX = frozenset("0123456789abcdef")


class RetentionSettings(_Group):
    """Lifetime of temporary results (ARCHITECTURE.md §8)."""

    result_ttl: timedelta = Field(
        timedelta(days=7), description="report.pdf, highlight.pdf, matches. TẠM."
    )

    @model_validator(mode="after")
    def _positive(self) -> Self:
        if self.result_ttl <= timedelta(0):
            raise ValueError("result_ttl must be positive")
        return self


class WebhookSettings(_Group):
    """Webhook delivery (ARCHITECTURE.md §3.12; contract D7, D8: TẠM until the .NET side confirms).

    The contract (docs/api/openapi-v0.json) repeats these values in the webhook descriptions; a
    unit test pins them to the defaults here, so a change needs a contract version bump too.
    """

    timeout_s: float = Field(10.0, gt=0, description="HTTP timeout of one delivery attempt (D7).")
    retry_backoff_s: tuple[PositiveInt, ...] = Field(
        (60, 300, 1800, 7200, 21600, 86400),
        min_length=1,
        description="Delay before each retry: 1m 5m 30m 2h 6h 24h, then given up (D7). "
        "Counted from the end of the failed attempt; a retry goes out at the first outbox poll "
        "after it is due (poll_interval).",
    )
    max_clock_skew_s: PositiveInt = Field(
        300,
        description="The receiver rejects a signature whose X-Timestamp is further than this from "
        "its clock (D8); stated in the contract, not enforced by the service.",
    )
    poll_interval: timedelta = Field(
        timedelta(seconds=15),
        description="Beat schedule of the outbox poll, which sends the jobs of due events "
        "(retries, and first attempts whose job was lost). A retry is late by at most this.",
    )
    redispatch_after: timedelta = Field(
        timedelta(minutes=5),
        description="The poll sends the job of one attempt of an event at most once per this "
        "period (Redis SET NX EX): a job waiting behind busy workers is not sent again every "
        "poll, a lost one is.",
    )
    poll_batch: PositiveInt = Field(
        500,
        description="One outbox poll reads at most this many due events, oldest next_attempt_at "
        "first; the rest wait for the next poll. Events held back by the gate take places too.",
    )

    @model_validator(mode="after")
    def _positive(self) -> Self:
        for name in ("poll_interval", "redispatch_after"):
            if getattr(self, name) <= timedelta(0):
                raise ValueError(f"webhook.{name} must be positive")
        return self


class WorkerSettings(_Group):
    """Celery worker processes (ARCHITECTURE.md §3.2; PLAN M4 T5, T8).

    Celery checks ``max_memory_per_child_kib`` only after a task ends, so one long check can
    still pass it: the container's ``mem_limit`` (docker-compose.yml) is the hard cap, and a
    child killed mid-task fails its check as INTERNAL (findings/worker-ram.md).
    """

    check_time_limit_s: PositiveInt = Field(
        900,
        description="Hard time limit of one check task: the child is killed and the check "
        "fails INTERNAL (reason time_limit). TẠM until the M7 benchmark.",
    )
    max_memory_per_child_kib: PositiveInt | None = Field(
        1024 * 1024,
        description="worker_max_memory_per_child: a child whose peak RSS (ru_maxrss) is above "
        "this after a task is replaced (the new child shares the corpus index, it does not "
        "reload it). KiB, as Celery reads it. Measured: a fresh child ~255 MiB, an ordinary "
        "check peaks below 300 MiB, a 237-page fully matching report 1.5 GiB and keeps it "
        "(findings/worker-ram.md). None disables. TẠM.",
    )
    max_tasks_per_child: PositiveInt | None = Field(
        100,
        description="worker_max_tasks_per_child: backstop, a child is replaced after this many "
        "tasks whatever its memory (no per-task growth was measured: it bounds the slow loss of "
        "copy-on-write sharing). None disables. TẠM.",
    )


class SweeperSettings(_Group):
    """The maintenance task (PLAN M4 T5): requeue lost jobs, fail stuck checks, delete orphan
    files. Run by beat every ``interval``."""

    interval: timedelta = Field(timedelta(minutes=1), description="Beat schedule. TẠM.")
    requeue_after: timedelta = Field(
        timedelta(minutes=10),
        description="A check still queued this long after it was created gets its job sent "
        "again, at most once per this period (the task ignores a check that is not queued). TẠM.",
    )
    stuck_grace: timedelta = Field(
        timedelta(minutes=5),
        description="A check extracting / matching / rendering for longer than "
        "worker.check_time_limit_s + this (from started_at, else created_at) is failed "
        "INTERNAL. TẠM.",
    )
    orphan_after: timedelta = Field(
        timedelta(hours=1),
        description="An upload or result folder without a live check row (no row, failed, or "
        "expired) and not modified for this long is deleted. Above the longest upload. TẠM.",
    )

    @model_validator(mode="after")
    def _positive(self) -> Self:
        for name in ("interval", "requeue_after", "stuck_grace", "orphan_after"):
            if getattr(self, name) <= timedelta(0):
                raise ValueError(f"sweeper.{name} must be positive")
        return self


class ApiSettings(_Group):
    """HTTP API (ARCHITECTURE.md §3.1, §8)."""

    api_key: SecretStr | None = Field(
        None,
        description="Key of the development API client: plagcheck add-client uses it when "
        "--api-key is not given. Unset in production (keys are generated).",
    )
    public_base_url: str = Field(
        "http://localhost:8000",
        description="Base of absolute URLs handed to clients (none yet: file links are paths).",
    )


class CorpusSettings(_Group):
    """Corpus until the Postgres store of M3 (PLAN M4-Q2, TẠM).

    The worker indexes the PDFs of ``dir`` into an in-memory retriever (index cache under
    ``infra.storage_dir``). Results and uploads must never be inside it, nor it inside them:
    a submission must never become a corpus document (AGENTS.md §2.1), and the TTL cleanup must
    never delete a corpus file.
    """

    dir: Path = Field(
        Path("data/samples"),
        description="Folder of corpus PDFs. TẠM until M3. The default is for development only: "
        "outside infra.environment=dev it must be set (PLAGCHECK_CORPUS__DIR).",
    )
    source_codes: tuple[str, ...] = Field(
        ("thesis", "paper", "textbook"),
        min_length=1,
        description="Codes accepted in sources[] of a check (D6); every code compares against "
        "the whole corpus until the sources table of M3. TẠM.",
    )


class EvaluationSettings(_Group):
    """Measurement only (``eval/``), never read by the engine or the service."""

    plag_seeds: tuple[int, ...] = Field(
        (20261204, 20261207, 20261208, 20261209, 20261210),
        min_length=1,
        description="Seeds of the synthetic plagiarism sets (make plag-set / eval-plag): one set "
        "per seed, criterion 6 of PLAN M2 is the mean and the lowest of the per-seed recalls. "
        "CHỐT 2026-12-07: fixed before the first run, never replaced after it.",
    )
    mixed_min_mean_recall: Ratio = Field(
        0.90, ge=0, le=1, description="Criterion 6: mean of the per-seed mixed recalls. TẠM."
    )
    mixed_min_seed_recall: Ratio = Field(
        0.85, ge=0, le=1, description="Criterion 6: lowest per-seed mixed recall. TẠM."
    )


class Environment(StrEnum):
    DEV = "dev"
    PRODUCTION = "production"


class InfraSettings(_Group):
    """Connections and paths. Defaults match docker-compose.yml for local development."""

    environment: Environment = Field(
        Environment.DEV,
        description="dev allows development defaults (corpus.dir); any other value requires "
        "them to be set explicitly.",
    )
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://plagcheck:change-me@localhost:55432/plagcheck"
    )
    redis_url: str = "redis://localhost:56379/0"
    storage_dir: Path = Path("storage")

    @property
    def checks_dir(self) -> Path:
        """report.pdf / highlight.pdf of each check (deleted after RESULT_TTL)."""
        return self.storage_dir / "checks"

    @property
    def uploads_dir(self) -> Path:
        """Submitted PDFs while their check runs (deleted when the results are written)."""
        return self.storage_dir / "uploads"


def _nested(a: Path, b: Path) -> bool:
    """``a`` and ``b`` are the same folder or one holds the other (paths resolved, not read)."""
    ra, rb = a.resolve(), b.resolve()
    return ra == rb or ra.is_relative_to(rb) or rb.is_relative_to(ra)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PLAGCHECK_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # .env also holds docker-compose variables (POSTGRES_*)
        frozen=True,
    )

    extraction: ExtractionSettings = Field(default_factory=ExtractionSettings)
    quality: QualitySettings = Field(default_factory=QualitySettings)
    limits: LimitSettings = Field(default_factory=LimitSettings)
    zones: ZoneSettings = Field(default_factory=ZoneSettings)
    fingerprint: FingerprintSettings = Field(default_factory=FingerprintSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    align: AlignSettings = Field(default_factory=AlignSettings)
    filters: FilterSettings = Field(default_factory=FilterSettings)
    boilerplate: BoilerplateSettings = Field(default_factory=BoilerplateSettings)
    scoring: ScoringSettings = Field(default_factory=ScoringSettings)
    report: ReportSettings = Field(default_factory=ReportSettings)
    retention: RetentionSettings = Field(default_factory=RetentionSettings)
    webhook: WebhookSettings = Field(default_factory=WebhookSettings)
    worker: WorkerSettings = Field(default_factory=WorkerSettings)
    sweeper: SweeperSettings = Field(default_factory=SweeperSettings)
    api: ApiSettings = Field(default_factory=ApiSettings)
    corpus: CorpusSettings = Field(default_factory=CorpusSettings)
    evaluation: EvaluationSettings = Field(default_factory=EvaluationSettings)
    infra: InfraSettings = Field(default_factory=InfraSettings)

    @model_validator(mode="after")
    def _corpus_apart(self) -> Self:
        """Check results and uploads live outside the corpus folder, and it outside them."""
        if (
            self.infra.environment is not Environment.DEV
            and "dir" not in self.corpus.model_fields_set
        ):
            raise ValueError(
                f"corpus.dir must be set (PLAGCHECK_CORPUS__DIR) when infra.environment is "
                f"{self.infra.environment.value}: the default {self.corpus.dir} is for dev only"
            )
        for name, path in (
            ("checks_dir", self.infra.checks_dir),
            ("uploads_dir", self.infra.uploads_dir),
        ):
            if _nested(path, self.corpus.dir):
                raise ValueError(
                    f"infra.{name} ({path}) and corpus.dir ({self.corpus.dir}) must not be the "
                    "same folder or inside each other"
                )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings, read once from the environment and ``.env``."""
    return Settings()
