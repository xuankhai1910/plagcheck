"""Cross-check of the samples (``make cross-check``, PLAN M2 task 8): leave-one-out.

Every sample that passes the gate is checked against all the others: the retriever holds all of
them and each check excludes the document itself (candidates and DF). Every match is then put in
buckets (boilerplate kind, sentence DF, match DF, length, label) and the scores are
recomputed under several filters, so the owner can choose how to drop boilerplate (M2-Q4).

Outputs in ``--out`` (git-ignored):
  cross_check.md        counts and ratios by sample id only: pasted into docs/findings
  cross_check_passages.md  matched sentence pairs of both directions grouped into passages
                        (same two samples, sentences at most PASSAGE_GAP apart) WITH TEXT, one
                        label each (chep / khuon), largest first; never committed, never logged
  cross_check_pairs.md  every matched sentence pair WITH TEXT, for the owner to label; never
                        committed, never logged
Logs carry counts only (AGENTS.md §6). Docker image only (poppler, for uncached samples).
"""

from __future__ import annotations

import argparse
import re
import statistics
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import structlog

from eval.gate_check import EXIT_UNKNOWN_SAMPLES, UnknownSamplesError, sample_files
from eval.pair_labels import (
    CHEP,
    CONFIDENCE,
    DEFAULT_PATH,
    DRAFTS_PATH,
    KHUON,
    LABELS,
    Draft,
    Drafts,
    PairLabel,
    PairLabels,
    Side,
    merge_drafts,
    merge_labels,
    read_drafts,
    read_labels,
    write_drafts,
    write_labels,
)
from plagcheck.config import GapFill, Settings
from plagcheck.engine.align import merge_passages
from plagcheck.engine.boilerplate import boilerplate_matches
from plagcheck.engine.models import (
    CheckStats,
    IndexedDocument,
    IndexedSentence,
    Match,
    PlagcheckError,
    Zone,
)
from plagcheck.engine.pipeline import (
    PIPELINE_VERSION,
    check_document,
    index_corpus_file,
    matched_zones,
)
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.engine.scoring import score

log = structlog.get_logger()
EXIT_OK = 0
EXIT_CONFLICTING_LABELS = 6  # a sentence pair gets chep and khuon (labels_from_passages)

# ----------------------------------------------------------------------------- sentence kinds

_NUMBERED = re.compile(r"^\s*(?:\d+(?:\s*\.\s*\d+)*\s*\.?|[IVX]+\s*\.)\s*\S")
_CHAPTER = re.compile(r"^\s*(?:chương|phần|chapter|part)\b", re.IGNORECASE)
_LEADERS = re.compile(r"(?:\.\s*){4,}|…{2,}")
_FINAL = (".", "?", "!", ";", ":")
# A step or field of a use-case table: "3. Hệ thống hiển thị …", "Admin chọn …", "Tác nhân: …".
_USE_CASE_STEP = re.compile(
    r"^\s*(?:\d+[a-z]?\s*[.)]\s*)?(?:hệ thống|admin|quản trị viên|người dùng|người sử dụng"
    r"|khách hàng|nhân viên|actor|tác nhân)\s+(?:sẽ\s+)?(?:hiển thị|hiện|kiểm tra|chọn|nhập|yêu cầu"
    r"|xác nhận|lưu|thông báo|cập nhật|nhấn|click|gửi|đăng nhập|đăng ký|tìm kiếm|xóa|xoá|sửa"
    r"|thêm|điền|truy cập)(?!\w)",
    re.IGNORECASE,
)
_USE_CASE_WORDS = re.compile(
    r"use[- ]?case|trạng thái của hệ thống|luồng sự kiện|điều kiện (?:trước|sau|tiên quyết)",
    re.IGNORECASE,
)
_THANKS = re.compile(r"cảm ơn|cám ơn|cam đoan", re.IGNORECASE)
USE_CASE_MAX_TOKENS = 25

TOC, HEADING, USE_CASE, THANKS, PLAIN = (
    "mục lục",
    "tiêu đề",
    "bước use-case",
    "cảm ơn / cam đoan",
    "câu thường",
)
KINDS = (TOC, HEADING, USE_CASE, THANKS, PLAIN)
BOILERPLATE = frozenset({TOC, HEADING, USE_CASE, THANKS})


def _letters(text: str) -> str:
    return "".join(ch for ch in text if ch.isalpha())


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def is_toc_like(s: IndexedSentence) -> bool:
    """A table-of-contents line that reached the matched zone (dot leaders)."""
    return bool(_LEADERS.search(s.text))


def is_use_case_step(s: IndexedSentence) -> bool:
    """A step of a use-case specification: short, starts with the actor or the system and a
    step verb, optionally numbered."""
    return len(s.tokens) <= USE_CASE_MAX_TOKENS and bool(_USE_CASE_STEP.match(_nfc(s.text)))


def is_use_case_field(s: IndexedSentence) -> bool:
    """A short sentence naming a use-case field (use-case, flow of events, pre/post-condition)."""
    return len(s.tokens) <= USE_CASE_MAX_TOKENS and bool(_USE_CASE_WORDS.search(_nfc(s.text)))


def is_heading_like(s: IndexedSentence, max_tokens: int = 20) -> bool:
    """A section title: numbered, ``Chương …`` or all capitals, short, no final punctuation."""
    text = _nfc(s.text).strip()
    if len(s.tokens) > max_tokens or text.endswith(_FINAL):
        return False
    letters = _letters(text)
    caps = len(letters) >= 2 and letters.isupper()
    return bool(_NUMBERED.match(text) or _CHAPTER.match(text) or caps)


def kind(check: IndexedSentence, source: IndexedSentence) -> str:
    """Boilerplate kind of a matched pair, first that applies: table-of-contents line (either
    side), acknowledgement / declaration phrase, use-case step, heading (either side), use-case
    field, plain."""
    if is_toc_like(check) or is_toc_like(source):
        return TOC
    if _THANKS.search(_nfc(check.text)):
        return THANKS
    if is_use_case_step(check):
        return USE_CASE
    if is_heading_like(check) or is_heading_like(source):
        return HEADING
    if is_use_case_field(check):
        return USE_CASE
    return PLAIN


# ----------------------------------------------------------------------------- run


@dataclass(frozen=True, slots=True)
class Pair:
    """One match with what the filters need."""

    check_id: str
    match: Match
    kind: str
    sentence_df: int  # other corpus documents holding the same sentence after normalization
    match_df: int  # other corpus documents with a sentence matching it (sim >= near-verbatim)
    length: int  # tokens of the check sentence
    # names of ENGINE_CONFIGS under which the engine leaves this match out as boilerplate
    engine_boilerplate: frozenset[str] = frozenset()


Filter = Callable[[Pair], bool]  # True: the match is kept


def _sentence_df_below(t: int) -> Filter:
    return lambda p: p.sentence_df < t


def _match_df_below(t: int) -> Filter:
    return lambda p: p.match_df < t


def _not_kind(*kinds: str) -> Filter:
    return lambda p: p.kind not in kinds


def _all(*filters: Filter) -> Filter:
    return lambda p: all(f(p) for f in filters)


def _engine(settings: Settings, gap_fill: GapFill, min_counted: int = 1) -> Settings:
    update = {"gap_fill": gap_fill, "gap_fill_min_counted": min_counted}
    return settings.model_copy(
        update={"boilerplate": settings.boilerplate.model_copy(update=update)}
    )


# Engine boilerplate filter (engine/boilerplate.py) under each gap-filling mode of task 13.
ENGINE_CONFIGS: dict[str, Callable[[Settings], Settings]] = {
    "engine: khuôn mẫu": lambda s: _engine(s, GapFill.OFF),
    "engine: khuôn mẫu + lấp lỗ kẹp": lambda s: _engine(s, GapFill.SANDWICH),
    "engine: khuôn mẫu + lấp lỗ kề đoạn": lambda s: _engine(s, GapFill.ADJACENT),
    "engine: khuôn mẫu + lấp lỗ kề đoạn ≥ 2": lambda s: _engine(s, GapFill.ADJACENT, 2),
}


def _engine_keeps(name: str) -> Filter:
    return lambda p: name not in p.engine_boilerplate


_NO_BOILERPLATE = _not_kind(*BOILERPLATE)
VARIANTS: dict[str, Filter] = {
    "không lọc": lambda p: True,
    "df câu ≥ 5 (hiện tại)": _sentence_df_below(5),
    "df câu ≥ 3": _sentence_df_below(3),
    "df câu ≥ 2": _sentence_df_below(2),
    "df khớp ≥ 5": _match_df_below(5),
    "df khớp ≥ 3": _match_df_below(3),
    "df khớp ≥ 2": _match_df_below(2),
    "mục lục + tiêu đề": _not_kind(TOC, HEADING),
    "bước use-case": _not_kind(USE_CASE),
    "cảm ơn / cam đoan": _not_kind(THANKS),
    "khuôn mẫu (4 loại trên)": _NO_BOILERPLATE,
    "khuôn mẫu + df khớp ≥ 5": _all(_NO_BOILERPLATE, _match_df_below(5)),
    "khuôn mẫu + df khớp ≥ 3": _all(_NO_BOILERPLATE, _match_df_below(3)),
    "khuôn mẫu + df khớp ≥ 2": _all(_NO_BOILERPLATE, _match_df_below(2)),
    **{name: _engine_keeps(name) for name in ENGINE_CONFIGS},
}


@dataclass(slots=True)
class Run:
    docs: dict[str, IndexedDocument]
    rejected: dict[str, str]
    pairs: list[Pair]
    seconds: dict[str, float]


def run(files: dict[str, Path], settings: Settings, cache: Path | None) -> Run:
    start = time.perf_counter()
    docs: dict[str, IndexedDocument] = {}
    rejected: dict[str, str] = {}
    for doc_id in sorted(files, key=lambda i: int(i[1:])):
        try:
            docs[doc_id] = index_corpus_file(files[doc_id], doc_id, settings, cache)
        except PlagcheckError as exc:  # rejected by the gate
            rejected[doc_id] = exc.error_code.value
    index_seconds = time.perf_counter() - start
    start = time.perf_counter()
    pairs = cross_pairs(docs, settings)
    check_seconds = time.perf_counter() - start
    return Run(docs, rejected, pairs, {"index": index_seconds, "checks": check_seconds})


def cross_pairs(docs: dict[str, IndexedDocument], settings: Settings) -> list[Pair]:
    """Every match of every document checked against all the others (leave-one-out)."""
    retriever = InMemoryRetriever(docs.values(), settings.retrieval)
    pairs: list[Pair] = []
    for doc_id, doc in docs.items():
        exclude = frozenset({doc_id})
        result = check_document(doc, retriever, settings, exclude)
        common = set(result.stats.common_sentences)
        flagged = {
            name: boilerplate_matches(
                doc, result.matches, retriever.document, common, make(settings)
            )
            for name, make in ENGINE_CONFIGS.items()
        }
        sources: defaultdict[int, set[str]] = defaultdict(set)
        for m in result.matches:
            sources[m.check_sentence].add(m.source_id)
        for m in result.matches:
            q = doc.sentences[m.check_sentence]
            src = retriever.document(m.source_id).sentences[m.source_sentence]
            pairs.append(
                Pair(
                    check_id=doc_id,
                    match=m,
                    kind=kind(q, src),
                    sentence_df=retriever.sentence_df(q.sent_hash, exclude),
                    match_df=len(sources[m.check_sentence]),
                    length=len(q.tokens),
                    engine_boilerplate=frozenset(
                        name
                        for name, keys in flagged.items()
                        if (m.check_sentence, m.source_id) in keys
                    ),
                )
            )
    return pairs


def scores(r: Run, keep: Filter, settings: Settings) -> dict[str, CheckStats]:
    by_doc: defaultdict[str, list[Match]] = defaultdict(list)
    for p in r.pairs:
        if keep(p):
            by_doc[p.check_id].append(p.match)
    zones = matched_zones(settings)
    out = {}
    for doc_id, doc in r.docs.items():
        matches = by_doc.get(doc_id, [])
        out[doc_id] = score(
            doc, matches, merge_passages(matches, settings.align), (), zones, settings
        )
    return out


# ----------------------------------------------------------------------------- output


def _pct(x: float) -> str:
    return f"{100 * x:.2f}%"


def _length_bin(n: int) -> str:
    return "8-10" if n <= 10 else "11-15" if n <= 15 else "16-25" if n <= 25 else "> 25"


def _df_bin(n: int) -> str:
    return str(n) if n < 3 else "3-4" if n < 5 else "≥ 5"


def pair_label(r: Run, p: Pair, labels: PairLabels) -> str | None:
    """Owner label of a cross-check pair (token overlap, either direction)."""
    m = p.match
    q = r.docs[p.check_id].sentences[m.check_sentence]
    src = r.docs[m.source_id].sentences[m.source_sentence]
    return labels.label_of(p.check_id, q, m.source_id, src)


FALSE_ALARM_PAIR = 0.05  # criterion 10: a sample pair above this share must be labelled chep


def render_by_label(r: Run, labels: PairLabels, settings: Settings) -> str:
    """Each filter against the owner labels: chep pairs it drops (lost copying), khuon pairs it
    drops, and what criterion 10 sees once the chep pairs are left out (false alarms only)."""
    lab = {id(p): pair_label(r, p, labels) for p in r.pairs}
    total = Counter(lab.values())

    def is_chep(p: Pair) -> bool:
        return lab[id(p)] == CHEP

    def not_chep(p: Pair) -> bool:
        return lab[id(p)] != CHEP

    chep_all = scores(r, is_chep, settings)
    chep_words = sum(x.matched_words for x in chep_all.values())
    out = [
        "\n### Bộ lọc theo nhãn chủ dự án\n\n",
        f"Cặp câu: {total[CHEP]} `chep`, {total[KHUON]} `khuon`, {total[None]} chưa nhãn. "
        "`Báo oan` = tỷ lệ trùng của mẫu chỉ tính cặp **không** phải `chep` còn lại sau lọc "
        "(trung vị: tiêu chí 10, cần < 1%). `Cặp mẫu oan` = cặp (bài, nguồn) > "
        f"{_pct(FALSE_ALARM_PAIR)} mà phần `chep` < một nửa (tiêu chí 10, cần 0). "
        "`Từ chep giữ` = từ trùng của cặp `chep` còn lại / không lọc.\n\n",
        "| Bộ lọc | chep bỏ | khuon bỏ | chưa nhãn bỏ | Từ chep giữ | Báo oan trung vị "
        "| Báo oan lớn nhất | Mẫu báo oan > 1% | Cặp mẫu oan > 5% |\n",
        "|---|---|---|---|---|---|---|---|---|\n",
    ]
    for name, keep in VARIANTS.items():
        dropped = Counter(lab[id(p)] for p in r.pairs if not keep(p))
        kept_all = scores(r, keep, settings)
        kept_chep = scores(r, _all(keep, is_chep), settings)
        false = scores(r, _all(keep, not_chep), settings)
        cov = [x.word_coverage for x in false.values()]
        bad = 0
        for doc_id, st in kept_all.items():
            chep_by = {x.source_id: x.coverage for x in kept_chep[doc_id].sources}
            bad += sum(
                x.coverage > FALSE_ALARM_PAIR and chep_by.get(x.source_id, 0.0) < x.coverage / 2
                for x in st.sources
            )
        kept_words = sum(x.matched_words for x in kept_chep.values())
        out.append(
            f"| {name} | {dropped[CHEP]} | {dropped[KHUON]} | {dropped[None]} "
            f"| {_pct(kept_words / chep_words) if chep_words else '-'} "
            f"| {_pct(statistics.median(cov))} | {_pct(max(cov))} | {sum(c > 0.01 for c in cov)} "
            f"| {bad} |\n"
        )
    return "".join(out)


def render(r: Run, settings: Settings, labels: PairLabels | None = None) -> str:
    out = [
        f"{len(r.docs)} mẫu qua cổng, so chéo leave-one-out "
        f"(mỗi mẫu với {len(r.docs) - 1} mẫu còn lại). "
        f"Bị cổng từ chối: {', '.join(f'{i} {c}' for i, c in r.rejected.items()) or '-'}.\n",
        f"Thời gian: dựng chỉ mục {r.seconds['index']:.1f} s, {len(r.docs)} lần check "
        f"{r.seconds['checks']:.2f} s.\n\n",
        "### Bộ lọc: tỷ lệ trùng của từng mẫu\n\n",
        "`df câu` = số tài liệu kho khác (không tính chính mẫu) có câu giống hệt sau chuẩn hóa "
        "(đúng như `sentence_df` của engine); `df khớp` = số tài liệu kho khác có câu khớp với "
        "câu bài (sim ≥ 0.70), không bị tiêu đề dính vào đầu câu làm lệch; `≥ t` = bỏ các câu "
        "đó (khỏi tử số, vẫn ở mẫu số). Loại khuôn mẫu, theo thứ tự ưu tiên (mục lục, cảm ơn, bước "
        "use-case, tiêu đề, trường use-case): `mục lục` = câu bài hoặc câu nguồn có dấu chấm "
        "dẫn; `cảm ơn / cam đoan` = câu bài chứa cụm đó; "
        "`bước use-case` = câu bài ≤ 25 token bắt đầu bằng (số thứ tự +) Hệ thống / Admin / "
        "Người dùng / Khách hàng / Nhân viên / Tác nhân… + động từ của bước (hiển thị, kiểm tra, "
        "chọn, nhập, yêu cầu, lưu…), hoặc chứa use-case / luồng sự kiện / "
        "điều kiện trước-sau; `tiêu đề` = câu bài hoặc câu nguồn ≤ 20 token, đánh số / "
        "`Chương` / toàn chữ hoa, không dấu kết câu. `Từ trùng` = tổng từ trùng của mọi mẫu. "
        "`Cặp mẫu` = cặp (bài, nguồn) theo phần của nguồn đó.\n\n",
        "| Bộ lọc | Cặp câu | Từ trùng | Trung vị | Trung bình | Lớn nhất | Mẫu > 2% | Mẫu > 5% "
        "| Cặp mẫu > 2% | Cặp mẫu > 5% |\n",
        "|---|---|---|---|---|---|---|---|---|---|\n",
    ]
    tables: dict[str, dict[str, CheckStats]] = {}
    for name, keep in VARIANTS.items():
        st = scores(r, keep, settings)
        tables[name] = st
        cov = [s.word_coverage for s in st.values()]
        pair_shares = [src.coverage for s in st.values() for src in s.sources]
        out.append(
            f"| {name} | {sum(1 for p in r.pairs if keep(p))} "
            f"| {sum(x.matched_words for x in st.values())} | {_pct(statistics.median(cov))} "
            f"| {_pct(statistics.mean(cov))} | {_pct(max(cov))} | {sum(c > 0.02 for c in cov)} "
            f"| {sum(c > 0.05 for c in cov)} | {sum(x > 0.02 for x in pair_shares)} "
            f"| {sum(x > 0.05 for x in pair_shares)} |\n"
        )

    columns = (
        "df câu ≥ 5 (hiện tại)",
        "khuôn mẫu (4 loại trên)",
        "khuôn mẫu + df khớp ≥ 5",
        "khuôn mẫu + df khớp ≥ 3",
        "khuôn mẫu + df khớp ≥ 2",
    )
    out.append("\n### Tỷ lệ trùng theo mẫu\n\n")
    out.append(
        "| Mẫu | Từ hợp lệ | Không lọc | Hiện tại (df câu ≥ 5) | Khuôn mẫu | + df khớp ≥ 5 "
        "| + df khớp ≥ 3 | + df khớp ≥ 2 | Nguồn > 1% (khuôn mẫu) |\n"
    )
    out.append("|---|---|---|---|---|---|---|---|---|\n")
    for doc_id in r.docs:
        base = tables["không lọc"][doc_id]
        top = ", ".join(
            f"{s.source_id} {_pct(s.coverage)}"
            for s in tables["khuôn mẫu (4 loại trên)"][doc_id].sources
            if s.coverage > 0.01
        )
        cells = " | ".join(_pct(tables[c][doc_id].word_coverage) for c in columns)
        out.append(
            f"| {doc_id} | {base.eligible_words} | {_pct(base.word_coverage)} | {cells} "
            f"| {top or '-'} |\n"
        )

    out.append(
        "\n### Vùng không so / tổng token (`excluded_ratio`, cờ `high_exclusion` khi tổng > "
        f"{_pct(settings.scoring.high_exclusion_above)})\n\n"
    )
    excluded_zones = [z for z in Zone if z not in matched_zones(settings)]
    names = " | ".join(z.value for z in excluded_zones)
    out.append(f"| Mẫu | Token | {names} | Tổng | Cờ |\n")
    out.append("|---|---|" + "---|" * len(excluded_zones) + "---|---|\n")
    for doc_id, doc in r.docs.items():
        stats = tables["không lọc"][doc_id]
        ratio = stats.excluded_ratio
        zone_cells = " | ".join(_pct(ratio.get(z.value, 0.0)) for z in excluded_zones)
        out.append(
            f"| {doc_id} | {doc.stats.tokens} | {zone_cells} | {_pct(sum(ratio.values()))} "
            f"| {'high_exclusion' if stats.high_exclusion else '-'} |\n"
        )

    def counts(title: str, key: Callable[[Pair], str], order: Sequence[str]) -> None:
        c: Counter[str] = Counter(key(p) for p in r.pairs)
        out.append(f"\n**{title}** (mọi cặp câu, không lọc)\n\n| | Cặp câu |\n|---|---|\n")
        for k in order:
            if c[k]:
                out.append(f"| {k} | {c[k]} |\n")

    counts("Theo nhãn", lambda p: p.match.label.value, ["verbatim", "near_verbatim"])
    counts(
        "Theo độ dài câu bài (token)",
        lambda p: _length_bin(p.length),
        ["8-10", "11-15", "16-25", "> 25"],
    )
    counts("Theo `df câu`", lambda p: _df_bin(p.sentence_df), ["0", "1", "2", "3-4", "≥ 5"])
    counts("Theo `df khớp`", lambda p: _df_bin(p.match_df), ["1", "2", "3-4", "≥ 5"])
    counts("Theo loại khuôn mẫu", lambda p: p.kind, KINDS)
    found = label_passages(r.pairs)
    sizes: Counter[str] = Counter(
        "1" if x.size == 1 else "2" if x.size == 2 else "3-5" if x.size <= 5 else "> 5"
        for x in found
    )
    out.append(
        f"\n**Đoạn để gắn nhãn** (cặp câu hai chiều gộp, câu cách ≤ {PASSAGE_GAP}): "
        f"{len(found)} đoạn\n\n| Số câu | Đoạn |\n|---|---|\n"
    )
    for k in ("> 5", "3-5", "2", "1"):
        if sizes[k]:
            out.append(f"| {k} | {sizes[k]} |\n")
    if labels is not None:
        out.append(render_by_label(r, labels, settings))
    return "".join(out)


PASSAGE_GAP = 2  # check sentences: owner's grouping rule for labelling (2026-12-04)


@dataclass(frozen=True, slots=True)
class LabelPassage:
    """Sentence pairs of check sample ``a`` matched in source sample ``b``: (a index, b index)."""

    a: str
    b: str
    links: tuple[tuple[int, int], ...]

    @property
    def size(self) -> int:
        """Check sentences."""
        return len({i for i, _ in self.links})


def _id_key(doc_id: str) -> tuple[int, str]:
    digits = doc_id[1:]
    return (int(digits), doc_id) if digits.isdigit() else (0, doc_id)


def label_passages(pairs: Sequence[Pair], gap: int = PASSAGE_GAP) -> list[LabelPassage]:
    """Matches per (check sample, source sample), chained while check sentences are at most
    ``gap`` apart, wherever the source sentences are (how the report shows passages); largest
    first, then by ids. Both directions of a pair of samples are listed."""
    links: defaultdict[tuple[str, str], set[tuple[int, int]]] = defaultdict(set)
    for p in pairs:
        links[(p.check_id, p.match.source_id)].add(
            (p.match.check_sentence, p.match.source_sentence)
        )
    out: list[LabelPassage] = []
    for (a, b), found in links.items():
        chain: list[tuple[int, int]] = []
        for i, j in sorted(found):
            if chain and i - chain[-1][0] > gap:
                out.append(LabelPassage(a, b, tuple(chain)))
                chain = []
            chain.append((i, j))
        out.append(LabelPassage(a, b, tuple(chain)))
    return sorted(out, key=lambda x: (-x.size, _id_key(x.a), _id_key(x.b), x.links[0]))


def link_labels(
    ps: LabelPassage, docs: dict[str, IndexedDocument], labels: PairLabels
) -> list[str | None]:
    """Label of every sentence pair of the passage, None where there is none."""
    a, b = docs[ps.a].sentences, docs[ps.b].sentences
    return [labels.label_of(ps.a, a[i], ps.b, b[j]) for i, j in ps.links]


def known_label(ps: LabelPassage, docs: dict[str, IndexedDocument], labels: PairLabels) -> str:
    """The label every link of the passage already has, "" if one has none or they differ."""
    found = set(link_labels(ps, docs, labels))
    only = found.pop() if len(found) == 1 else None
    return only or ""


def passage_draft(
    ps: LabelPassage, docs: dict[str, IndexedDocument], drafts: Drafts
) -> Draft | None:
    """The draft most links of the passage have, None when none has one."""
    a, b = docs[ps.a].sentences, docs[ps.b].sentences
    found = [drafts.draft_of(ps.a, a[i], ps.b, b[j]) for i, j in ps.links]
    votes = Counter((d.proposal, d.confidence, d.reason) for d in found if d is not None)
    if not votes:
        return None
    proposal, confidence, reason = votes.most_common(1)[0][0]
    return next(
        d for d in found if d is not None and (d.proposal, d.confidence, d.reason) == (
            proposal, confidence, reason
        )
    )  # fmt: skip


def review_order(known: Sequence[str], drafts: Sequence[Draft | None]) -> list[int]:
    """Passage indices: empty cells first, the least sure first (no draft, then thap, vua,
    cao), then the filled ones; ties keep the passage order."""

    def key(n: int) -> tuple[int, int, int]:
        if known[n]:
            return (1, 0, n)
        d = drafts[n]
        return (0, -1 if d is None else CONFIDENCE.index(d.confidence), n)

    return sorted(range(len(known)), key=key)


def drafts_from(
    text: str, found: Sequence[LabelPassage], docs: dict[str, IndexedDocument]
) -> list[Draft]:
    """Rows ``passage id <TAB> de_xuat <TAB> do_chac <TAB> ly_do`` (ids of this run) moved onto
    every sentence pair of the passage."""
    by_id = {f"D{n:03d}": ps for n, ps in enumerate(found, start=1)}
    rows: list[Draft] = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        pid, proposal, confidence, reason = line.split("\t")
        if pid not in by_id:
            raise StalePassagesError(f"passage {pid} is not in this run")
        ps = by_id[pid]
        for i, j in ps.links:
            a = Side.of(ps.a, i, docs[ps.a].sentences[i])
            b = Side.of(ps.b, j, docs[ps.b].sentences[j])
            rows.append(Draft(a, b, proposal, confidence, reason.strip(), pid))
    return rows


def _pages(sentences: Sequence[IndexedSentence]) -> str:
    pages = sorted({s.page for s in sentences})
    return str(pages[0]) if len(pages) == 1 else f"{pages[0]}-{pages[-1]}"


def render_passages(r: Run, labels: PairLabels | None = None, drafts: Drafts | None = None) -> str:
    """Passages with text, for the owner to label chep / khuon; labels already given per
    sentence pair are filled in. Empty cells come first, with the agent's draft (``de_xuat``,
    ``do_chac``, ``ly_do``) under them, the least sure first. Git-ignored file; never logged."""
    found = label_passages(r.pairs)
    labels = labels or PairLabels([], PIPELINE_VERSION)
    drafts = drafts or Drafts([], PIPELINE_VERSION)
    known = [known_label(ps, r.docs, labels) for ps in found]
    proposed = [passage_draft(ps, r.docs, drafts) if not k else None for ps, k in zip(
        found, known, strict=True
    )]  # fmt: skip
    out = [
        "# Đoạn trùng của so chéo (CÓ CHỮ, không commit)\n\n",
        f"{len(found)} đoạn ({sum(1 for k in known if not k)} ô trống): bài kiểm tra → "
        f"nguồn, nối khi câu của bài kiểm tra cách nhau ≤ {PASSAGE_GAP}, câu nguồn ở đâu cũng "
        "được (như báo cáo). Hai chiều của một cặp mẫu là hai đoạn. Sắp theo số câu giảm dần.\n",
        "Ô đã điền là nhãn có sẵn của mọi cặp câu trong đoạn (eval/labels/); ô trống: có cặp "
        "chưa nhãn hoặc nhãn trái nhau.\n",
        "Nhãn: `chep` = chép chữ, phải báo (kể cả kiến thức phổ biến, chép chung từ nguồn ngoài); "
        "`khuon` = văn khuôn mẫu (tiêu đề, mục lục, bước use case, cảm ơn…).\n",
        "Loại (luật của script, chỉ để tham khảo) đếm theo cặp câu.\n",
        "Ô trống đứng đầu, kèm nhãn nháp của agent (`de_xuat`, `do_chac` thap / vua / cao, "
        "`ly_do`), ô ít chắc nhất trước; nháp không phải nhãn: chỉ ô `nhãn` được đọc. "
        "Mã đoạn `D…` giữ theo số câu giảm dần.\n\n",
    ]
    for index in review_order(known, proposed):
        n, ps, label = index + 1, found[index], known[index]
        a_doc, b_doc = r.docs[ps.a], r.docs[ps.b]
        a_sents = [a_doc.sentences[i] for i in sorted({i for i, _ in ps.links})]
        b_sents = [b_doc.sentences[j] for j in sorted({j for _, j in ps.links})]
        kinds = Counter(kind(a_doc.sentences[i], b_doc.sentences[j]) for i, j in ps.links)
        kind_text = ", ".join(f"{k} {kinds[k]}" for k in KINDS if kinds[k])
        out.append(
            f"## D{n:03d} · {ps.a} tr. {_pages(a_sents)} → {ps.b} tr. {_pages(b_sents)} · "
            f"{ps.size} câu · {kind_text}\n\n"
            f"nhãn (chep / khuon): {label or '____'}\n\n"
        )
        if (d := proposed[index]) is not None:
            out.append(f"de_xuat: {d.proposal} · do_chac: {d.confidence} · ly_do: {d.reason}\n\n")
        per_link = Counter(link_labels(ps, r.docs, labels))
        if not label and None not in per_link:
            mixed = ", ".join(f"{k} {per_link[k]}" for k in LABELS if per_link[k])
            out.append(f"Nhãn theo cặp câu đã có: {mixed}. Để trống thì giữ nguyên.\n\n")
        out.append(f"**{ps.a}:**\n\n" + "".join(f"- {s.text}\n" for s in a_sents) + "\n")
        out.append(f"**{ps.b}:**\n\n" + "".join(f"- {s.text}\n" for s in b_sents) + "\n")
    return "".join(out)


_PASSAGE_HEAD = re.compile(r"^## (D\d+) · (S\d+) tr\. [\d-]+ [↔→] (S\d+) tr\. [\d-]+ · (\d+) câu")
_LABEL_CELL = re.compile(r"^nhãn \(chep / khuon\): *(\S*) *$")


class StalePassagesError(ValueError):
    """The labelled passages file does not match the passages of this run."""


class ConflictingLabelsError(StalePassagesError):
    """One sentence pair gets ``chep`` from a passage and ``khuon`` from another (the two
    directions of a pair of samples are two passages)."""


def read_passage_labels(text: str) -> list[tuple[str, str, str, int, str]]:
    """(passage id, a, b, size, label) of a labelled passages file, in file order."""
    out: list[tuple[str, str, str, int, str]] = []
    head: tuple[str, str, str, int] | None = None
    for line in text.splitlines():
        if m := _PASSAGE_HEAD.match(line):
            head = (m[1], m[2], m[3], int(m[4]))
        elif head and (cell := _LABEL_CELL.match(line)):
            out.append((*head, cell[1]))
            head = None
    return out


def labels_from_passages(
    found: Sequence[LabelPassage],
    labelled: Sequence[tuple[str, str, str, int, str]],
    docs: dict[str, IndexedDocument],
    labels: PairLabels | None = None,
    *,
    keep_existing: bool = False,
) -> list[PairLabel]:
    """Passage labels moved onto every sentence pair of the passage. The passages must be the
    ones the labelled file was rendered from: same ids, samples and sizes, in any order (the
    file lists empty cells first). An empty cell is allowed only where ``labels`` already has
    every pair of the passage (kept as is).

    ``keep_existing``: only pairs ``labels`` has no label for get a row, so a label already
    given is never changed; ``label_disagreements`` lists where the file says otherwise."""
    by_id = {pid: (a, b, size, label) for pid, a, b, size, label in labelled}
    ids = [f"D{n:03d}" for n in range(1, len(found) + 1)]
    if len(by_id) != len(labelled) or set(by_id) != set(ids):
        raise StalePassagesError(f"{len(labelled)} labelled passages, {len(found)} in this run")
    rows: list[PairLabel] = []
    for pid, ps in zip(ids, found, strict=True):
        a, b, size, label = by_id[pid]
        if (a, b, size) != (ps.a, ps.b, ps.size):
            raise StalePassagesError(f"passage {pid} differs from the labelled file")
        if label not in LABELS:
            if labels is not None and None not in link_labels(ps, docs, labels):
                continue
            raise StalePassagesError(f"passage {pid} has no label")
        for i, j in ps.links:
            x, y = docs[a].sentences[i], docs[b].sentences[j]
            if keep_existing and labels is not None and labels.label_of(a, x, b, y) is not None:
                continue
            rows.append(PairLabel(Side.of(a, i, x), Side.of(b, j, y), label, pid))
    by_pair: defaultdict[frozenset[tuple[str, int, int]], set[tuple[str, str]]] = defaultdict(set)
    for r in rows:
        pair = frozenset((x.doc_id, x.first, x.last) for x in (r.a, r.b))
        by_pair[pair].add((r.passage, r.label))
    clashes = sorted(
        {pid for given in by_pair.values() if len({lb for _, lb in given}) > 1 for pid, _ in given}
    )
    if clashes:
        raise ConflictingLabelsError(f"opposite labels on a sentence pair: {', '.join(clashes)}")
    return rows


def label_disagreements(
    found: Sequence[LabelPassage],
    labelled: Sequence[tuple[str, str, str, int, str]],
    docs: dict[str, IndexedDocument],
    labels: PairLabels,
) -> dict[frozenset[tuple[str, int, int]], set[tuple[str, str]]]:
    """Sentence pairs whose labels disagree, each with every (passage id, label) given to it:
    the label ``labels`` already has (passage ``""``) and the filled cells of the file. Ids
    of this run; no text."""
    given = {pid: label for pid, _, _, _, label in labelled}
    by_pair: defaultdict[frozenset[tuple[str, int, int]], set[tuple[str, str]]] = defaultdict(set)
    for n, ps in enumerate(found, start=1):
        pid = f"D{n:03d}"
        for i, j in ps.links:
            x, y = docs[ps.a].sentences[i], docs[ps.b].sentences[j]
            key = frozenset({(ps.a, x.positions[0], x.positions[-1]),
                             (ps.b, y.positions[0], y.positions[-1])})  # fmt: skip
            if (old := labels.label_of(ps.a, x, ps.b, y)) is not None:
                by_pair[key].add(("", old))
            if given.get(pid) in LABELS:
                by_pair[key].add((pid, given[pid]))
    return {k: v for k, v in by_pair.items() if len({lb for _, lb in v}) > 1}


def render_pairs(r: Run) -> str:
    """Every pair with text, for the owner to label. Git-ignored file; never logged."""
    out = ["# Cặp câu của so chéo (CÓ CHỮ, không commit)\n\n"]
    out.append(
        "Cột nhãn để chủ dự án điền: cam đoan / cảm ơn / viết tắt / code / tiêu đề / "
        "phổ biến / trùng thật.\n\n"
    )
    for p in sorted(r.pairs, key=lambda p: (int(p.check_id[1:]), p.match.check_sentence)):
        m = p.match
        q = r.docs[p.check_id].sentences[m.check_sentence]
        s = r.docs[m.source_id].sentences[m.source_sentence]
        tags = [m.label.value, p.kind, f"df câu {p.sentence_df}", f"df khớp {p.match_df}"]
        tags.append(f"{p.length} tok")
        out.append(
            f"- **{p.check_id} tr. {q.page} ↔ {m.source_id} tr. {s.page}** · {m.sim:.2f} · "
            f"{', '.join(tags)} · nhãn: ____\n  - Bài: {q.text}\n  - Nguồn: {s.text}\n"
        )
    return "".join(out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="leave-one-out cross-check of the samples")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--cache", type=Path, default=Path("storage/cache/index"))
    parser.add_argument("--out", type=Path, default=Path("eval/out"))
    parser.add_argument(
        "--labels-from",
        type=Path,
        help="labelled passages file: move its labels onto sentence pairs (--labels)",
    )
    parser.add_argument(
        "--keep-existing",
        action="store_true",
        help="with --labels-from: label only pairs that have none; list disagreements",
    )
    parser.add_argument("--labels", type=Path, default=DEFAULT_PATH)
    parser.add_argument(
        "--drafts-from",
        type=Path,
        help="agent drafts (passage id, de_xuat, do_chac, ly_do; TSV): store them per sentence "
        "pair (--drafts)",
    )
    parser.add_argument("--drafts", type=Path, default=DRAFTS_PATH)
    args = parser.parse_args(argv)
    labelled = (
        read_passage_labels(args.labels_from.read_text(encoding="utf-8"))
        if args.labels_from
        else None
    )
    try:
        files = sample_files(args.samples, args.ids)
    except UnknownSamplesError as exc:
        log.error("samples_without_id", count=exc.count)
        return EXIT_UNKNOWN_SAMPLES
    settings = Settings()
    r = run(files, settings, args.cache)
    labels = read_labels(args.labels) if args.labels.exists() else None
    if labels is not None and labels.version != PIPELINE_VERSION:
        log.warning("labels_from_other_version", labels=labels.version, now=PIPELINE_VERSION)
    drafts = read_drafts(args.drafts) if args.drafts.exists() else None
    if args.drafts_from:
        new_drafts = drafts_from(
            args.drafts_from.read_text(encoding="utf-8"), label_passages(r.pairs), r.docs
        )
        draft_rows = merge_drafts(drafts or Drafts([], PIPELINE_VERSION), new_drafts)
        write_drafts(args.drafts, draft_rows, PIPELINE_VERSION)
        log.info("drafts_written", pairs=len(draft_rows))
        return EXIT_OK
    if labelled is not None:
        found = label_passages(r.pairs)
        if args.keep_existing:
            old = labels or PairLabels([], PIPELINE_VERSION)
            for given in label_disagreements(found, labelled, r.docs, old).values():
                log.warning(
                    "labels_disagree_kept_existing",
                    labels=sorted(given),
                    hint="'' = label already in the labels file, kept",
                )
        try:
            new = labels_from_passages(
                found, labelled, r.docs, labels, keep_existing=args.keep_existing
            )
        except ConflictingLabelsError as exc:
            log.error("conflicting_labels", detail=str(exc), hint="same label on these passages")
            return EXIT_CONFLICTING_LABELS
        rows = merge_labels(labels or PairLabels([], PIPELINE_VERSION), new)
        write_labels(args.labels, rows, PIPELINE_VERSION)
        log.info("labels_written", passages=len(labelled), pairs=len(rows))
        return EXIT_OK
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "cross_check.md").write_text(render(r, settings, labels), encoding="utf-8")
    (args.out / "cross_check_pairs.md").write_text(render_pairs(r), encoding="utf-8")
    (args.out / "cross_check_passages.md").write_text(
        render_passages(r, labels, drafts), encoding="utf-8"
    )
    log.info(
        "cross_check_done",
        samples=len(r.docs),
        rejected=len(r.rejected),
        pairs=len(r.pairs),
        seconds={k: round(v, 2) for k, v in r.seconds.items()},
    )
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
