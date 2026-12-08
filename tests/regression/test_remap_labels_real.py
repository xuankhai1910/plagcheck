"""Owner labels and agent drafts moved to ``extraction.split_join`` = on cover the same text.

Reads the m2.10 originals (``eval/labels/*.m2.10.orig``), extracts every labelled sample with the
join off and on, and checks that every side moves (none is guessed) and covers the same characters
(whitespace removed) as before, computed separately from the old and the new words. Once the label
files are rewritten (version header no longer m2.10), they must hold the moved originals unchanged
and in order; labels of new sentence pairs given later may be added.

Needs the samples and pdftotext (S30): Docker image only, skipped without the samples.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.pair_labels import Draft, PairLabel, read_drafts, read_labels
from eval.remap_labels import index_both, remap

pytestmark = pytest.mark.docker

LABELS = Path("eval/labels/cross_check_labels.tsv")
DRAFTS = Path("eval/labels/cross_check_drafts.tsv")
ORIG = ".m2.10.orig"
SAMPLES = Path("data/samples")
IDS = Path("eval/out/sample_ids.tsv")


def test_every_label_moves_to_the_same_text() -> None:
    if not IDS.exists() or not any(SAMPLES.glob("*.pdf")):
        pytest.skip("samples missing (data/samples, eval/out/sample_ids.tsv)")
    labels = read_labels(LABELS.with_name(LABELS.name + ORIG))
    drafts = read_drafts(DRAFTS.with_name(DRAFTS.name + ORIG))
    assert labels.version == drafts.version == "m2.10"
    rows: list[PairLabel | Draft] = [*labels.rows, *drafts.rows]
    old, new = index_both(sorted({s.doc_id for r in rows for s in (r.a, r.b)}), SAMPLES, IDS)

    out = remap(labels.rows, drafts.rows, old, new)

    assert out.unmapped == []
    assert len(out.labels) == len(labels) and len(out.drafts) == len(drafts)
    moved: list[PairLabel | Draft] = [*out.labels, *out.drafts]
    for before, after in zip(rows, moved, strict=True):
        for b, a in ((before.a, after.a), (before.b, after.b)):
            assert a.doc_id == b.doc_id
            assert new[a.doc_id].text(a.first, a.last) == old[b.doc_id].text(b.first, b.last)
    current_labels, current_drafts = read_labels(LABELS), read_drafts(DRAFTS)
    if current_labels.version != "m2.10":
        # labels given after the remap (new sentence pairs only, --keep-existing) may be added;
        # every moved original stays, unchanged and in order
        moved_set = set(out.labels)
        assert [r for r in current_labels.rows if r in moved_set] == out.labels
        keys = {_pair_key(r) for r in out.labels}
        assert not [r for r in current_labels.rows if r not in moved_set and _pair_key(r) in keys]
        assert list(current_drafts.rows) == out.drafts


def _pair_key(r: PairLabel) -> frozenset[tuple[str, int, int]]:
    return frozenset({(s.doc_id, s.first, s.last) for s in (r.a, r.b)})
