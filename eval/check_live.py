"""``make check FILE=<pdf>``: check one PDF against the corpus of ``make demo`` (eval/demo.py).

The corpus is the 22-sample corpus of the demo: every sample of ``data/samples`` that passes
the quality gate, minus the held-out samples (S15, S17, S25). The checked file is never added
to it (``check_local`` leaves out a corpus file equal to it, and never caches it).

Outputs go to ``storage/demo/live/<FILE without extension>/`` (git-ignored): result.json,
report.pdf, highlight.pdf; a new run replaces them, and a failed run leaves none of them (no
stale or half-written result is ever read as current). FILE may be a path or a sample id
(``S17``): the folder is named after FILE as given, so an id keeps the file name (a student's
name) out of it.

Exit codes (docs/result-schema.md): 0 done, 2 bad input (missing file, not a PDF, no corpus),
3 the file failed the quality gate, 1 internal error. Errors are one line on stderr,
``LỖI <CODE>: <message>``, never a traceback. Logs (counts only) also go to stderr.
"""

from __future__ import annotations

import argparse
import io
import re
import sys
from collections.abc import Sequence
from contextlib import redirect_stdout
from pathlib import Path

import structlog
import typer

from eval.demo import OUTPUTS, summary_line
from eval.make_plagiarism import HELD_OUT
from plagcheck.cli import EXIT_BAD_INPUT, EXIT_REJECTED, check_local, read_ids, resolve_file

EXIT_INTERNAL = 1
NL = chr(10)
PDF_MAGIC = b"%PDF-"
HEADER_BYTES = 1024

MESSAGES = {
    "FILE_NOT_FOUND": "không thấy file. Trong Docker chỉ thấy thư mục của repo: đặt file dưới "
    "data/ (ví dụ data/check/bai.pdf), dùng đường dẫn tương đối, tên file chỉ có ký tự ASCII",
    "NOT_PDF": "file không phải PDF (không có %PDF- trong 1 KB đầu)",
    "NO_CORPUS": "không thấy thư mục kho mẫu",
    "SCANNED_PDF": "PDF là bản scan hoặc chữ vẽ thành hình, không có lớp chữ để so (v1 không OCR)",
    "UNREADABLE_TEXT": "lớp chữ của PDF không đọc được (font hỏng, trích ra toàn ký tự rác)",
    "ENCRYPTED_PDF": "PDF có mật khẩu hoặc bị mã hóa",
    "TOO_LARGE": "PDF vượt giới hạn dung lượng / số trang",
    "INTERNAL": "lỗi trong khi xử lý (PDF hỏng hoặc lỗi chương trình)",
}
GATE_LINE = re.compile(r"^\S+: (?P<code>[A-Z_]+) \((?P<reason>[^)]*)\)", re.MULTILINE)


def error(code: str, detail: str = "") -> str:
    """The one-line error of the command: ``LỖI <CODE>: <message>[ (<detail>)]``."""
    return f"LỖI {code}: {MESSAGES[code]}" + (f" ({detail})" if detail else "")


def out_dir(out_base: Path, given: str) -> Path:
    """``out_base / <FILE without extension>``, FILE as given (a path or a sample id)."""
    return out_base / Path(given).stem


def run_check(
    given: str,
    *,
    samples: Path,
    out_base: Path,
    ids: Path,
    new_ids: Path,
    cache: Path,
    exclude: Sequence[str] = HELD_OUT,
) -> tuple[int, str]:
    """Check FILE; returns the exit code and the text for stdout (success) or stderr (error).

    The folder of FILE holds the three outputs after a success and none of them otherwise: no
    result of an earlier run, no result.json of a run that failed while writing the PDFs.
    """
    out = out_dir(out_base, given)
    clear(out)
    code, text = _run(given, samples, out, ids, new_ids, cache, exclude)
    if code != 0:
        clear(out)
    return code, text


def clear(out: Path) -> None:
    for name in OUTPUTS:
        (out / name).unlink(missing_ok=True)


def _run(
    given: str,
    samples: Path,
    out: Path,
    ids: Path,
    new_ids: Path,
    cache: Path,
    exclude: Sequence[str],
) -> tuple[int, str]:
    if not samples.is_dir():
        return EXIT_BAD_INPUT, error("NO_CORPUS", str(samples))
    file = resolve_file(Path(given), samples, read_ids(ids))
    if not file.is_file():
        return EXIT_BAD_INPUT, error("FILE_NOT_FOUND")
    with file.open("rb") as f:
        if PDF_MAGIC not in f.read(HEADER_BYTES):  # readers accept the header in the first 1 KiB
            return EXIT_BAD_INPUT, error("NOT_PDF")

    printed = io.StringIO()
    try:
        with redirect_stdout(printed):  # check_local prints the gate failure on stdout
            check_local(
                file=file,
                corpus=samples,
                ids=ids,
                new_ids=new_ids,
                cache=cache,
                out=out,
                exclude=",".join(exclude),
                quiet=True,
            )
    except typer.Exit as exc:
        if exc.exit_code == EXIT_REJECTED:
            m = GATE_LINE.search(printed.getvalue())
            code = m["code"] if m and m["code"] in MESSAGES else "INTERNAL"
            return EXIT_REJECTED, error(code, m["reason"] if m else "")
        return EXIT_BAD_INPUT, error("FILE_NOT_FOUND")
    except Exception as exc:  # a broken PDF must not end in a traceback
        structlog.get_logger(__name__).error("check_failed", error=type(exc).__name__)
        return EXIT_INTERNAL, error("INTERNAL", type(exc).__name__)
    return 0, summary_line(Path(given).stem, out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="check one PDF against the demo corpus")
    parser.add_argument("file", help="PDF inside the repository, or a sample id (S17)")
    parser.add_argument("--samples", type=Path, default=Path("data/samples"))
    parser.add_argument("--out", type=Path, default=Path("storage/demo/live"))
    parser.add_argument("--ids", type=Path, default=Path("eval/out/sample_ids.tsv"))
    parser.add_argument("--new-ids", type=Path, default=Path("eval/out/corpus_ids.tsv"))
    parser.add_argument("--cache", type=Path, default=Path("storage/cache/index"))
    args = parser.parse_args(argv)
    code, text = run_check(
        args.file,
        samples=args.samples,
        out_base=args.out,
        ids=args.ids,
        new_ids=args.new_ids,
        cache=args.cache,
    )
    (sys.stdout if code == 0 else sys.stderr).write(text + NL)
    return code


if __name__ == "__main__":
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(sys.stderr))
    sys.exit(main())
