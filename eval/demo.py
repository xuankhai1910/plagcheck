"""Demo of 2026-12-09 (``make demo``): three checks, each writing result.json, report.pdf and
highlight.pdf to its own folder of ``storage/demo/`` (git-ignored).

  (a) mixed   the first ``mixed`` document of the synthetic set of the first seed
  (b) verbatim  the first ``verbatim`` document of that set
  (c) sample  a held-out sample (``--sample``, S25 by default), not in the corpus

The corpus is the 22-sample corpus of the synthetic sets: every sample but the held-out ones
(S15, S17, S25), so the synthetic documents and the held-out sample are checked against the
same corpus. Prints the total percentage and the file paths of each case. Docker image only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from eval.make_plagiarism import HELD_OUT
from plagcheck.cli import check_local
from plagcheck.config import Settings
from plagcheck.engine.models import Level
from plagcheck.report.model import LEVELS

NL = chr(10)
OUTPUTS = ("report.pdf", "highlight.pdf", "result.json")


def summary_line(name: str, out: Path) -> str:
    """``name: x,y% trùng · mức … · n đoạn · m tài liệu`` and the output paths, from result.json."""
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    s = result["summary"]
    pct = f"{100 * s['word_coverage']:.1f}".replace(".", ",")
    lines = [
        f"{name}: {pct}% trùng · mức {LEVELS[Level(s['level'])]} · "
        f"{result['report_passages']} đoạn · so với {result['corpus']['documents_compared']} "
        "tài liệu"
    ]
    return NL.join(lines + [f"    {out / f}" for f in OUTPUTS])


def first_of(set_dir: Path, copy_type: str) -> Path:
    for truth in sorted(set_dir.glob("P*.truth.json")):
        if json.loads(truth.read_text(encoding="utf-8"))["copy_type"] == copy_type:
            return truth.with_name(truth.name.replace(".truth.json", ".pdf"))
    raise FileNotFoundError(f"no {copy_type} document in {set_dir}: run make plag-set")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="three demo checks with report and highlight")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument(
        "--plag", type=Path, default=Path("eval/datasets/plag")
    )  # the m2.10 sets: 20261204 is the frozen demo set (DECISIONS 2026-12-08)
    parser.add_argument("--out", type=Path, default=Path("storage/demo"))
    parser.add_argument("--seed", type=int, default=Settings().evaluation.plag_seeds[0])
    parser.add_argument("--sample", default="S25", choices=sorted(HELD_OUT))
    args = parser.parse_args(argv)
    set_dir = args.plag / str(args.seed)
    if not set_dir.is_dir():
        sys.stderr.write(f"Thiếu bộ tổng hợp {set_dir}: chạy make plag-set SEED={args.seed}{NL}")
        return 2
    cases = {
        "a_tron_nguon": first_of(set_dir, "mixed"),
        "b_nguyen_doan": first_of(set_dir, "verbatim"),
        f"c_ngoai_kho_{args.sample}": Path(args.sample),
    }
    held_out = ",".join(HELD_OUT)
    lines = [f"Seed {args.seed}; kho: mọi mẫu qua cổng chất lượng trừ {held_out}"]
    for name, file in cases.items():
        out = args.out / name
        check_local(file=file, corpus=args.samples, out=out, exclude=held_out, quiet=True)
        shown = file.name if file.suffix == ".pdf" else str(file)
        lines.append(summary_line(f"{name} ({shown})", out))
    sys.stdout.write(NL.join(lines) + NL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
