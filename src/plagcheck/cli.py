"""Admin CLI (Typer): import-folder, reindex, stats, delete-document, check-local, add-client.

See ARCHITECTURE.md §3.12. M2 has ``check-local``; the corpus commands come with Postgres (M3).

``check-local`` prints matched sentences, i.e. document text, on stdout (or ``--json``): that
is its output. Logs (structlog, on stderr) carry counts only (AGENTS.md §6). Corpus files are
shown by anonymous id only, never by file name (AGENTS.md §2.6).
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

import structlog
import typer

from plagcheck.config import Settings
from plagcheck.engine.models import (
    CheckResult,
    IndexedDocument,
    Match,
    MatchLabel,
    Passage,
    PlagcheckError,
    TokenWords,
)
from plagcheck.engine.pipeline import (
    PIPELINE_VERSION,
    check_document,
    index_corpus_file,
    index_pdf_with_layout,
)
from plagcheck.engine.retrieval import InMemoryRetriever
from plagcheck.engine.scoring import counted
from plagcheck.service.db.repositories import ClientExistsError, create_client
from plagcheck.service.db.session import make_engine, make_sessionmaker

app = typer.Typer(add_completion=False, no_args_is_help=True)
log = structlog.get_logger(__name__)

EXIT_REJECTED = 3  # the checked file failed the quality gate
EXIT_BAD_INPUT = 2
EN_DASH = chr(0x2013)
LABELS = {MatchLabel.VERBATIM: "nguyên văn", MatchLabel.NEAR_VERBATIM: "gần nguyên văn"}


@app.callback()
def main() -> None:
    """Plagiarism check service: admin commands."""


# ----------------------------------------------------------------------------- corpus ids


def read_ids(path: Path) -> dict[str, str]:
    """``file name -> id`` from a ``id<TAB>file name`` table (``eval/out/sample_ids.tsv``)."""
    if not path.is_file():
        return {}
    ids: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[0] and not line.startswith("#"):
            ids[parts[1]] = parts[0]
    return ids


def assign_ids(files: list[Path], known: dict[str, str]) -> tuple[dict[Path, str], dict[str, str]]:
    """Ids of corpus files: the known id, else ``C01, C02...`` in file-name order.

    Returns the ids and the new ``id -> file name`` entries (to keep in a git-ignored file).
    """
    ids: dict[Path, str] = {}
    new: dict[str, str] = {}
    n = 0
    for f in sorted(files, key=lambda p: p.name):
        if f.name in known:
            ids[f] = known[f.name]
        else:
            n += 1
            ids[f] = f"C{n:02d}"
            new[ids[f]] = f.name
    return ids, new


def resolve_file(file: Path, corpus: Path, known: dict[str, str]) -> Path:
    """``file`` itself, or the corpus file whose id it is."""
    if file.is_file():
        return file
    by_id = {doc_id: name for name, doc_id in known.items()}
    name = by_id.get(str(file))
    return corpus / name if name is not None else file


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(slots=True)
class Corpus:
    docs: list[IndexedDocument] = field(default_factory=list)
    rejected: list[tuple[str, str, str]] = field(default_factory=list)  # id, code, reason
    left_out: list[str] = field(default_factory=list)  # ids of files equal to the checked one
    seconds: float = 0.0


def load_corpus(
    files: dict[Path, str], skip_sha256: str, settings: Settings, cache_dir: Path | None
) -> Corpus:
    corpus = Corpus()
    start = time.perf_counter()
    for pdf, doc_id in sorted(files.items(), key=lambda item: item[1]):
        if sha256(pdf) == skip_sha256:
            corpus.left_out.append(doc_id)  # the checked file never sits in its own corpus
            continue
        try:
            corpus.docs.append(index_corpus_file(pdf, doc_id, settings, cache_dir))
        except PlagcheckError as exc:
            corpus.rejected.append((doc_id, exc.error_code.value, exc.reason))
    corpus.seconds = time.perf_counter() - start
    return corpus


# ----------------------------------------------------------------------------- output


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _pages(pages: list[int]) -> str:
    lo, hi = min(pages), max(pages)
    return str(lo) if lo == hi else f"{lo}{EN_DASH}{hi}"


def _counted(passage: Passage, common: set[int], boilerplate: set[tuple[int, str]]) -> list[Match]:
    return counted(passage.matches, common, boilerplate)


def to_json(
    check_id: str, result: CheckResult, retriever: InMemoryRetriever, corpus: Corpus
) -> dict[str, Any]:
    doc, st = result.document, result.stats
    common = set(st.common_sentences)
    boilerplate = set(st.boilerplate_matches)

    def match(m: Match) -> dict[str, Any]:
        q, s = doc.sentences[m.check_sentence], retriever.document(m.source_id)
        src = s.sentences[m.source_sentence]
        return {
            "check_sentence": m.check_sentence,
            "check_page": q.page,
            "check_text": q.text,
            "source_id": m.source_id,
            "source_sentence": m.source_sentence,
            "source_page": src.page,
            "source_text": src.text,
            "sim": round(m.sim, 4),
            "label": m.label.value,
            "common": m.check_sentence in common,
            "boilerplate": (m.check_sentence, m.source_id) in boilerplate,
        }

    return {
        "check_id": check_id,
        "document": {
            "pages": doc.stats.pages,
            "pages_without_text": doc.stats.pages_without_text,
            "extractor": doc.stats.extractor.value,
            "code_detection": doc.stats.code_detection.value,
            "pages_unreadable": doc.stats.pages_unreadable,
        },
        "corpus": {
            "documents_compared": result.corpus_size,
            "rejected": [{"id": i, "error_code": c, "reason": r} for i, c, r in corpus.rejected],
            "left_out_same_file": corpus.left_out,
        },
        "summary": {
            "word_coverage": round(st.word_coverage, 4),
            "sentence_ratio": round(st.sentence_ratio, 4),
            "level": st.level.value,
            "eligible_words": st.eligible_words,
            "eligible_sentences": st.eligible_sentences,
            "matched_words": st.matched_words,
            "verbatim_words": st.verbatim_words,
            "near_verbatim_words": st.near_verbatim_words,
            "excluded_tokens": st.excluded,
            "excluded_ratio": {z: round(r, 4) for z, r in st.excluded_ratio.items()},
            "high_exclusion": st.high_exclusion,
        },
        "sources": [
            {
                "id": s.source_id,
                "coverage": round(s.coverage, 4),
                "words": s.words,
                "sentences": s.sentences,
                "passages": s.passages,
            }
            for s in st.sources
        ],
        "passages": [
            {
                "source_id": p.source_id,
                "matches": [match(m) for m in _counted(p, common, boilerplate)],
            }
            for p in result.passages
            if _counted(p, common, boilerplate)
        ],
        "common": [match(m) for m in result.matches if m.check_sentence in common],
        "boilerplate": [
            match(m)
            for m in result.matches
            if (m.check_sentence, m.source_id) in boilerplate and m.check_sentence not in common
        ],
        "seconds": {k: round(v, 3) for k, v in result.seconds.items()},
    }


def render(data: dict[str, Any]) -> str:
    d, c, s = data["document"], data["corpus"], data["summary"]
    out = [
        f"Bài kiểm tra: {data['check_id']} ({d['pages']} trang, {d['extractor']}, "
        f"code_detection: {d['code_detection']}, {d['pages_without_text']} trang không có chữ, "
        f"{d['pages_unreadable']} trang không đọc được)",
        f"Kho: {c['documents_compared']} tài liệu được so",
    ]
    if c["left_out_same_file"]:
        out.append(f"  bỏ (cùng file với bài kiểm tra): {', '.join(c['left_out_same_file'])}")
    if c["rejected"]:
        rejected = ", ".join(f"{r['id']} {r['error_code']}" for r in c["rejected"])
        out.append(f"  bỏ (cổng chất lượng từ chối): {rejected}")
    out += [
        "",
        f"word_coverage {_pct(s['word_coverage'])} "
        f"(nguyên văn {_pct(s['verbatim_words'] / max(s['eligible_words'], 1))}, "
        f"gần nguyên văn {_pct(s['near_verbatim_words'] / max(s['eligible_words'], 1))}) · "
        f"sentence_ratio {_pct(s['sentence_ratio'])} · mức {s['level']}",
        f"Từ hợp lệ: {s['eligible_words']} trong {s['eligible_sentences']} câu; "
        f"từ trùng: {s['matched_words']}",
        "Từ bị loại: "
        + ", ".join(f"{k} {v}" for k, v in sorted(s["excluded_tokens"].items()) if v),
        "Vùng không so / tổng token: "
        + (", ".join(f"{k} {_pct(v)}" for k, v in sorted(s["excluded_ratio"].items())) or "0")
        + (" · high_exclusion" if s["high_exclusion"] else ""),
        "",
        "Theo nguồn:",
    ]
    for src in data["sources"]:
        out.append(
            f"  {src['id']}: {_pct(src['coverage'])} ({src['words']} từ, {src['sentences']} câu, "
            f"{src['passages']} đoạn)"
        )
    if not data["sources"]:
        out.append("  (không có)")
    out += ["", "Đoạn trùng:"]
    for n, p in enumerate(data["passages"], start=1):
        ms = p["matches"]
        out.append(
            f"[{n}] trang {_pages([m['check_page'] for m in ms])} ↔ {p['source_id']} trang "
            f"{_pages([m['source_page'] for m in ms])} · {len(ms)} câu"
        )
        for m in ms:
            out += [
                f"    {m['sim']:.2f} {LABELS[MatchLabel(m['label'])]} "
                f"(trang {m['check_page']} ↔ {m['source_page']})",
                f"      Bài:   {m['check_text']}",
                f"      Nguồn: {m['source_text']}",
            ]
    if data["common"]:
        out += ["", f"Câu phổ biến, không tính vào % ({len(data['common'])} cặp):"]
        for m in data["common"]:
            out.append(
                f"    trang {m['check_page']} ↔ {m['source_id']} trang {m['source_page']}: "
                f"{m['check_text']}"
            )
    if data["boilerplate"]:
        out += ["", f"Câu khuôn mẫu, không tính vào % ({len(data['boilerplate'])} cặp):"]
        for m in data["boilerplate"]:
            out.append(
                f"    trang {m['check_page']} ↔ {m['source_id']} trang {m['source_page']}: "
                f"{m['check_text']}"
            )
    seconds = ", ".join(f"{k} {v:.2f} s" for k, v in data["seconds"].items())
    out += ["", f"Thời gian: {seconds}"]
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------- command


@app.command("check-local")
def check_local(
    file: Annotated[Path, typer.Argument(help="PDF to check (never added to the corpus).")],
    corpus: Annotated[Path, typer.Option(help="Folder of corpus PDFs.")] = Path("data/samples"),
    ids: Annotated[Path, typer.Option(help="id<TAB>file name table.")] = Path(
        "eval/out/sample_ids.tsv"
    ),
    new_ids: Annotated[Path, typer.Option(help="Where ids given to unknown files go.")] = Path(
        "eval/out/corpus_ids.tsv"
    ),
    cache: Annotated[Path, typer.Option(help="Cache of indexed corpus files.")] = Path(
        "storage/cache/index"
    ),
    no_cache: Annotated[bool, typer.Option(help="Index every corpus file again.")] = False,
    json_out: Annotated[
        Path | None, typer.Option("--json", help="Also write the result as JSON.")
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option(help="Write result.json, report.pdf and highlight.pdf to this folder."),
    ] = None,
    exclude: Annotated[
        str, typer.Option(help="Comma-separated corpus ids left out of the corpus (S15,S17).")
    ] = "",
    quiet: Annotated[bool, typer.Option(help="Do not print the result.")] = False,
) -> None:
    """Check FILE against the PDFs of CORPUS; print the score and every matched sentence pair.

    FILE is a path, or the id of a corpus file (``S20``): ids keep file names off command lines.
    """
    known = read_ids(ids)
    file = resolve_file(file, corpus, known)
    if not file.is_file() or not corpus.is_dir():
        typer.echo(
            "Không thấy FILE hoặc CORPUS. Trong Docker (make check) chỉ thấy thư mục của repo: "
            "đặt file dưới data/, dùng đường dẫn tương đối và tên file chỉ có ký tự ASCII "
            "(make trên Windows làm hỏng tên có dấu), ví dụ "
            "make check FILE=data/check/bai.pdf CORPUS=data/samples; mẫu có mã thì dùng "
            "make check FILE=S20",
            err=True,
        )
        raise typer.Exit(EXIT_BAD_INPUT)
    settings = Settings()
    files, assigned = assign_ids(sorted(corpus.glob("*.pdf")), known)
    left_out = {i.strip() for i in exclude.split(",") if i.strip()}
    files = {f: i for f, i in files.items() if i not in left_out}
    if assigned:
        new_ids.parent.mkdir(parents=True, exist_ok=True)
        new_ids.write_text(
            "".join(f"{i}\t{name}\n" for i, name in assigned.items()), encoding="utf-8"
        )
    check_id = known.get(file.name, "CHECK")

    loaded = load_corpus(files, sha256(file), settings, None if no_cache else cache)
    retriever = InMemoryRetriever(loaded.docs, settings.retrieval)
    start = time.perf_counter()
    try:
        check, layout = index_pdf_with_layout(file, check_id, settings)
    except PlagcheckError as exc:
        typer.echo(f"{check_id}: {exc.error_code.value} ({exc.reason})")
        raise typer.Exit(EXIT_REJECTED) from None
    extract_seconds = time.perf_counter() - start
    result = check_document(check, retriever, settings)

    data = to_json(check_id, result, retriever, loaded)
    data["seconds"] = {
        "corpus_index": round(loaded.seconds, 3),
        "check_extract_index": round(extract_seconds, 3),
        **data["seconds"],
    }
    log.info(
        "check_local_done",
        check=check_id,
        corpus_documents=len(loaded.docs),
        corpus_rejected=len(loaded.rejected),
        new_ids=len(assigned),
        seconds=data["seconds"],
    )
    if not quiet:
        typer.echo(render(data), nl=False)
    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    if out is not None:
        # report.pdf / highlight.pdf show "id, file name" (owner, 2026-12-07); they are
        # outputs like stdout, never logs, docs or commits (AGENTS.md §2.6)
        names = {i: n for n, i in known.items()} | assigned
        write_outputs(out, file, file.name, data, result, layout, retriever, settings, names)
        if not quiet:
            typer.echo(
                f"Đã ghi: {out / 'result.json'}, {out / 'report.pdf'}, {out / 'highlight.pdf'}"
            )


def write_outputs(
    out: Path,
    pdf: Path,
    name: str,
    data: dict[str, Any],
    result: CheckResult,
    layout: TokenWords,
    retriever: InMemoryRetriever,
    settings: Settings,
    names: dict[str, str] | None = None,
) -> None:
    """result.json, report.pdf and highlight.pdf of one check into ``out``; ``names``: file
    name of each corpus id, shown next to it in the two PDFs."""
    from plagcheck.report.highlight_pdf import write_highlight
    from plagcheck.report.model import build
    from plagcheck.report.report_pdf import write_report

    out.mkdir(parents=True, exist_ok=True)
    report = build(
        result,
        layout,
        retriever.document,
        settings,
        name,
        datetime.now(),
        PIPELINE_VERSION,
        names,
    )
    # passages numbered in report.pdf / highlight.pdf (with at least one credited word)
    data = {**data, "report_passages": len(report.passages)}
    (out / "result.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    write_report(report, out / "report.pdf")
    written = write_highlight(pdf, out / "highlight.pdf", report.passages, settings.report)
    log.info(
        "outputs_written",
        check=result.document.doc_id,
        passages=len(report.passages),
        annotations=len(written),
    )


@app.command("add-client")
def add_client(
    name: Annotated[str, typer.Argument(help="Unique client name, e.g. dotnet.")],
    webhook_url: Annotated[
        str | None, typer.Option(help="Where webhook events of this client are POSTed.")
    ] = None,
    webhook_secret: Annotated[
        str | None, typer.Option(help="HMAC secret of the webhooks; generated when omitted.")
    ] = None,
    api_key: Annotated[
        str | None,
        typer.Option(help="X-API-Key of the client; default: PLAGCHECK_API__API_KEY, else new."),
    ] = None,
) -> None:
    """Register an API client (PLAN M4 T0). Prints the key / secret it generated, once."""
    settings = Settings()
    if api_key is None and settings.api.api_key is not None:
        api_key = settings.api.api_key.get_secret_value()
    engine = make_engine(settings)
    try:
        with make_sessionmaker(engine).begin() as session:
            client = create_client(
                session,
                name,
                api_key=api_key,
                webhook_url=webhook_url,
                webhook_secret=webhook_secret,
            )
    except ClientExistsError:
        typer.echo(f"client {name!r} already exists", err=True)
        raise typer.Exit(EXIT_BAD_INPUT) from None
    finally:
        engine.dispose()
    log.info("client_added", client_id=client.id, webhook=webhook_url is not None)
    typer.echo(f"client_id: {client.id}")
    if client.api_key != api_key:
        typer.echo(f"api_key: {client.api_key}")
    if client.webhook_secret is not None and client.webhook_secret != webhook_secret:
        typer.echo(f"webhook_secret: {client.webhook_secret}")


def run() -> None:
    """Entry point: logs to stderr so that stdout holds the command's output only."""
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(sys.stderr))
    app()


if __name__ == "__main__":
    run()
