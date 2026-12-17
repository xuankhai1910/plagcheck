# AGENTS.md — Plagiarism Check Service (Swantech)

File này là luật làm việc cho mọi coding agent trong repo. Đọc hết trước khi làm bất cứ việc gì.

## 1. Dự án là gì

Service backend Python độc lập, không có UI. App .NET 8 + Angular (repo khác) gửi PDF sang qua REST;
service so với kho tài liệu của trường, sinh `report.pdf` (kiểu Coopy) + `highlight.pdf` (PDF gốc có tô màu),
rồi báo kết quả qua webhook có chữ ký HMAC.

- Thiết kế đầy đủ, là nguồn sự thật: `docs/ARCHITECTURE.md`. Mâu thuẫn giữa code và file đó → hỏi, không tự chọn.
- Lộ trình và trạng thái: `docs/PLAN.md`.
- Các quyết định đã chốt / giá trị mặc định tạm: `docs/DECISIONS.md`.

## 2. Ràng buộc cứng (không được vi phạm)

1. **Tài liệu đem kiểm tra không bao giờ vào kho.** Fingerprint của bài check chỉ sống trong job, không ghi vào bảng `fingerprints`, `hash_df`, `sentence_df`.
2. **Không gọi API/model bên ngoài.** Mọi xử lý chạy local, chỉ CPU. Không dùng LLM, embedding, OCR ở v1.
3. **Ngoài phạm vi v1:** DOCX, PDF scan/OCR, semantic similarity, nguồn Internet, nhận diện trích dẫn hợp lệ. Không làm, kể cả "tiện tay".
4. **Giữ ánh xạ token → từ gốc → (trang, bbox) suốt pipeline.** Không có ánh xạ này thì không làm được highlight.
5. **Mọi ngưỡng/tham số nằm trong `config.py`** (pydantic-settings, đọc từ env): k=5, w=8, top_k=50, min_shared_hashes=3, sim 0.70/0.90, min_sentence_tokens=8, DF thresholds, RESULT_TTL, giới hạn file… Không hard-code số trong logic.
6. **Không commit PDF thật.** `data/samples/`, `eval/datasets/`, `storage/` nằm trong `.gitignore`. Test dùng PDF tổng hợp do script sinh ra. Tên file mẫu thật có thể chứa họ tên + MSSV: không đưa vào commit, docs hay log; chỉ dùng mã ẩn danh `S01…`, bảng mã ↔ tên file ở `eval/out/` (git-ignored).
7. **Thư viện PDF và tách từ:** PyMuPDF chỉ được dùng trong `report/highlight_pdf.py` để ghi highlight, **không** dùng để trích xuất text (dính ~11% ranh giới âm tiết trên PDF LaTeX). Không dùng underthesea/pyvi: token = âm tiết, không cần tách từ.
8. **Không thêm dependency ngoài danh sách ở `docs/ARCHITECTURE.md` mục 9** mà chưa hỏi.

## 3. Cấu trúc repo (giữ đúng)

```
src/plagcheck/
  config.py                 # Settings: mọi ngưỡng + đường dẫn + secrets
  engine/                   # LÕI THUẦN: không import service/, sqlalchemy, celery, fastapi
    models.py               # dataclass: Word, Line, Page, Token, Sentence, Fingerprint, Match, Passage, CheckStats
    extract/                # pdfplumber (chính), pdftotext -bbox-layout (dự phòng), quality.py (cổng SCANNED_PDF / UNREADABLE_TEXT, chọn extractor; ARCHITECTURE 5.2)
    zones.py                # cover/toc/list_of_figures/header_footer/caption/body/references/appendix/code
    normalize.py            # NFC, thống nhất bỏ dấu, lowercase, <num>, giữ map về từ gốc
    segment.py              # cắt câu bằng luật
    fingerprint.py          # shingle k + xxhash64 + winnowing w
    retrieval.py            # Protocol CandidateRetriever + InMemoryRetriever
    align.py                # anchor pairs ±2 câu, LCS sim (rapidfuzz Indel), gộp đoạn
    scoring.py              # word_coverage, sentence_ratio, theo nguồn, mức cảnh báo
    pipeline.py             # index_document(), check_document()
  report/                   # report_pdf.py (Jinja2+WeasyPrint), highlight_pdf.py (PyMuPDF), templates/
  service/
    api/                    # FastAPI routers, schemas, auth X-API-Key
    db/                     # SQLAlchemy models, repositories, PostgresFingerprintRetriever
    worker/                 # Celery app + tasks (queues: check, ingest, webhook, maintenance)
    storage.py              # Protocol Storage + LocalStorage
    webhook.py              # outbox + HMAC
  cli.py                    # Typer: import-folder, reindex, stats, delete-document, check-local
migrations/                 # Alembic
eval/                       # sinh eval set + đo precision/recall
tests/unit, tests/integration, tests/fixtures (script sinh PDF)
docs/
```

`engine/` phải chạy được và test được hoàn toàn bằng file local, không cần Docker.

## 4. Stack và tooling

- Python 3.12, quản lý bằng **uv** (`pyproject.toml`, `uv.lock`). Layout `src/`.
- Lint/format: **ruff**. Type check: **mypy** (strict cho `engine/`). Test: **pytest** (+ pytest-cov).
- Lệnh chuẩn (đặt trong `Makefile`): `make quick`, `make lint`, `make type`, `make test`, `make cov`, `make test-docker`, `make test-int` (cần Docker), `make up`, `make down`, `make migrate`.
- Image dev (`tools`) chỉ build lại khi `Dockerfile` / `pyproject.toml` / `uv.lock` đổi (stamp `storage/.dev-image.stamp`); source được mount vào container. Ép build: `make image`.
- Docker Compose: `api`, `worker`, `worker-io`, `beat`, `postgres`, `redis`. Image phải có `poppler-utils` và font Noto (tiếng Việt) cho WeasyPrint.

## 5. Cách làm việc

1. **Một milestone một lần**, theo `docs/PLAN.md`. Không nhảy sang milestone sau khi chưa được duyệt.
2. **Đầu mỗi milestone:** đọc lại phần liên quan trong `ARCHITECTURE.md`, viết kế hoạch ngắn (file sẽ tạo/sửa, test sẽ viết, câu hỏi còn mở) rồi **dừng chờ duyệt**.
3. **Test trước hoặc cùng lúc với code.** Mỗi module engine có unit test; mỗi lỗi tìm ra thêm một test tái hiện.
4. **Check theo tầng** (chủ dự án, 2026-12-07; thời gian đo ở `docs/findings/dev-speed.md`):
   - Mỗi commit: `make quick T=<test của module đang sửa>` (ruff + mypy + pytest `-x -q`, không coverage; song song khi `T` là thư mục).
   - Cuối mỗi task, trước push: `make lint type test` xanh. Task xanh thì tự push, không cần hỏi.
   - `make test-docker`: chỉ khi task đụng trích xuất / poppler / font, và một lần cuối milestone. `make cov`: cuối milestone.
   - Eval (`gate-check`, `code-diff`, `page-gate`, `cross-check`, `eval-plag`): chỉ chạy cái bị ảnh hưởng bởi phần đang sửa; `plag-set` / `eval-plag` với 1 seed (`SEED=20261204`). Đủ 5 seed: cuối milestone, hoặc khi đổi matching / cắt câu / fingerprint.
   - Dán kết quả rút gọn vào báo cáo. Không được nói "đã chạy" nếu chưa chạy.
   - **Kiểm mã thoát thật** (chủ dự án, 2026-12-08). Không pipe `make` qua `tail` / `head` / `grep` khi lệnh đó là cổng trước commit / push: pipe trả mã thoát của lệnh cuối, lệnh đỏ thành xanh. Cần cắt output thì ghi ra file log rồi đọc (`make lint type test > log 2>&1; echo $?`), hoặc `set -o pipefail` trước. Chỉ commit / push khi mã thoát của chính `make` là 0.
5. **Commit nhỏ, theo task**, kiểu Conventional Commits (`feat(engine): winnowing fingerprinter`). Không commit code đang đỏ.
6. **Cập nhật tài liệu cùng commit:** tick ô trong `docs/PLAN.md`; quyết định mới ghi vào `docs/DECISIONS.md` (ngày, quyết định, lý do); kết quả đo/thử nghiệm ghi vào `docs/findings/`.
7. **Gặp điều mơ hồ:** nếu rẻ để đổi lại sau → chọn phương án hợp lý nhất, ghi vào `DECISIONS.md` với nhãn `TẠM`, làm tiếp. API contract, schema DB → hỏi trước rồi mới làm. Thuật toán lõi → được làm trước rồi hỏi sau, **chỉ khi** (a) commit riêng, dễ revert; (b) có số đo trước / sau; (c) ngưỡng nằm trong `config.py`. Thiếu một trong ba → hỏi trước.
8. **Không tối ưu sớm.** Đúng và đo được trước, nhanh sau.

## 6. Quy ước code

- Code, tên biến, docstring, commit message: tiếng Anh. Tài liệu trong `docs/`: tiếng Việt.
- Type hints đầy đủ; dataclass `frozen=True, slots=True` cho model engine.
- Không `print`; dùng `structlog`. Log không chứa nội dung văn bản của bài check.
- Lỗi nghiệp vụ dùng exception có `error_code` (`SCANNED_PDF`, `UNREADABLE_TEXT`, `ENCRYPTED_PDF`, `TOO_LARGE`, `INTERNAL`).
- Văn bản tiếng Việt: luôn NFC trước khi so sánh; test phải có ca `hoà/hòa`, `thuỷ/thủy`, ligature `ﬁ`, từ ngắt dòng bằng gạch nối, PDF xuất từ LaTeX (không có ký tự dấu cách).
- Cổng chất lượng (ARCHITECTURE mục 5.2): test phải có PDF nhiều trang hình, PDF ~40% trang trắng (cả hai phải qua), PDF chữ vẽ thành vector (`SCANNED_PDF`), font hỏng sinh rác toàn ASCII (`UNREADABLE_TEXT`), tài liệu chủ yếu tiếng Anh (phải qua).

## 7. Báo cáo cuối mỗi milestone

Báo cáo (cả cuối task) tối đa ~30 dòng. Bảng số chỉ đưa khi số đổi; chi tiết để trong `docs/findings/`, báo cáo chỉ dẫn link.

```
## Milestone Mx — <tên>
Đã làm: …
Chưa làm / để sau: …
Kết quả lint/type/test: …
Số đo (nếu có): …
Quyết định TẠM cần chủ dự án xác nhận: …
Đề xuất bước tiếp theo: …
```
