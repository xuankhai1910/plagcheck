"""Precision / recall on the synthetic plagiarism set (``make eval-plag``, PLAN M2 task 10).

Every PDF of ``make plag-set`` is checked like a submitted document (``extract`` + index, never
the cache) against the 22-sample corpus; the retriever state must not change. The document's
text is regenerated from the indexed samples and the seed, checked against the truth's
pipeline version and token hash, then aligned token by token with the re-extracted document
(segmentation may merge or split sentences).

Definitions (DECISIONS 2026-12-04, TẠM), over truth sentences of >= ``min_sentence_tokens``:
  owner      each check token belongs to its best counted match (highest sim, then source id),
             as in scoring
  detected   >= 50% of a copied sentence's tokens are owned by a match to one of its sources
  found      the same with a match to any source (source-correct = detected / found)
  page       a detected sentence whose owning matches point at a source sentence on a truth
             source page, or at a sentence identical to its source (a sample may repeat a
             passage: S27)
  reported   a check sentence with at least one owned token; labelled by the truth sentence of
             most of its aligned tokens; correct when that is a copied sentence and the owner of
             most of its owned tokens is one of its sources
  false alarm  a reported check sentence labelled original (rate over original sentences)
  coverage   engine word_coverage minus the share of eligible words that come from copied
             sentences (the engine counts LCS offsets only, so edits read low by design)
Counts by document id only in ``eval/out/eval_plag.md``; logs carry counts. Docker image only.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import structlog

from eval.gate_check import EXIT_UNKNOWN_SAMPLES, UnknownSamplesError, sample_files
from eval.make_plagiarism import (
    COPY_TYPES,
    ORIGINAL,
    SEED,
    DocSpec,
    Split,
    align,
    build_specs,
    extract,
    load_samples,
)
from plagcheck.config import Settings
from plagcheck.engine.models import Match
from plagcheck.engine.pipeline import PIPELINE_VERSION, check_document
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.engine.scoring import counted

log = structlog.get_logger()
EXIT_OK, EXIT_STALE = 0, 3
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


def owners(matches: Sequence[Match], common: Sequence[int]) -> dict[tuple[int, int], Match]:
    """Best counted match of every matched check token, as in ``scoring.score``."""
    owner: dict[tuple[int, int], Match] = {}
    for m in sorted(counted(matches, common), key=lambda m: (-m.sim, m.source_id)):
        for offset in m.matched:
            owner.setdefault((m.check_sentence, offset), m)
    return owner


def evaluate(
    spec: DocSpec, truth: dict[str, object], pdf: Path, split: Split, settings: Settings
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
        for key, m in owners(result.matches, result.stats.common_sentences).items()
        if key[0] in eligible
    }
    al = align(spec, ex)
    back = {check: spec_key for spec_key, check in al.to_check.items()}
    sentences = spec.sentences
    rows = truth["sentences"]
    assert isinstance(rows, list)
    out = DocResult(spec.doc_id, spec.copy_type)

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
        labels = Counter(back[(si, k)][0] for k in range(size) if (si, k) in back)
        if labels:
            truth_n = labels.most_common(1)[0][0]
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
        if not labels:
            out.unlabelled_reported += 1
            continue
        if truth_s.kind == ORIGINAL:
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


def _clean(rs: Sequence[DocResult]) -> str:
    """Precision without the false alarms on common originals."""
    reported = sum(r.reported - r.false_alarms_common for r in rs)
    return _pct(sum(r.correct for r in rs), reported)


def render(results: Sequence[DocResult]) -> str:
    by_type: defaultdict[str, list[DocResult]] = defaultdict(list)
    for r in results:
        by_type[r.copy_type].append(r)

    def total(rs: Sequence[DocResult], name: str) -> int:
        return sum(int(getattr(r, name)) for r in rs)

    out = [
        f"Bộ tổng hợp: {len(results)} tài liệu, kho 22 mẫu, `PIPELINE_VERSION` {PIPELINE_VERSION}, "
        f"seed {SEED}. Câu ≥ min_sentence_tokens.\n\n",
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
        f"Câu báo không ánh xạ được về truth: {total(results, 'unlabelled_reported')}.\n\n"
        "Precision **không tính câu gốc `common`** (câu của mẫu giữ ngoài vốn khớp kho):\n\n"
        "| Kiểu | Precision |\n|---|---|\n"
        + "".join(f"| {t} | {_clean(by_type.get(t, []))} |\n" for t in COPY_TYPES)
        + f"| chung (trừ viết lại ý) | {_clean(measured)} |\n"
    )
    originals, commons = total(results, "originals"), total(results, "common_originals")
    fa, fa_common = total(results, "false_alarms"), total(results, "false_alarms_common")
    kinds: Counter[str] = Counter()
    for r in results:
        kinds.update(r.false_alarm_kinds)
    out.append(
        "\n### Báo oan trên câu gốc\n\n"
        f"- Tất cả câu gốc: {_pct(fa, originals)}.\n"
        f"- Không tính câu gốc `common` (khớp kho theo so chéo): "
        f"{_pct(fa - fa_common, originals - commons)}; câu `common`: {_pct(fa_common, commons)}.\n"
        f"- Theo loại câu gốc: {', '.join(f'{k} {v}' for k, v in kinds.most_common()) or '-'}.\n"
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="precision / recall on the synthetic set")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--cache", type=Path, default=Path("storage/cache/index"))
    parser.add_argument("--set", type=Path, default=Path("eval/datasets/plag"))
    parser.add_argument("--out", type=Path, default=Path("eval/out"))
    args = parser.parse_args(argv)
    try:
        files = sample_files(args.samples, args.ids)
    except UnknownSamplesError as exc:
        log.error("samples_without_id", count=exc.count)
        return EXIT_UNKNOWN_SAMPLES
    settings = Settings()
    split = load_samples(files, settings, args.cache)
    results = []
    for spec in build_specs(split, settings):
        truth = json.loads((args.set / f"{spec.doc_id}.truth.json").read_text(encoding="utf-8"))
        try:
            r = evaluate(spec, truth, args.set / f"{spec.doc_id}.pdf", split, settings)
        except StaleSetError as exc:
            log.error("plag_set_stale", doc=str(exc), hint="make plag-set")
            return EXIT_STALE
        results.append(r)
        log.info(
            "eval_plag_doc",
            doc=r.doc_id,
            copy_type=r.copy_type,
            copied=r.copied,
            detected=r.detected,
            reported=r.reported,
            correct=r.correct,
            false_alarms=r.false_alarms,
        )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "eval_plag.md").write_text(render(results), encoding="utf-8")
    log.info("eval_plag_done", documents=len(results))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
