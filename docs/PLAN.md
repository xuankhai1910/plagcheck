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

**Trạng thái: xong, chủ dự án duyệt 2026-12-04** (DECISIONS 2026-12-04). Q1–Q6 đã có trả lời (cuối mục này).

- Nguồn: ARCHITECTURE 3.5–3.7 và 5.2; `docs/findings/extraction.md` mục 8–9.
- Mỗi task là một commit, chạy `make lint type test` trước khi commit; task cần poppler thì chạy thêm `make test-docker`.

### Task

- [x] **1. `engine/models.py`.** Dataclass `frozen=True, slots=True`:
  - `Word` gồm text, số trang, bbox, tên font và cỡ chữ (hai trường cuối là `None` với pdftotext).
  - `Line`, `Page` gồm kích thước, số ký tự, độ phủ ảnh, cờ gần trống.
  - `Token` gồm dạng chuẩn hóa và chỉ số các `Word` gốc.
  - `Sentence`.
  - `ExtractionResult` gồm các trang, extractor, `pages_without_text` và thống kê cổng.
  - Exception nghiệp vụ có `error_code`.
  - Test: bất biến, bbox nằm trong trang.
- [x] **2. Bộ phân loại âm tiết vào engine.** Chuyển `eval/vn_syllable.py` vào `engine/extract/quality.py`,
  để `eval/` import lại từ engine (một bản code duy nhất). Test hiện có chuyển theo.
- [x] **3. `extract/plumber.py`.**
  - `extract_words(x_tolerance=1.5, use_text_flow=True)` lấy thêm tên font và cỡ chữ.
  - Đếm trang gần trống và độ phủ ảnh mỗi trang.
  - Phát hiện mật khẩu (`ENCRYPTED_PDF`), quá số trang, quá dung lượng (`TOO_LARGE`).
  - Hạ log `pdfminer` (findings 4.5).
- [x] **4. `extract/poppler.py`.**
  - Chạy `pdftotext -bbox-layout -enc UTF-8`, timeout 120 s.
  - Parse XHTML (`page`/`line`/`word`, tọa độ `xMin…yMax`) bằng `xml.etree` của thư viện chuẩn, không thêm dependency.
  - Từ chối pdftotext không phải poppler.
  - Test trong Docker: tọa độ từ pdftotext khớp pdfplumber trên fixture (sai lệch ≤ 1 pt ở `x0`, `x1`, `bottom`; cạnh trên xem DECISIONS).
- [x] **5. `extract/quality.py`: cổng theo ARCHITECTURE 5.2.**
  - Bước 1: giới hạn.
  - Bước 2: SCANNED_PDF, với lý do nội bộ `image_pages` / `no_text_layer` ghi vào stats và log.
  - Bước 3–4: chọn extractor theo luật Q6 (bản qua bước 5; cùng qua/cùng trượt thì pdftotext cần hơn ≥ 2 điểm tỷ lệ thô).
  - Bước 5: luật P1 (Q1): nhánh `vi` / `other`, mẫu số từng tỷ lệ như bảng của ARCHITECTURE 5.2, danh sách hư từ cố định có test.
  - Ghi `pages_without_text`, `extractor`, nhánh, mọi tỷ lệ, lý do trượt, số trang có tỷ lệ hợp lệ < 80% (chỉ stats).
  - Kết quả cổng và exception mang lý do có cấu trúc (bước, nhánh, điều kiện trượt, tỷ lệ), để M4 chỉ cần serialize ra `error_detail`.
  - Mọi ngưỡng lấy từ `config.py`, nhóm `quality` (đã thêm `min_accented_syllable_ratio`, `min_function_word_ratio`,
    `extractor_switch_min_gain`, nhãn TẠM).
  - Spike `eval/extract_spike.py` gọi lại hàm cổng của engine, không giữ bản cài đặt thứ hai.
- [x] **6. Fixture mới trong `tests/fixtures/make_pdfs.py`** (xem bảng fixture bên dưới). Số đo: findings mục 9.9.
- [x] **7. `normalize.py`.**
  - NFC, thống nhất kiểu bỏ dấu (`hoà` = `hòa`, `thuỷ` = `thủy`), lowercase, bỏ dấu câu, số → `<num>`.
  - Ligature U+FB00–FB06 (pdftotext giữ nguyên `ﬁ`).
  - Bỏ ký tự PUA và token `(cid:N)`, có đếm vào stats.
  - Gộp từ ngắt dòng bằng gạch nối.
  - Mỗi `Token` giữ danh sách `Word` gốc, nên giữ được (trang, bbox); token gộp từ 2 dòng giữ 2 bbox.
- [x] **8. `segment.py`.**
  - Cắt câu ở `. ? ! ;`, có danh sách viết tắt (`TS.`, `ThS.`, `PGS.`, `v.v.`, `Tp.`, `TP.`).
  - Ngắt câu ở đầu mục, bullet, đổi vùng.
  - Không lọc câu ngắn: `min_sentence_tokens` dùng ở M2.
- [x] **9. `zones.py`: luật ARCHITECTURE 3.6.** Các vùng: bìa, mục lục, danh mục hình/bảng (dòng dấu chấm dẫn + số trang),
  header/footer (chuỗi lặp cùng vị trí y, gồm cả dòng watermark có URL/email như S25), caption,
  tài liệu tham khảo, phụ lục, code (font monospace).
  - Tài liệu đi đường pdftotext không có tên font, nên luật `code` tắt và stats ghi `code_rule_disabled`.
    Kết quả của tài liệu đó mang cờ `code_detection: off` (DECISIONS 2026-12-04).
  - Test chạy cả hai đường. Số đo: `docs/findings/zones.md`.
- [x] **10. Đo trên mẫu thật.**
  - Target `make gate-check` (trong Docker) chạy cổng của engine trên `data/samples/` và fixture tổng hợp,
    so với `eval/expected_gates.tsv` (mẫu thật) và truth JSON (fixture).
    File TSV chỉ có mã ẩn danh, verdict, extractor mong đợi và cột "bắt buộc" nên được commit.
  - Mã mẫu lấy từ `eval/out/sample_ids.tsv` có sẵn; file mới chưa có mã thì script dừng, không tự đánh số
    (S31–S33 được đánh số theo thứ tự giao, không theo tên file).
  - Script in từng mẫu: mã, verdict, lý do, nhánh, các tỷ lệ của ARCHITECTURE 5.2, extractor, `pages_without_text`,
    số trang có tỷ lệ hợp lệ < 80%. Không in chữ. Sai ở mẫu bắt buộc thì exit ≠ 0; sai ở mẫu không bắt buộc thì chỉ in.
  - Script phân vùng in **khoảng trang** của từng vùng theo mã mẫu, không in chữ.
  - Kết quả ghi vào `docs/findings/zones.md` và `docs/findings/extraction.md` (mục mới, số đo của engine).
  - Đã làm: `make gate-check` (`eval/gate_check.py`, findings/extraction.md mục 10),
    `make zone-ranges` (`eval/zone_ranges.py`: khoảng trang + tốc độ, findings/zones.md mục 2 và 8).

### Fixture (C4, D-c, AGENTS mục 6)

| Fixture | Nội dung | Kết quả phải ra | Trạng thái |
|---|---|---|---|
| `word_style`, `latex_style` | Đồ án tổng hợp đủ vùng, LaTeX không có ký tự dấu cách, `ﬁ`, NFD, gạch nối | OK; vùng khớp truth | có |
| `figure_heavy` | ~40% số trang là trang hình (ảnh phủ 20–60% trang, caption ngắn) | OK, `pages_without_text` = số trang hình | có |
| `blank_40` | ~40% trang trắng xen giữa trang chữ | OK, `pages_without_text` đúng | có |
| `blank_pages` | 80% trang trắng (bản xem trước chưa tải hết) | SCANNED_PDF (`no_text_layer`) | có |
| `scanned` | Mỗi trang là một ảnh | SCANNED_PDF (`image_pages`) | có |
| `vector_text` | Trang chỉ có nét vẽ vector mô phỏng dòng chữ, không có lớp chữ, không ảnh | SCANNED_PDF (`no_text_layer`) | có |
| `legacy_tcvn3` | Font mã cũ TCVN3 | UNREADABLE_TEXT | có |
| `ascii_garbage` | Chữ tiếng Việt qua ánh xạ "glyph → chữ ASCII ngẫu nhiên" (ca khó nhất của findings 9.5), in thành PDF | UNREADABLE_TEXT | có |
| `garbage_english` | Thân bài là rác ASCII (≥ 80% token), kèm abstract và tài liệu tham khảo tiếng Anh thật (Q1) | UNREADABLE_TEXT | có |
| `english` | ~85% đoạn tiếng Anh viết mới + tóm tắt tiếng Việt | OK (đo được: nhánh `vi`, findings 9.9) | có |
| `code_heavy` | Tiếng Việt có ~30% token là code (Q1) | OK | có |
| `encrypted` | Cần user password | ENCRYPTED_PDF; có mật khẩu thì OK | có |
| `owner_password` | Chỉ có owner password (mở được, cấm copy), rất hay gặp ở đồ án | OK | có |
| (unit test) | Vượt dung lượng / số trang (giới hạn hạ thấp trong test) | TOO_LARGE | có |

Token `(cid:N)` chưa có fixture: ReportLab không sinh được font thiếu ToUnicode. Thay vào đó, test `normalize.py` bằng danh sách từ.
Test của fixture `garbage_english` và `code_heavy` kiểm cả thành phần của chúng (tỷ lệ token rác ≥ 80%, tỷ lệ token code ≈ 30%),
và findings ghi tỷ lệ hư từ đo được trên `garbage_english`: lề so với ngưỡng 10% hẹp, không chỉnh fixture để nới lề.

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
3. `make gate-check` qua toàn bộ bộ D-c và 2 fixture mới của Q1 (`garbage_english`, `code_heavy`).
   Mẫu thật **bắt buộc** (sai thì exit ≠ 0; cột "bắt buộc" của `eval/expected_gates.tsv`):
   - S20, S30, S31, S32, S33 → OK; S30 phải dùng extractor `pdftotext`; S20 và S32 phải giữ `pdfplumber` (vùng `code`, Q6).
   - S28 → UNREADABLE_TEXT.
   - S01, S22 → SCANNED_PDF (`image_pages`); S04, S19, S23, S29 → SCANNED_PDF (`no_text_layer`).
   - S26 → TOO_LARGE.
   - Chủ dự án nói "với 30 mẫu viewer, chỉ S20/S28/S30 bắt buộc". 7 mẫu scan/quá lớn ở trên cũng là mẫu viewer
     nhưng nằm trong D-c. Chủ dự án giữ cả 7 làm bắt buộc, làm test hồi quy cho việc từ chối (CHỐT 2026-12-04).
   - Mẫu viewer còn lại (S02, S03, S05–S18, S21, S24, S25, S27): in số, không chặn. Mô phỏng P1 cho OK hết (findings 9.8).
4. Phân vùng:
   - Trên fixture: ≥ 95% số dòng đúng nhãn truth, và 100% dòng mục lục/danh mục hình **không** bị gán `body`.
   - Trên S31/S32/S33: chủ dự án xem bảng khoảng trang của từng vùng và xác nhận bằng mắt. **Đã xác nhận 2026-12-04**
     (S32 không có mục tài liệu tham khảo).
   - Đường pdftotext: tính truth `code` → `body`; tỷ lệ so với nguyên truth in làm số theo dõi (CHỐT 2026-12-04).
5. Normalize/segment: có test cho `hoà/hòa`, `thuỷ/thủy`, `ﬁ`, gạch nối, NFD, PUA, `(cid:N)`, `<num>`, viết tắt.
   Với mọi token của fixture, truy ngược được về `Word` gốc có bbox nằm trong trang.
6. Log không chứa nội dung văn bản: test bắt log khi chạy fixture và kiểm không có token chữ nào.
7. Đo tốc độ (trang/giây) của trích xuất + cổng + phân vùng + chuẩn hóa trên mẫu thật, ghi vào findings.
   Không đặt mục tiêu tốc độ ở M1.

### Ngưỡng chờ mẫu (không chặn M1, chặn việc chốt ngưỡng)

M1 không chờ mẫu (Q4, Q5). Khi có mẫu: chạy lại `make spike` và `make gate-check`, ghi kết quả vào findings và DECISIONS.

| Ngưỡng / luật `TẠM` | Chờ mẫu |
|---|---|
| Nhánh `other`: hư từ / `L` ≥ 10%, danh sách 50 hư từ | Q4: PDF thật chủ yếu tiếng Anh |
| Chọn nhánh: âm tiết có dấu / `L` ≥ 10%, `D` / `L` ≥ 30% | Q4 |
| `use_text_flow=True` trên trang có bảng, text box, 2 cột (E1) | Q5: PDF đồ án Word xuất thẳng |
| Trang gần trống < 50 ký tự; SCANNED_PDF khi > 70% trang gần trống | Q5 |
| Hợp lệ thô < 80% hoặc dính > 2% thì chạy pdftotext; nhánh `vi` cần hợp lệ / `D` ≥ 80%, dính ≤ 2% | Q5 |
| `x_tolerance=1.5` | Q5 |
| pdftotext cần hơn ≥ 2 điểm tỷ lệ thô khi cả hai bản cùng qua/cùng trượt (Q6) | Q5 |
| Luật header/footer với Word (header khác nhau theo section, trang đầu chương không có header) | Q5 |
| `extraction.pdftotext_join_gap` = 0,1: gộp mảnh từ của `pdftotext -bbox-layout` (đo trên S30, S06, S31; findings 9.10) | Thêm PDF phải chạy pdftotext dự phòng (như S30), và Q5 |
| `zones.edge_band` = 0,10 (đo vị trí số trang trên 25 mẫu; S07 có số trang cách mép 10–12% vẫn lọt, chủ dự án chấp nhận 2026-12-04) | Q5, thêm PDF gốc của nhiều khoa |
| Watermark URL/email: cùng y ± 1% chiều cao, trên ≥ 50% số trang (chỉ S25 có watermark thật) | PDF tải từ các trang tài liệu khác, watermark chỉ trên một số trang |
| Ngưỡng vùng chưa đo: `max_cover_pages` 5, `toc_entry_page_share` 0,5, `appendix_min_page_share` 0,5, `code_font_share` 0,5, caption (lệch tâm 5%, rộng ≤ 85%), `heading_max_words` 12 | Q5, thêm PDF gốc như S31–S33 |
| Danh mục chữ viết tắt, lời cảm ơn, lời cam đoan vẫn là `body` | Không chờ mẫu: chờ số đo của M2 (`sentence_df`) |

### Câu hỏi cho chủ dự án (đã trả lời 2026-12-03, chi tiết ở DECISIONS)

- **Q1: luật "đọc được"** → P1 (TẠM). Bỏ luật (a); mẫu số bỏ mọi token ASCII khác âm tiết; nhánh `vi` / `other`;
  tỷ lệ hư từ tính trên mọi token chữ, gồm cả rác. Thêm 2 fixture `garbage_english`, `code_heavy` vào bộ D-c.
- **Q2: lý do của SCANNED_PDF** → có: M4 thêm `error_detail` (tùy chọn, nullable, chỉ thêm).
- **Q3: S32 lệch tỷ lệ thô** → số của spike là chuẩn; chủ dự án đo nhanh bằng script khác. Đóng.
- **Q4, Q5: mẫu PDF tiếng Anh, PDF Word xuất thẳng** → chủ dự án gửi sau; M1 không chờ (bảng "Ngưỡng chờ mẫu" ở trên).
- **Q6: chọn extractor sát nút** → duyệt (TẠM), sửa D-e: bản duy nhất qua bước 5 được giữ;
  cùng qua/cùng trượt thì pdftotext cần hơn ≥ 2 điểm tỷ lệ thô. Mô phỏng lại 33 mẫu: findings 9.8.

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
- [ ] Trường tùy chọn `error_detail` (nullable, chỉ thêm, không đổi trường cũ) cho check/document lỗi (Q2 của M1):
  lý do của `SCANNED_PDF` (`image_pages` / `no_text_layer`) và `UNREADABLE_TEXT` (nhánh, điều kiện trượt, tỷ lệ).
  Dạng JSON chốt trong kế hoạch M4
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
