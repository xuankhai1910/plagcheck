# Lộ trình v1 (~14 tuần)

Nguyên tắc: engine + eval trước, service sau. Mỗi milestone kết thúc bằng báo cáo theo mẫu ở `AGENTS.md` mục 7.

## M0 — Khung dự án + thử trích xuất (tuần 1)
- [x] `pyproject.toml` (uv), ruff, mypy, pytest, `Makefile`, `.env.example`
- [x] Cây thư mục `src/plagcheck/...` đúng `AGENTS.md` mục 3 (file rỗng + docstring)
- [x] `config.py` với toàn bộ tham số trong `ARCHITECTURE.md` (k, w, top_k, ngưỡng sim, DF, giới hạn file, RESULT_TTL…)
- [x] `docker-compose.yml` + `Dockerfile` (poppler-utils, font Noto); `make up` chạy được postgres + redis
- [x] `tests/fixtures/make_pdfs.py`: sinh PDF tiếng Việt tổng hợp (có mục lục, header/footer, caption, tài liệu tham khảo)
- [x] Script `eval/extract_spike.py`: chạy pdfplumber vs pdftotext trên `data/samples/*.pdf`, đo số token, tỷ lệ từ dính, tỷ lệ âm tiết hợp lệ → `docs/findings/extraction.md`

## M1 — Trích xuất, phân vùng, chuẩn hóa (tuần 2–3)
- [ ] `engine/models.py`
- [ ] `extract/`: pdfplumber (`x_tolerance=1.5`), poppler fallback, `quality.py` (UNREADABLE_TEXT < 80% âm tiết hợp lệ, SCANNED_PDF > 30% trang trống, phát hiện từ dính → chạy lại bằng poppler)
- [ ] `zones.py`: luật mục lục / danh mục hình, header-footer lặp, tài liệu tham khảo, caption, code (monospace), bìa
- [ ] `normalize.py` + `segment.py`, giữ ánh xạ token → từ gốc → (trang, bbox)
- [ ] Đo phân vùng trên `data/samples/` → `docs/findings/zones.md`

## M2 — Thuật toán lõi + eval (tuần 4–5)
- [ ] `fingerprint.py` (k=5, w=8, xxhash64) + test tính chất "đoạn chung ≥ 12 âm tiết luôn có fingerprint chung"
- [ ] `retrieval.py`: `CandidateRetriever` Protocol + `InMemoryRetriever` (lọc DF, ≥ 3 hash chung, top-K)
- [ ] `align.py`: anchor ±2 câu, LCS sim, nhãn nguyên văn / gần nguyên văn, gộp đoạn
- [ ] `scoring.py`: word_coverage, sentence_ratio, % theo nguồn cộng đúng bằng % tổng, mức cảnh báo
- [ ] `pipeline.py` + CLI `check-local <pdf> --corpus <folder>` in kết quả JSON
- [ ] `eval/`: sinh cặp copy nguyên văn / sửa nhẹ / đảo câu / cùng chủ đề; script precision/recall → `docs/findings/eval-v0.md`

## M3 — Kho tài liệu trên Postgres (tuần 6–7)
- [ ] SQLAlchemy models 10 bảng + Alembic migration đầu (`documents`, `checks` có `pages_without_text`, `extractor`)
- [ ] `PostgresFingerprintRetriever` (1 truy vấn JOIN + GROUP BY), so kết quả với `InMemoryRetriever`
- [ ] Ingest: lưu câu, fingerprint, cập nhật `hash_df` / `sentence_df`; xóa tài liệu giảm DF
- [ ] `pipeline_version`; CLI `import-folder`, `reindex --all`, `stats`, `delete-document`
- [ ] Benchmark thời gian truy xuất với kho giả 1k / 10k tài liệu

## M4 — API + worker (tuần 8–9)
- [ ] FastAPI theo contract `ARCHITECTURE.md` mục 8; auth `X-API-Key`; upload stream xuống đĩa; magic bytes, dung lượng, số trang, mật khẩu
- [ ] `summary` của check (GET + webhook) có `pages_without_text`, `extractor`
- [ ] `request_id` idempotent; trạng thái documents/checks đúng sơ đồ
- [ ] Celery 4 queue, `prefetch=1`, `acks_late`, time limit, `max_tasks_per_child`; lỗi → `failed` + `error_code`
- [ ] `Storage` Protocol + `LocalStorage`; xóa file bài check ngay sau khi sinh kết quả
- [ ] Xuất `openapi.json` vào `docs/` cho bên .NET

## M5 — Report + highlight (tuần 10–11)
- [ ] `report.pdf` đủ 7 phần theo `ARCHITECTURE.md` mục 6.1 (mục 1 có số trang không trích được chữ, extractor), nguồn `private` ẩn danh
- [ ] `highlight.pdf`: annotation theo màu nguồn, popup, số thứ tự khớp report, bookmark
- [ ] Test trang xoay / cropbox lệch
- [ ] Font mono cho report (đoạn code, mã tài liệu): Noto Mono thiếu chữ tiếng Việt → chọn Noto Sans Mono hoặc DejaVu Sans Mono, thêm vào Docker image, test in đủ chữ tiếng Việt

## M6 — Webhook + vận hành (tuần 12)
- [ ] Outbox cùng transaction, HMAC-SHA256 `timestamp.body`, retry backoff 1m/5m/30m/2h…
- [ ] Celery beat dọn file theo `RESULT_TTL`, giữ cột số
- [ ] `/v1/health`, Flower, log có `check_id`

## M7 — Cứng hóa + chỉnh ngưỡng (tuần 13–14)
- [ ] Chạy eval với PDF thật, chỉnh k / w / ngưỡng, ghi `docs/findings/eval-v1.md`
- [ ] Benchmark số bài/giờ/worker; đề xuất cấu hình server
- [ ] Test PDF độc hại / treo parser; worker non-root, giới hạn RAM
- [ ] README triển khai + hướng dẫn tích hợp cho .NET
