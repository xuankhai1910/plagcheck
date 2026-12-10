"""Memory of a worker child per check (PLAN M4 T5, findings/worker-ram.md): find the cause
before setting limits.

Mimics the prefork worker without Celery or the database: the parent loads the corpus (index
cache of ``corpus.dir``), then forks one child that runs the check path of ``service.checks``
(extract -> match -> build -> render report.pdf + highlight.pdf) on sample PDFs one after the
other, and reads its own memory after each:

- RSS, PSS and private bytes (``/proc/self/smaps_rollup``), peak RSS (``VmHWM``: what Celery's
  ``worker_max_memory_per_child`` compares, as ``ru_maxrss``), and the peak of each phase
  (extract, match, build, report, highlight; VmHWM reset through ``/proc/self/clear_refs``);
- ``--trim``: RSS after glibc ``malloc_trim(0)``: what the allocator holds but does not use,
  cause (ii). Cause (i), MuPDF's global store, was measured once with ``TOOLS.store_shrink``
  (findings/worker-ram.md); PyMuPDF stays out of this script (AGENTS.md §2.7: only
  report/highlight_pdf.py);
- ``--tracemalloc``: top 10 Python allocation sites grown between the first task and the last,
  cause (iii) (Python heap only: MuPDF / cairo / pango allocations are not seen).

``MALLOC_ARENA_MAX=2`` is set from outside (env of the container). Docker image only (poppler,
WeasyPrint). Output: sample ids (eval/out/sample_ids.tsv) and numbers only, never file names or
text; table to stdout and ``--out`` (TSV).
"""

from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import sys
import tempfile
import time
import traceback
import tracemalloc
from datetime import UTC, datetime
from pathlib import Path

from eval.extract_spike import load_sample_ids
from plagcheck.config import Settings
from plagcheck.engine.models import PlagcheckError
from plagcheck.engine.pipeline import PIPELINE_VERSION, check_document, index_pdf_with_layout
from plagcheck.report.highlight_pdf import write_highlight
from plagcheck.report.model import build
from plagcheck.report.report_pdf import write_report
from plagcheck.service.corpus import load_retriever
from plagcheck.service.storage import HIGHLIGHT, REPORT

MIB = 1024 * 1024
EXTRA_COLUMNS = ("rss_trimmed", "phase_peaks")


def memory() -> dict[str, float]:
    """MiB of this process: rss, pss, private (clean + dirty), hwm (peak RSS)."""
    rollup: dict[str, int] = {}
    for line in Path("/proc/self/smaps_rollup").read_text().splitlines()[1:]:
        key, value = line.split(":", 1)
        rollup[key] = int(value.split()[0])  # kB
    status = {
        line.split(":")[0]: int(line.split()[1])
        for line in Path("/proc/self/status").read_text().splitlines()
        if line.startswith(("VmRSS", "VmHWM"))
    }
    return {
        "rss": status["VmRSS"] / 1024,
        "pss": rollup["Pss"] / 1024,
        "private": (rollup["Private_Clean"] + rollup["Private_Dirty"]) / 1024,
        "hwm": status["VmHWM"] / 1024,
    }


def say(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def malloc_trim() -> None:
    ctypes.CDLL("libc.so.6").malloc_trim(0)


def reset_peak() -> None:
    """VmHWM back to the current RSS (Linux: ``echo 5 > /proc/self/clear_refs``)."""
    Path("/proc/self/clear_refs").write_text("5")


def peak() -> float:
    return memory()["hwm"]


def one_check(
    pdf: Path, doc_id: str, retriever: object, settings: Settings, self_match: bool
) -> tuple[str, str]:
    """The check path of run_check (service/checks.py: render_files = write_report +
    write_highlight) without the database. ``doc_id`` is the sample id (the engine logs it);
    the corpus knows the sample by its file stem, excluded unless ``self_match``. Returns
    (outcome, peak RSS MiB of each phase)."""
    out = Path(tempfile.mkdtemp(prefix="memcheck-"))
    peaks: list[str] = []

    def phase(name: str) -> None:
        peaks.append(f"{name}={peak():.0f}")
        reset_peak()

    try:
        reset_peak()
        try:
            doc, layout = index_pdf_with_layout(pdf, doc_id, settings)
        except PlagcheckError as exc:
            return exc.error_code.value, ""
        phase("extract")
        exclude = frozenset() if self_match else frozenset({pdf.stem})
        result = check_document(doc, retriever, settings, exclude)  # type: ignore[arg-type]
        phase("match")
        report = build(
            result,
            layout,
            retriever.document,  # type: ignore[attr-defined]
            settings,
            "x",
            datetime.now(UTC),
            PIPELINE_VERSION,
        )
        phase("build")
        write_report(report, out / REPORT)
        phase("report")
        write_highlight(pdf, out / HIGHLIGHT, report.passages, settings.report)
        phase("highlight")
        return f"done p={doc.stats.pages} n={len(report.passages)}", " ".join(peaks)
    finally:
        shutil.rmtree(out, ignore_errors=True)


def child(args: argparse.Namespace, settings: Settings, retriever: object) -> None:
    by_name = load_sample_ids(args.ids)  # file name -> id
    pdfs = sorted(
        (p for p in settings.corpus.dir.glob("*.pdf") if p.name in by_name),
        key=lambda p: by_name[p.name],
    )
    if args.same:
        pick = next(p for p in pdfs if by_name[p.name] == args.same)
        plan = [pick] * args.n
    else:
        plan = pdfs[: args.n]
    rows: list[tuple[str, ...]] = [
        ("task", "id", "outcome", "seconds", "rss", "pss", "private", "hwm", *EXTRA_COLUMNS)
    ]
    base = memory()
    rows.append(("0", "-", "start", "0", *(f"{base[k]:.0f}" for k in base), "-", "-"))
    first: tracemalloc.Snapshot | None = None
    for n, pdf in enumerate(plan, start=1):
        start = time.perf_counter()
        outcome, peaks = one_check(pdf, by_name[pdf.name], retriever, settings, args.self_match)
        seconds = time.perf_counter() - start
        if args.tracemalloc and n == 1:
            first = tracemalloc.take_snapshot()
        mem = memory()
        trimmed = "-"
        if args.trim:
            malloc_trim()
            trimmed = f"{memory()['rss']:.0f}"
        rows.append(
            (
                str(n),
                by_name[pdf.name],
                outcome,
                f"{seconds:.1f}",
                *(f"{mem[k]:.0f}" for k in mem),
                trimmed,
                peaks,
            )
        )
        say("\t".join(rows[-1]))
    lines = ["\t".join(r) for r in rows]
    if first is not None:
        last = tracemalloc.take_snapshot()
        lines.append("")
        lines.append("# tracemalloc: top 10 sites grown from task 1 to the last (KiB, count)")
        for stat in last.compare_to(first, "lineno")[:10]:
            frame = stat.traceback[0]
            where = f"{Path(frame.filename).name}:{frame.lineno}"
            lines.append(f"{where}\t{stat.size_diff / 1024:.0f}\t{stat.count_diff}")
        lines.append(f"# traced now {tracemalloc.get_traced_memory()[0] / MIB:.0f} MiB")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    say("\n".join(lines[len(rows) :]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("data/samples"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--n", type=int, default=20)
    parser.add_argument("--same", help="sample id to check --n times (default: --n samples)")
    parser.add_argument("--trim", action="store_true")
    parser.add_argument(
        "--self-match",
        action="store_true",
        help="do not exclude the sample from the corpus: it matches itself (~100 %%, the "
        "largest reports), as a sample submitted through the API does",
    )
    parser.add_argument("--tracemalloc", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    settings = Settings(corpus={"dir": args.corpus})  # type: ignore[arg-type]
    retriever = load_retriever(settings)
    say(f"# parent after corpus: {memory()}")
    if args.tracemalloc:
        tracemalloc.start()
    if sys.platform != "linux":
        raise SystemExit("Linux only (/proc, fork): run in the dev image")
    pid = os.fork()
    if pid == 0:
        code = 0
        try:
            child(args, settings, retriever)
        except BaseException:
            traceback.print_exc()
            code = 1
        finally:
            sys.stderr.flush()
            os._exit(code)
    _, status = os.waitpid(pid, 0)
    say(f"# parent at the end: {memory()}")
    return os.waitstatus_to_exitcode(status)


if __name__ == "__main__":
    sys.exit(main())
