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

**Trạng thái: kế hoạch, chờ duyệt. Chưa code.**

- Nguồn: ARCHITECTURE 3.5–3.7 và 5.2; `docs/findings/extraction.md` mục 8–9.
- **Bị chặn bởi câu hỏi Q1** (luật "đọc được", bước 5 của cổng): chưa có quyết định thì task 5 làm được bước 1–4,
  còn bước 5 chưa đạt được bộ kiểm D-c. Các task khác không phụ thuộc Q1.
- Mỗi task là một commit, chạy `make lint type test` trước khi commit; task cần poppler thì chạy thêm `make test-docker`.

### Task

- [ ] **1. `engine/models.py`.** Dataclass `frozen=True, slots=True`:
  - `Word` gồm text, số trang, bbox, tên font và cỡ chữ (hai trường cuối là `None` với pdftotext).
  - `Line`, `Page` gồm kích thước, số ký tự, độ phủ ảnh, cờ gần trống.
  - `Token` gồm dạng chuẩn hóa và chỉ số các `Word` gốc.
  - `Sentence`.
  - `ExtractionResult` gồm các trang, extractor, `pages_without_text` và thống kê cổng.
  - Exception nghiệp vụ có `error_code`.
  - Test: bất biến, bbox nằm trong trang.
- [ ] **2. Bộ phân loại âm tiết vào engine.** Chuyển `eval/vn_syllable.py` vào `engine/extract/quality.py`,
  để `eval/` import lại từ engine (một bản code duy nhất). Test hiện có chuyển theo.
- [ ] **3. `extract/plumber.py`.**
  - `extract_words(x_tolerance=1.5, use_text_flow=True)` lấy thêm tên font và cỡ chữ.
  - Đếm trang gần trống và độ phủ ảnh mỗi trang.
  - Phát hiện mật khẩu (`ENCRYPTED_PDF`), quá số trang, quá dung lượng (`TOO_LARGE`).
  - Hạ log `pdfminer` (findings 4.5).
- [ ] **4. `extract/poppler.py`.**
  - Chạy `pdftotext -bbox-layout -enc UTF-8`, timeout 120 s.
  - Parse XHTML (`page`/`line`/`word`, tọa độ `xMin…yMax`) bằng `xml.etree` của thư viện chuẩn, không thêm dependency.
  - Từ chối pdftotext không phải poppler.
  - Test trong Docker: tọa độ từ pdftotext khớp pdfplumber trên fixture (sai lệch ≤ 1 pt).
- [ ] **5. `extract/quality.py`: cổng theo ARCHITECTURE 5.2.**
  - Bước 1: giới hạn.
  - Bước 2: SCANNED_PDF, với lý do nội bộ `image_pages` / `no_text_layer` ghi vào stats và log.
  - Bước 3–4: chọn extractor.
  - Bước 5: theo quyết định Q1.
  - Ghi `pages_without_text` và `extractor`.
  - Mọi ngưỡng lấy từ `config.py`; ngưỡng mới của Q1 (nếu có) thêm vào nhóm `quality`, nhãn TẠM.
- [ ] **6. Fixture mới trong `tests/fixtures/make_pdfs.py`** (xem bảng fixture bên dưới).
- [ ] **7. `normalize.py`.**
  - NFC, thống nhất kiểu bỏ dấu (`hoà` = `hòa`, `thuỷ` = `thủy`), lowercase, bỏ dấu câu, số → `<num>`.
  - Ligature U+FB00–FB06 (pdftotext giữ nguyên `ﬁ`).
  - Bỏ ký tự PUA và token `(cid:N)`, có đếm vào stats.
  - Gộp từ ngắt dòng bằng gạch nối.
  - Mỗi `Token` giữ danh sách `Word` gốc, nên giữ được (trang, bbox); token gộp từ 2 dòng giữ 2 bbox.
- [ ] **8. `segment.py`.**
  - Cắt câu ở `. ? ! ;`, có danh sách viết tắt (`TS.`, `ThS.`, `PGS.`, `v.v.`, `Tp.`, `TP.`).
  - Ngắt câu ở đầu mục, bullet, đổi vùng.
  - Không lọc câu ngắn: `min_sentence_tokens` dùng ở M2.
- [ ] **9. `zones.py`: luật ARCHITECTURE 3.6.** Các vùng: bìa, mục lục, danh mục hình/bảng (dòng dấu chấm dẫn + số trang),
  header/footer (chuỗi lặp cùng vị trí y, gồm cả dòng watermark có URL/email như S25), caption,
  tài liệu tham khảo, phụ lục, code (font monospace).
  - Tài liệu đi đường pdftotext không có tên font, nên luật `code` tắt và stats ghi `code_rule_disabled`.
  - Test chạy cả hai đường.
- [ ] **10. Đo trên mẫu thật.**
  - Target `make gate-check` (trong Docker) chạy cổng của engine trên `data/samples/` và so với `eval/expected_gates.tsv`.
    File này chỉ có mã ẩn danh và verdict mong đợi nên được commit.
  - Script chỉ in mã, verdict, extractor, `pages_without_text`; sai thì exit ≠ 0.
  - Script phân vùng in **khoảng trang** của từng vùng theo mã mẫu, không in chữ.
  - Kết quả ghi vào `docs/findings/zones.md` và `docs/findings/extraction.md` (mục mới, số đo của engine).

### Fixture (C4, D-c, AGENTS mục 6)

| Fixture | Nội dung | Kết quả phải ra | Trạng thái |
|---|---|---|---|
| `word_style`, `latex_style` | Đồ án tổng hợp đủ vùng, LaTeX không có ký tự dấu cách, `ﬁ`, NFD, gạch nối | OK; vùng khớp truth | có |
| `figure_heavy` | ~40% số trang là trang hình (ảnh phủ 20–60% trang, caption ngắn) | OK, `pages_without_text` = số trang hình | mới |
| `blank_40` | ~40% trang trắng xen giữa trang chữ | OK, `pages_without_text` đúng | mới |
| `blank_pages` | 80% trang trắng (bản xem trước chưa tải hết) | SCANNED_PDF (`no_text_layer`) | có |
| `scanned` | Mỗi trang là một ảnh | SCANNED_PDF (`image_pages`) | có |
| `vector_text` | Trang chỉ có nét vẽ vector mô phỏng dòng chữ, không có lớp chữ, không ảnh | SCANNED_PDF (`no_text_layer`) | mới |
| `legacy_tcvn3` | Font mã cũ TCVN3 | UNREADABLE_TEXT | có |
| `ascii_garbage` | Chữ tiếng Việt qua ánh xạ "glyph → chữ ASCII ngẫu nhiên" (ca khó nhất của findings 9.5), in thành PDF | UNREADABLE_TEXT | mới |
| `english` | ~85% đoạn tiếng Anh viết mới + tóm tắt tiếng Việt | OK | mới |
| `encrypted` | Cần user password | ENCRYPTED_PDF; có mật khẩu thì OK | có |
| `owner_password` | Chỉ có owner password (mở được, cấm copy), rất hay gặp ở đồ án | OK | mới |
| (unit test) | Vượt dung lượng / số trang (giới hạn hạ thấp trong test) | TOO_LARGE | mới |

Token `(cid:N)` chưa có fixture: ReportLab không sinh được font thiếu ToUnicode. Thay vào đó, test `normalize.py` bằng danh sách từ.

### Mẫu thật dùng trong M1

| Việc | Mẫu |
|---|---|
| Vùng `code` (monospace, font LMMono) | S32 |
| Mục lục, danh mục hình, tài liệu tham khảo, header/footer | S31 (LaTeX), S33 (Word qua ilovepdf) |
| Watermark URL/email | S25 |
| Độ bền: trích xuất cắt vụn, phải chạy dự phòng pdftotext | S30 |
| Độ bền: nhiều tiếng Anh/code | S20 |

### Tiêu chí nghiệm thu M1

1. `make lint type test` và `make test-docker` xanh; mypy strict cho `engine/`.
   `engine/` không import `service/`, sqlalchemy, celery, fastapi (test kiến trúc đã có).
2. Mọi fixture ở bảng trên ra đúng kết quả, trên cả hai extractor nếu fixture có chữ.
3. `make gate-check` trên 33 mẫu thật, bộ D-c phải đúng:
   - S20, S30, S31, S32, S33 → OK; S30 phải dùng extractor `pdftotext`; S32 phải giữ `pdfplumber` (vùng `code`).
   - S28 → UNREADABLE_TEXT.
   - S01, S22 → SCANNED_PDF (`image_pages`); S04, S19, S23, S29 → SCANNED_PDF (`no_text_layer`).
   - S26 → TOO_LARGE.
   - Mẫu viewer còn lại theo quyết định Q1: với P1/P2 là OK hết, như findings 9.1.
4. Phân vùng:
   - Trên fixture: ≥ 95% số dòng đúng nhãn truth, và 100% dòng mục lục/danh mục hình **không** bị gán `body`.
   - Trên S31/S32/S33: chủ dự án xem bảng khoảng trang của từng vùng và xác nhận bằng mắt.
5. Normalize/segment: có test cho `hoà/hòa`, `thuỷ/thủy`, `ﬁ`, gạch nối, NFD, PUA, `(cid:N)`, `<num>`, viết tắt.
   Với mọi token của fixture, truy ngược được về `Word` gốc có bbox nằm trong trang.
6. Log không chứa nội dung văn bản: test bắt log khi chạy fixture và kiểm không có token chữ nào.
7. Đo tốc độ (trang/giây) của trích xuất + cổng + phân vùng + chuẩn hóa trên mẫu thật, ghi vào findings.
   Không đặt mục tiêu tốc độ ở M1.

### Chờ PDF Word xuất thẳng (không chặn M1, chặn việc chốt ngưỡng)

- `use_text_flow=True` trên trang có bảng, text box, 2 cột (E1, `TẠM`).
- Mọi ngưỡng `TẠM` của cổng: trang gần trống 50 ký tự, 70% trang gần trống, 80% hợp lệ, 2% dính, `x_tolerance=1.5`,
  và ngưỡng mới của Q1.
- Luật header/footer với Word (header khác nhau theo section, trang đầu chương không có header).
- Khi có mẫu: chạy lại `make spike` và `make gate-check`, rồi ghi kết quả vào findings và DECISIONS.

### Câu hỏi cho chủ dự án

- **Q1 (chặn bước 5 của task 5): luật "đọc được".**
  - Luật (a) của 5.2 loại 17 mẫu đọc được, gồm S20, S30, S31, S32.
  - Các phương án:
    - P1 (đề xuất): chặn "âm tiết có dấu" + hư từ tiếng Anh;
    - P2: như P1 nhưng giữ luật (a) trong nhánh tài liệu chủ yếu ASCII;
    - P3: giữ nguyên 5.2.
  - Chi tiết và số đo: findings mục 9.3–9.6.
  - Lưu ý: chỉ bỏ hoặc hạ ngưỡng (a) thì chưa đủ. Với mẫu số của 5.2(b), S20 chỉ đạt 59,8% ở bước (c) và vẫn bị loại.
    Mẫu số phải bỏ **mọi** token ASCII khác âm tiết, ở cả P1 lẫn P2.
- **Q2: lý do của SCANNED_PDF.**
  - Contract mục 8 không có trường `message`/`detail`, nên chưa trả `reason` ra ngoài; engine vẫn tính và ghi stats/log.
  - Có muốn thêm trường tùy chọn (additive, ví dụ `error_detail`) vào contract ở M4 không?
- **Q3: S32 lệch tỷ lệ raw 11 điểm** (75,5% so với 64,5%). Chủ dự án đo bằng công cụ/cách tách token nào?
  Không chặn: verdict không đổi.
- **Q4:** xin 1–2 PDF thật chủ yếu tiếng Anh, để kiểm mục "tài liệu chủ yếu tiếng Anh → OK" của D-c trên dữ liệu thật.
- **Q5:** xin 3–5 PDF đồ án Word xuất thẳng (không qua công cụ chuyển đổi).
- **Q6: chọn extractor sát nút** (findings 9.7).
  - S20 chuyển sang pdftotext chỉ vì hơn 0,09 điểm tỷ lệ thô, và mất luật vùng `code`.
  - Đề xuất: chỉ giữ pdftotext khi tỷ lệ thô cao hơn ≥ 2 điểm (TẠM, trong `config.py`).
    Kết quả: S20 và S32 giữ pdfplumber, S30 vẫn dùng pdftotext.
  - Việc này sửa luật D-e đã duyệt, nên cần xác nhận.

### Quyết định TẠM sẽ ghi vào DECISIONS khi làm (rẻ để đổi lại)

- Exception nghiệp vụ đặt trong `engine/models.py`, không thêm file ngoài cây thư mục của AGENTS mục 3.
- Bộ phân loại âm tiết sống trong `engine/extract/quality.py`; `eval/` import từ engine.
- XHTML của `pdftotext -bbox-layout` được parse bằng `xml.etree`. Đây là output của poppler, không phải XML do người dùng gửi.
- `eval/expected_gates.tsv` (mã ẩn danh → verdict mong đợi) được commit; bảng mã ↔ tên file vẫn git-ignored.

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
