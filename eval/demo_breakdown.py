"""Breakdown of demo case (c) (``python -m eval.demo_breakdown``, docs/findings/demo.md):
the counted words of a held-out sample checked against the demo corpus, by source and by the
owner's cross-check label of the sentence pair (``chep`` / ``khuon`` / unlabelled).

Measures only (no engine change). Ids and counts only on stdout. Docker image only.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path

from eval.make_plagiarism import HELD_OUT
from eval.pair_labels import DEFAULT_PATH, read_labels
from plagcheck.cli import assign_ids, load_corpus, read_ids, resolve_file, sha256
from plagcheck.config import Settings
from plagcheck.engine.pipeline import check_document, index_pdf
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.engine.scoring import attribution

NL = chr(10)
UNLABELLED = "không nhãn"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="demo case (c) by source and label")
    parser.add_argument("--sample", default="S25", choices=sorted(HELD_OUT))
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    args = parser.parse_args(argv)
    settings = Settings()
    known = read_ids(args.ids)
    file = resolve_file(Path(args.sample), args.samples, known)
    files, _ = assign_ids(sorted(args.samples.glob("*.pdf")), known)
    files = {f: i for f, i in files.items() if i not in HELD_OUT}
    corpus = load_corpus(files, sha256(file), settings, Path("storage/cache/index"))
    retriever = InMemoryRetriever(corpus.docs, settings.retrieval)
    check = index_pdf(file, args.sample, settings)
    result = check_document(check, retriever, settings)
    st = result.stats
    labels = read_labels(DEFAULT_PATH)
    owner = attribution(
        check, result.matches, set(st.common_sentences), settings, set(st.boilerplate_matches)
    )

    def label_of(m_key: tuple[int, str, int]) -> str:
        q, source_id, si = m_key
        src = retriever.document(source_id).sentences[si]
        return labels.label_of(args.sample, check.sentences[q], source_id, src) or UNLABELLED

    words: Counter[tuple[str, str]] = Counter()
    pairs: defaultdict[str, set[tuple[int, str]]] = defaultdict(set)
    for m in owner.values():
        lab = label_of((m.check_sentence, m.source_id, m.source_sentence))
        words[(m.source_id, lab)] += 1
        pairs[lab].add((m.check_sentence, m.source_id))
    order = ("chep", "khuon", UNLABELLED)
    total = sum(words.values())
    eligible = st.eligible_words
    out = [
        f"{args.sample}: word_coverage {100 * st.word_coverage:.2f}% ({total}/{eligible} từ), "
        f"labels {labels.version}",
        "| Nhãn | Cặp câu | Từ | % trên từ hợp lệ | Phần của % tổng |",
        "|---|---|---|---|---|",
    ]
    for lab in order:
        n = sum(v for (_, la), v in words.items() if la == lab)
        out.append(
            f"| {lab} | {len(pairs[lab])} | {n} | {100 * n / eligible:.2f}% | "
            f"{100 * n / total if total else 0:.1f}% |"
        )
    out += ["", "| Nguồn | " + " | ".join(order) + " | Tổng |", "|---" * (len(order) + 2) + "|"]
    for s in st.sources:
        row = [words[(s.source_id, lab)] for lab in order]
        out.append(f"| {s.source_id} | " + " | ".join(map(str, row)) + f" | {sum(row)} |")
    # passages of report.pdf: each takes the label of most of its credited words
    by_passage: Counter[tuple[str, str]] = Counter()
    mixed = 0
    for p in result.passages:
        credited = Counter(
            label_of((m.check_sentence, m.source_id, m.source_sentence))
            for (q, _), m in owner.items()
            if m in p.matches and q == m.check_sentence
        )
        if not credited:
            continue
        mixed += len(credited) > 1
        by_passage[(p.source_id, credited.most_common(1)[0][0])] += 1
    out += [
        "",
        f"Đoạn của report: {sum(by_passage.values())} (đoạn có nhiều nhãn: {mixed})",
        "| Nguồn | " + " | ".join(order) + " | Tổng |",
        "|---" * (len(order) + 2) + "|",
    ]
    for source_id in sorted({s for s, _ in by_passage}):
        row = [by_passage[(source_id, lab)] for lab in order]
        out.append(f"| {source_id} | " + " | ".join(map(str, row)) + f" | {sum(row)} |")
    sys.stdout.write(NL.join(out) + NL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
