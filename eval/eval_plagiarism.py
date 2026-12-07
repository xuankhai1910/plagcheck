"""Precision / recall on the synthetic plagiarism set (``make eval-plag``, PLAN M2 task 10).

Every PDF of ``make plag-set`` is checked like a submitted document (``extract`` + index, never
the cache) against the 22-sample corpus; the retriever state must not change. The document's
text is regenerated from the indexed samples and the seed, checked against the truth's
pipeline version and token hash, then aligned token by token with the re-extracted document
(segmentation may merge or split sentences). The set also depends on matching (shared and
common sentences choose the sources): it is rebuilt with the truth's ``generator_align``, so
an alignment change is measured on the same PDFs.

Definitions (DECISIONS 2026-12-04, TẠM), over truth sentences of >= ``min_sentence_tokens``:
  owner      each check token belongs to its best counted match (highest sim, then source id),
             as in scoring
  detected   >= 50% of a copied sentence's tokens are owned by a match to one of its sources
  found      the same with a match to any source (source-correct = detected / found)
  page       a detected sentence whose owning matches point at a source sentence on a truth
             source page, or at a sentence identical to its source (a sample may repeat a
             passage: S27)
  reported   a check sentence with at least one owned token; labelled by the truth sentence of
             most of its owned (highlighted) tokens, or of all its tokens when none is aligned
             (a window match highlights only part of a merged sentence); correct when that is a
             copied sentence and the owner of most of its owned tokens is one of its sources
  original   a reported check sentence labelled original is looked up in the owner's labels
             (eval/labels/, DECISIONS 2026-12-04): the pair (held-out sentence, source sentence
             of the match owning most of its tokens) labelled ``chep`` is a correct catch (the
             held-out sample really shares that text with the corpus); ``khuon`` or no label
             is a false alarm (rate over all original sentences); unlabelled ones are listed
             for the owner in ``eval/out/eval_plag_unlabelled.md`` (WITH TEXT, git-ignored)
  coverage   engine word_coverage minus the share of eligible words that come from copied
             sentences (the engine counts LCS offsets only, so edits read low by design)
One set per seed of ``Settings.evaluation.plag_seeds`` (``eval/datasets/plag/<seed>/``). Per seed
and copy type, recall is pooled over the type's documents of that seed; criterion 6 of PLAN M2
(DECISIONS 2026-12-07) takes the mean and the lowest of the per-seed mixed recalls.

Counts by document id only in ``eval/out/eval_plag.md``; logs carry counts. Docker image only.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog

from eval.gate_check import EXIT_UNKNOWN_SAMPLES, UnknownSamplesError, sample_files
from eval.make_plagiarism import (
    COPY_TYPES,
    ORIGINAL,
    SEED,
    DocSpec,
    SpecSentence,
    Split,
    align,
    build_specs,
    extract,
    load_samples,
)
from eval.pair_labels import (
    CHEP,
    DEFAULT_PATH,
    LABELS,
    PairLabel,
    PairLabels,
    Side,
    merge_labels,
    read_labels,
    write_labels,
)
from plagcheck.config import AlignSettings, Settings
from plagcheck.engine.models import Match
from plagcheck.engine.pipeline import PIPELINE_VERSION, check_document
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.engine.scoring import counted

log = structlog.get_logger()
EXIT_OK, EXIT_STALE, EXIT_CRITERION_6 = 0, 3, 5
DETECTED_SHARE = 0.5
SHORT = 12  # shared runs of >= 12 tokens always share a fingerprint (k = 5, w = 8)


class StaleSetError(Exception):
    """The truth does not belong to this pipeline version / generated text: rerun plag-set."""


@dataclass(slots=True)
class DocResult:
    doc_id: str
    copy_type: str
    copied: int = 0  # copied truth sentences >= minimum tokens
    detected: int = 0
    found: int = 0
    page_ok: int = 0
    originals: int = 0
    common_originals: int = 0
    reported: int = 0
    correct: int = 0
    false_alarms: int = 0
    false_alarms_common: int = 0
    caught_originals: int = 0  # reported originals whose pair is labelled chep (correct)
    unlabelled: list[tuple[tuple[str, int], tuple[str, int]]] = field(default_factory=list)
    unlabelled_reported: int = 0
    engine_coverage: float = 0.0
    truth_coverage: float = 0.0
    passages_detected: int = 0
    passages: int = 0
    missed: list[dict[str, object]] = field(default_factory=list)  # counts only
    false_alarm_kinds: Counter[str] = field(default_factory=Counter)

    @property
    def coverage_error(self) -> float:
        return self.engine_coverage - self.truth_coverage


def owners(
    matches: Sequence[Match],
    common: Sequence[int],
    boilerplate: Sequence[tuple[int, str]] = (),
) -> dict[tuple[int, int], Match]:
    """Best counted match of every matched check token, as in ``scoring.score``."""
    owner: dict[tuple[int, int], Match] = {}
    for m in sorted(counted(matches, common, boilerplate), key=lambda m: (-m.sim, m.source_id)):
        for offset in m.matched:
            owner.setdefault((m.check_sentence, offset), m)
    return owner


def original_label(
    s: SpecSentence, top: Match, labels: PairLabels, split: Split
) -> tuple[str | None, tuple[tuple[str, int], tuple[str, int]]]:
    """Owner label of (held-out sentence of original ``s``, source sentence of ``top``)."""
    assert s.held is not None
    held_id, i = s.held
    source = (top.source_id, top.source_sentence)
    held = split.held[held_id].sentences[i]
    src = split.corpus[top.source_id].sentences[top.source_sentence]
    return labels.label_of(held_id, held, top.source_id, src), ((held_id, i), source)


def evaluate(
    spec: DocSpec,
    truth: dict[str, object],
    pdf: Path,
    split: Split,
    settings: Settings,
    labels: PairLabels | None = None,
) -> DocResult:
    if truth["pipeline_version"] != PIPELINE_VERSION or truth["token_sha256"] != spec.token_hash():
        raise StaleSetError(spec.doc_id)
    retriever = InMemoryRetriever(split.corpus.values(), settings.retrieval)
    before = retriever.state()
    ex = extract(pdf, spec.doc_id, settings)
    result = check_document(ex.doc, retriever, settings)
    if retriever.state() != before:
        raise AssertionError("checking changed the corpus")
    minimum = settings.align.min_sentence_tokens
    eligible = {i for i, s in enumerate(ex.doc.sentences) if len(s.tokens) >= minimum}
    owner = {
        key: m
        for key, m in owners(
            result.matches, result.stats.common_sentences, result.stats.boilerplate_matches
        ).items()
        if key[0] in eligible
    }
    al = align(spec, ex)
    back = {check: spec_key for spec_key, check in al.to_check.items()}
    sentences = spec.sentences
    rows = truth["sentences"]
    assert isinstance(rows, list)
    out = DocResult(spec.doc_id, spec.copy_type)
    labels = labels or PairLabels([], PIPELINE_VERSION)

    def page_of(m: Match) -> int:
        return split.corpus[m.source_id].sentences[m.source_sentence].page

    # Recall side: truth sentences.
    for n, s in enumerate(sentences):
        length = len(s.tokens)
        if length < minimum:
            continue
        mapped = [al.to_check[(n, k)] for k in range(length) if (n, k) in al.to_check]
        owned = [owner[c] for c in mapped if c in owner]
        if s.kind == ORIGINAL:
            out.originals += 1
            out.common_originals += s.common
            continue
        out.copied += 1
        sources = {d for d, _ in s.sources}
        right = [m for m in owned if m.source_id in sources]
        hit = len(right) >= DETECTED_SHARE * length
        out.found += len(owned) >= DETECTED_SHARE * length
        out.detected += hit
        pages = {src["page"] for src in rows[n]["sources"]}
        same = {split.corpus[d].sentences[i].tokens for d, i in s.sources}
        out.page_ok += hit and any(
            page_of(m) in pages
            or split.corpus[m.source_id].sentences[m.source_sentence].tokens in same
            for m in right
        )
        if not hit:
            out.missed.append(
                {
                    "length": length,
                    "edit_ratio": rows[n]["edit_ratio"],
                    "owned": len(owned),
                    "right_source": len(right),
                    "aligned": len(mapped),
                }
            )
    # Passages: a copied paragraph is detected when one of its sentences is.
    n = 0
    for paragraph in spec.paragraphs:
        if paragraph[0].kind != ORIGINAL:
            out.passages += 1
            hits = []
            for j in range(n, n + len(paragraph)):
                cells = [al.to_check.get((j, k)) for k in range(len(sentences[j].tokens))]
                hits.append(sum(c in owner for c in cells if c is not None))
            out.passages_detected += any(hits)
        n += len(paragraph)
    # Precision side: reported check sentences.
    copied_tokens = 0
    for si in sorted(eligible):
        size = len(ex.doc.sentences[si].tokens)
        votes = Counter(back[(si, k)][0] for k in range(size) if (si, k) in back)
        reported_votes = Counter(
            back[(si, k)][0] for k in range(size) if (si, k) in back and (si, k) in owner
        )
        votes = reported_votes or votes  # the reported (highlighted) words decide
        if votes:
            truth_n = votes.most_common(1)[0][0]
            truth_s = sentences[truth_n]
            copied_tokens += sum(
                1
                for k in range(size)
                if (si, k) in back and sentences[back[(si, k)][0]].kind != ORIGINAL
            )
        mine = [owner[(si, k)] for k in range(size) if (si, k) in owner]
        if not mine:
            continue
        out.reported += 1
        if not votes:
            out.unlabelled_reported += 1
            continue
        if truth_s.kind == ORIGINAL:
            top_match = Counter(mine).most_common(1)[0][0]
            label, pair = original_label(truth_s, top_match, labels, split)
            if label == CHEP:
                out.caught_originals += 1
                out.correct += 1
                continue
            if label is None:
                out.unlabelled.append(pair)
            out.false_alarms += 1
            out.false_alarms_common += truth_s.common
            out.false_alarm_kinds[truth_s.original_kind or "?"] += 1
            continue
        top = Counter(m.source_id for m in mine).most_common(1)[0][0]
        out.correct += top in {d for d, _ in truth_s.sources}
    eligible_words = result.stats.eligible_words
    out.engine_coverage = result.stats.word_coverage
    out.truth_coverage = copied_tokens / eligible_words if eligible_words else 0.0
    return out


# ----------------------------------------------------------------------------- report


def _pct(num: int, den: int) -> str:
    return f"{100 * num / den:.1f}% ({num}/{den})" if den else "-"


def render(results: Sequence[DocResult], seed: int = SEED) -> str:
    by_type: defaultdict[str, list[DocResult]] = defaultdict(list)
    for r in results:
        by_type[r.copy_type].append(r)

    def total(rs: Sequence[DocResult], name: str) -> int:
        return sum(int(getattr(r, name)) for r in rs)

    out = [
        f"Bộ tổng hợp: {len(results)} tài liệu, kho 22 mẫu, `PIPELINE_VERSION` {PIPELINE_VERSION}, "
        f"seed {seed}. Câu ≥ min_sentence_tokens.\n\n",
        "### Theo kiểu chép\n\n",
        "| Kiểu | Câu chép | Recall (đúng nguồn) | Tìm thấy (nguồn bất kỳ) | Đúng nguồn / tìm thấy "
        "| Đúng trang / phát hiện | Đoạn phát hiện | Câu báo | Precision |\n",
        "|---|---|---|---|---|---|---|---|---|\n",
    ]
    for t in COPY_TYPES:
        rs = by_type.get(t, [])
        out.append(
            f"| {t} | {total(rs, 'copied')} | {_pct(total(rs, 'detected'), total(rs, 'copied'))} "
            f"| {_pct(total(rs, 'found'), total(rs, 'copied'))} "
            f"| {_pct(total(rs, 'detected'), total(rs, 'found'))} "
            f"| {_pct(total(rs, 'page_ok'), total(rs, 'detected'))} "
            f"| {_pct(total(rs, 'passages_detected'), total(rs, 'passages'))} "
            f"| {total(rs, 'reported')} | {_pct(total(rs, 'correct'), total(rs, 'reported'))} |\n"
        )
    measured = [r for r in results if r.copy_type != "paraphrase"]
    out.append(
        f"\nPrecision chung (trừ viết lại ý): "
        f"{_pct(total(measured, 'correct'), total(measured, 'reported'))}; "
        f"cả 4 kiểu: {_pct(total(results, 'correct'), total(results, 'reported'))}. "
        f"Câu báo không ánh xạ được về truth: {total(results, 'unlabelled_reported')}. "
        "Câu báo là câu gốc mà cặp câu có nhãn `chep` được tính đúng.\n"
    )
    originals, commons = total(results, "originals"), total(results, "common_originals")
    fa, fa_common = total(results, "false_alarms"), total(results, "false_alarms_common")
    kinds: Counter[str] = Counter()
    for r in results:
        kinds.update(r.false_alarm_kinds)
    caught = total(results, "caught_originals")
    unlabelled = sum(len(r.unlabelled) for r in results)
    out.append(
        "\n### Câu gốc bị báo (mẫu số: mọi câu gốc)\n\n"
        f"- Câu gốc: {originals}, trong đó `common` {commons}.\n"
        f"- Bị báo: {fa + caught}. Nhãn `chep` (bắt đúng): {caught}; "
        f"báo oan: {fa} (`khuon` {fa - unlabelled}, chưa có nhãn {unlabelled}).\n"
        f"- **Báo oan trên câu gốc: {_pct(fa, originals)}**; nếu mọi câu chưa nhãn là `chep`: "
        f"{_pct(fa - unlabelled, originals)}.\n"
        f"- Báo oan trên câu `common`: {fa_common}; trên câu không `common`: {fa - fa_common}.\n"
        f"- Báo oan theo loại câu gốc: "
        f"{', '.join(f'{k} {v}' for k, v in kinds.most_common()) or '-'}.\n"
    )
    out.append(
        "\n### Theo tài liệu\n\n| Tài liệu | Kiểu | Recall | Precision | Báo oan "
        "| `word_coverage` engine | truth | sai số |\n|---|---|---|---|---|---|---|---|\n"
    )
    for r in results:
        out.append(
            f"| {r.doc_id} | {r.copy_type} | {_pct(r.detected, r.copied)} "
            f"| {_pct(r.correct, r.reported)} | {r.false_alarms} "
            f"| {100 * r.engine_coverage:.2f}% | {100 * r.truth_coverage:.2f}% "
            f"| {100 * r.coverage_error:+.2f} điểm |\n"
        )
    out.append(
        "\n### Câu chép bị bỏ sót\n\n| Kiểu | < 12 token | ≥ 12 token | Có khớp nguồn khác |\n"
    )
    out.append("|---|---|---|---|\n")
    for t in COPY_TYPES:
        missed = [m for r in by_type.get(t, []) for m in r.missed]
        short = sum(1 for m in missed if int(str(m["length"])) < SHORT)
        other = sum(1 for m in missed if int(str(m["owned"])) > int(str(m["right_source"])))
        out.append(f"| {t} | {short} | {len(missed) - short} | {other} |\n")
    edits = [float(str(m["edit_ratio"])) for r in by_type.get("light_edit", []) for m in r.missed]
    if edits:
        out.append(
            f"\nSửa vài từ bị sót: tỷ lệ sửa trung vị {100 * statistics.median(edits):.0f}% "
            f"(từ {100 * min(edits):.0f}% đến {100 * max(edits):.0f}%).\n"
        )
    return "".join(out)


def unlabelled_pairs(
    results: Sequence[DocResult],
) -> list[tuple[tuple[str, int], tuple[str, int]]]:
    """Distinct unlabelled (held-out sentence, source sentence) pairs, in a stable order."""
    return sorted({pair for r in results for pair in r.unlabelled})


def render_unlabelled(results: Sequence[DocResult], split: Split) -> str:
    """Pairs to label, WITH TEXT: git-ignored file, never logged."""
    pairs = unlabelled_pairs(results)
    out = [
        "# Câu gốc bị báo mà cặp câu chưa có nhãn (CÓ CHỮ, không commit)\n\n",
        f"{len(pairs)} cặp: câu của mẫu giữ ngoài → câu nguồn trong kho. Nhãn `chep` / `khuon` "
        "như so chéo; chuyển vào eval/labels/ bằng `make eval-plag-labels`.\n\n",
    ]
    for n, ((h, i), (d, j)) in enumerate(pairs, start=1):
        held, src = split.held[h].sentences[i], split.corpus[d].sentences[j]
        out.append(
            f"## U{n:02d} · {h} #{i} tr. {held.page} → {d} #{j} tr. {src.page}\n\n"
            "nhãn (chep / khuon): ____\n\n"
            f"- {h}: {held.text}\n- {d}: {src.text}\n\n"
        )
    return "".join(out)


_UNLABELLED_HEAD = re.compile(r"^## (U\d+) · (S\d+) #(\d+) tr\. \d+ → (S\d+) #(\d+)")
_LABEL_CELL = re.compile(r"^nhãn \(chep / khuon\): *(\S*) *$")


def labels_from_unlabelled(text: str, split: Split) -> list[PairLabel]:
    """Rows of a filled ``eval_plag_unlabelled.md``; empty cells are skipped."""
    rows: list[PairLabel] = []
    head: re.Match[str] | None = None
    for line in text.splitlines():
        if m := _UNLABELLED_HEAD.match(line):
            head = m
        elif head and (cell := _LABEL_CELL.match(line)):
            if cell[1] in LABELS:
                h, i, d, j = head[2], int(head[3]), head[4], int(head[5])
                a = Side.of(h, i, split.held[h].sentences[i])
                rows.append(
                    PairLabel(a, Side.of(d, j, split.corpus[d].sentences[j]), cell[1], head[1])
                )
            head = None
    return rows


@dataclass(frozen=True, slots=True)
class SeedStats:
    """Per-seed numbers of one copy type (recall pooled over the type's documents)."""

    seed: int
    copied: int
    detected: int
    found: int
    reported: int
    correct: int

    @property
    def recall(self) -> float:
        return self.detected / self.copied if self.copied else 0.0

    @property
    def source_correct(self) -> float:
        return self.detected / self.found if self.found else 0.0

    @property
    def precision(self) -> float:
        return self.correct / self.reported if self.reported else 0.0


def seed_stats(seed: int, results: Sequence[DocResult], copy_type: str) -> SeedStats:
    rs = [r for r in results if r.copy_type == copy_type]
    return SeedStats(
        seed,
        sum(r.copied for r in rs),
        sum(r.detected for r in rs),
        sum(r.found for r in rs),
        sum(r.reported for r in rs),
        sum(r.correct for r in rs),
    )


def all_seeds(per_seed: dict[int, list[DocResult]], settings: Settings) -> bool:
    """True when the run covers every seed of the config: criterion 6 is defined on those only
    (a ``SEED=`` run during a task reports numbers, no verdict)."""
    return set(per_seed) == set(settings.evaluation.plag_seeds)


def criterion_6(per_seed: dict[int, list[DocResult]], settings: Settings) -> bool:
    """Mean of the per-seed mixed recalls and the lowest one (DECISIONS 2026-12-07)."""
    recalls = [seed_stats(s, rs, "mixed").recall for s, rs in per_seed.items()]
    ev = settings.evaluation
    return (
        statistics.mean(recalls) >= ev.mixed_min_mean_recall
        and min(recalls) >= ev.mixed_min_seed_recall
    )


def _rate(x: float) -> str:
    return f"{100 * x:.1f}%"


def render_seeds(per_seed: dict[int, list[DocResult]], settings: Settings) -> str:
    """Mean and lowest per-seed numbers per copy type, false alarms per seed."""
    seeds = list(per_seed)
    ev = settings.evaluation
    out = [
        f"Bộ tổng hợp: {len(seeds)} seed ({', '.join(map(str, seeds))}), mỗi seed "
        f"{len(next(iter(per_seed.values())))} tài liệu, kho 22 mẫu, `PIPELINE_VERSION` "
        f"{PIPELINE_VERSION}. Recall của một seed = câu phát hiện / câu chép của các tài liệu "
        "cùng kiểu trong seed đó; trung bình và thấp nhất lấy trên các seed.\n\n",
        "### Recall theo kiểu (mỗi seed, trung bình, thấp nhất)\n\n",
        "| Kiểu | " + " | ".join(str(s) for s in seeds) + " | Trung bình | Thấp nhất |\n",
        "|---|" + "---|" * (len(seeds) + 2) + "\n",
    ]
    for t in COPY_TYPES:
        st = [seed_stats(s, per_seed[s], t) for s in seeds]
        cells = " | ".join(f"{_rate(x.recall)} ({x.detected}/{x.copied})" for x in st)
        recalls = [x.recall for x in st]
        out.append(
            f"| {t} | {cells} | {_rate(statistics.mean(recalls))} | {_rate(min(recalls))} |\n"
        )
    out.append("\n### Đúng nguồn / tìm thấy và precision (trung bình, thấp nhất)\n\n")
    out.append("| Kiểu | Đúng nguồn TB | Đúng nguồn min | Precision TB | Precision min |\n")
    out.append("|---|---|---|---|---|\n")
    for t in COPY_TYPES:
        st = [seed_stats(s, per_seed[s], t) for s in seeds]
        sc, pr = [x.source_correct for x in st], [x.precision for x in st]
        out.append(
            f"| {t} | {_rate(statistics.mean(sc))} | {_rate(min(sc))} "
            f"| {_rate(statistics.mean(pr))} | {_rate(min(pr))} |\n"
        )
    mixed = [seed_stats(s, per_seed[s], "mixed").recall for s in seeds]
    if not all_seeds(per_seed, settings):
        verdict = f"chưa xét ({len(seeds)} / {len(ev.plag_seeds)} seed của config)"
    else:
        verdict = "ĐẠT" if criterion_6(per_seed, settings) else "**TRƯỢT**"
    out.append(
        f"\n**Tiêu chí 6 (trộn nguồn): trung bình {_rate(statistics.mean(mixed))} "
        f"(cần ≥ {_rate(ev.mixed_min_mean_recall)}), thấp nhất {_rate(min(mixed))} "
        f"(cần ≥ {_rate(ev.mixed_min_seed_recall)}): {verdict}.**\n"
    )
    out.append(
        "\n### Báo oan trên câu gốc theo seed\n\n"
        "| Seed | Câu gốc | Bị báo | `chep` (bắt đúng) | Báo oan | `khuon` | Chưa nhãn "
        "| Báo oan / câu gốc | Nếu chưa nhãn là `chep` | Trên câu không `common` |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
    )
    for s in seeds:
        rs = per_seed[s]
        originals = sum(r.originals for r in rs)
        fa = sum(r.false_alarms for r in rs)
        caught = sum(r.caught_originals for r in rs)
        unlabelled = sum(len(r.unlabelled) for r in rs)
        not_common = fa - sum(r.false_alarms_common for r in rs)
        out.append(
            f"| {s} | {originals} | {fa + caught} | {caught} | {fa} | {fa - unlabelled} "
            f"| {unlabelled} | {_pct(fa, originals)} | {_pct(fa - unlabelled, originals)} "
            f"| {not_common} |\n"
        )
    for s in seeds:
        out.append(f"\n## Seed {s}\n\n")
        out.append(render(per_seed[s], s).replace("\n### ", "\n#### "))
    return "".join(out)


def read_set(set_dir: Path) -> dict[str, dict[str, Any]]:
    return {
        p.name.removesuffix(".truth.json"): json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(set_dir.glob("*.truth.json"))
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="precision / recall on the synthetic sets")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--cache", type=Path, default=Path("storage/cache/index"))
    parser.add_argument("--set", type=Path, default=Path("eval/datasets/plag"))
    parser.add_argument("--out", type=Path, default=Path("eval/out"))
    parser.add_argument("--labels", type=Path, default=DEFAULT_PATH)
    parser.add_argument(
        "--labels-from", type=Path, help="filled eval_plag_unlabelled.md: add its labels"
    )
    parser.add_argument(
        "--seed", type=int, action="append", help="default: Settings.evaluation.plag_seeds"
    )
    args = parser.parse_args(argv)
    try:
        files = sample_files(args.samples, args.ids)
    except UnknownSamplesError as exc:
        log.error("samples_without_id", count=exc.count)
        return EXIT_UNKNOWN_SAMPLES
    settings = Settings()
    seeds = args.seed or list(settings.evaluation.plag_seeds)
    sets = {seed: read_set(args.set / str(seed)) for seed in seeds}
    truths = [t for ts in sets.values() for t in ts.values()]
    generator = {json.dumps(t.get("generator_align"), sort_keys=True) for t in truths}
    if (
        any(not ts for ts in sets.values())
        or len(generator) != 1
        or None in (t.get("generator_align") for t in truths)
        or any(t.get("seed") != seed for seed, ts in sets.items() for t in ts.values())
    ):
        log.error("plag_set_stale", reason="set, seed or generator_align", hint="make plag-set")
        return EXIT_STALE
    align = AlignSettings(**json.loads(generator.pop()))
    generator_settings = settings.model_copy(update={"align": align})
    split = load_samples(files, generator_settings, args.cache)
    if align != settings.align:
        log.info("plag_set_built_with_other_align", note="same PDFs, current align measured")
    labels = read_labels(args.labels) if args.labels.exists() else PairLabels([], PIPELINE_VERSION)
    if labels.version != PIPELINE_VERSION:
        log.warning("labels_from_other_version", labels=labels.version, now=PIPELINE_VERSION)
    if args.labels_from:
        new = labels_from_unlabelled(args.labels_from.read_text(encoding="utf-8"), split)
        rows = merge_labels(labels, new)
        write_labels(args.labels, rows, labels.version or PIPELINE_VERSION)
        log.info("labels_written", added=len(new), pairs=len(rows))
        return EXIT_OK
    per_seed: dict[int, list[DocResult]] = {}
    for seed, truth_set in sets.items():
        results = []
        for spec in build_specs(split, generator_settings, seed):
            pdf = args.set / str(seed) / f"{spec.doc_id}.pdf"
            try:
                r = evaluate(spec, truth_set[spec.doc_id], pdf, split, settings, labels)
            except StaleSetError as exc:
                log.error("plag_set_stale", seed=seed, doc=str(exc), hint="make plag-set")
                return EXIT_STALE
            results.append(r)
            log.info(
                "eval_plag_doc",
                seed=seed,
                doc=r.doc_id,
                copy_type=r.copy_type,
                copied=r.copied,
                detected=r.detected,
                reported=r.reported,
                correct=r.correct,
                false_alarms=r.false_alarms,
                caught_originals=r.caught_originals,
                unlabelled=len(r.unlabelled),
            )
        per_seed[seed] = results
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "eval_plag.md").write_text(render_seeds(per_seed, settings), encoding="utf-8")
    everything = [r for rs in per_seed.values() for r in rs]
    (args.out / "eval_plag_unlabelled.md").write_text(
        render_unlabelled(everything, split), encoding="utf-8"
    )
    passed = criterion_6(per_seed, settings) if all_seeds(per_seed, settings) else None
    log.info("eval_plag_done", seeds=len(per_seed), documents=len(everything), criterion_6=passed)
    return EXIT_CRITERION_6 if passed is False else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
