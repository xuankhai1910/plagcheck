# Thiết kế kiến trúc – Plagiarism Check Service v0.1

Nov 28, 2026 · @Lamm

Service là một backend Python độc lập, không có giao diện: app .NET 8 + Angular gửi file sang, service kiểm tra trùng lặp với kho tài liệu của trường, sinh report PDF + file highlight rồi báo kết quả qua webhook. Thuật toán lõi là fingerprinting (shingle + winnowing) cộng so khớp mờ theo câu; không dùng AI/embedding ở v1.

## 1. Phạm vi và quyết định đã chốt

| Chủ đề | Quyết định | Hệ quả thiết kế |
| --- | --- | --- |
| Kho tài liệu | Kho chính thức của trường: bài nộp bản cuối + tài liệu nạp từ nguồn khác (luận văn, bài báo, giáo trình…) | Ingest tăng dần, mỗi tài liệu có `source_id`, `collection`, `visibility` |
| Tài liệu đem kiểm tra | Không bao giờ vào kho | Fingerprint của bài check chỉ dùng trong job, không ghi vào index |
| Người gọi | Chỉ app .NET (service-to-service) | Không có user/login trong service; xác thực bằng API key |
| Đầu ra | `report.pdf` (kiểu Coopy) + `highlight.pdf` (PDF gốc có tô màu) | Template PDF là deliverable chính; JSON chỉ dùng nội bộ |
| Lịch sử | Angular hiển thị từ DB của .NET; .NET tự lưu 2 file PDF + summary | Service chỉ giữ file tạm vài ngày; summary nhỏ giữ lâu cho thống kê |
| Tỷ lệ trùng | Tính cả `word_coverage` (số chính) và `sentence_ratio` (để so với Coopy) | Cùng một bước tính, không tốn thêm công |
| Hạ tầng | 1 người, 100 ngày, chỉ CPU, model chạy local | Semantic/GPU để sau v1 |
| Nguồn ngoài (Internet) | Để sau | Chỉ chừa interface `CandidateRetriever` |

Ngoài phạm vi v1: DOCX, PDF scan (OCR), semantic similarity, nguồn Internet, phát hiện trích dẫn hợp lệ tự động.

## 2. Tổng quan kiến trúc

&#91;embedded content: kiến trúc service · 4 thành phần hạ tầng, 8 bước xử lý\]

Ingest (`POST /v1/documents`) chạy bước 1–4 rồi ghi fingerprint vào Postgres; check (`POST /v1/checks`) chạy đủ 1–8 và không ghi gì vào index. Sau khi nhận webhook, .NET gọi `GET` để tải 2 file PDF về lưu.

## 3. Từng thành phần

Service gồm 12 module. 4 module đầu là hạ tầng thông thường; module 5–10 là lõi kiểm tra và quyết định chất lượng; 11–12 là vận hành.

### 3.1 API (FastAPI)

- **Nhiệm vụ:** nhận file từ app .NET, kiểm tra hợp lệ, tạo bản ghi, đẩy job vào queue, trả `202 + id`; cho tải `report.pdf` / `highlight.pdf`; CRUD tài liệu kho.
- **Công nghệ:** FastAPI + Uvicorn, Pydantic v2, SQLAlchemy 2 + Alembic.
- **Cách làm:** xác thực header `X-API-Key`; ghi file upload thẳng xuống đĩa theo stream (không đọc hết vào RAM); kiểm tra magic bytes `%PDF`, dung lượng, số trang, PDF có mật khẩu; `request_id` unique để .NET gửi lại không tạo trùng job.
- **Khó:** ít. Chỉ cần chốt contract sớm để bên .NET sinh client từ OpenAPI.

### 3.2 Queue và worker (Celery + Redis)

- **Nhiệm vụ:** chạy các tác vụ nặng ngoài request: ingest, check, sinh PDF, gửi webhook, dọn dẹp.
- **Cách làm:** 4 queue riêng — `check` (ưu tiên), `ingest` (nạp kho hàng loạt không chặn check), `webhook`, `maintenance`. Cấu hình `prefetch=1`, `acks_late`, giới hạn thời gian mỗi task, `max_tasks_per_child` để tránh rò RAM từ thư viện PDF. Celery beat chạy dọn file hết hạn. Theo dõi bằng Flower.
- **Hai service worker** (M4 T6b), cùng image: `worker` nghe `check`, `ingest`; `worker-io` nghe `webhook`, `maintenance` (gửi webhook, poll outbox, sweeper). Check dài không làm trễ webhook và sweep; container `worker` chết thì sweeper ở `worker-io` vẫn đánh `failed` các check kẹt. `beat` là service riêng, chỉ gửi lịch.
- **Kho trong RAM** (tới M3) chỉ nạp ở worker nghe queue cần kho (`check`). `ingest` không cần: trích xuất và fingerprint không đọc kho (TẠM, DECISIONS 2026-12-17).
- **Khó:** task CPU dài, file PDF lỗi làm treo worker → luôn có timeout và trạng thái `failed` kèm mã lỗi.

### 3.3 Lưu file

- **Nhiệm vụ:** giữ PDF gốc của kho, file check tạm và 2 file kết quả.
- **Cách làm:** Docker volume, đường dẫn `corpus/<yyyy>/<uuid>.pdf`, `checks/<yyyy-mm-dd>/<uuid>/...`; truy cập qua interface `Storage` để sau thay bằng S3-compatible.
- **Quan trọng:** **giữ PDF gốc của kho vĩnh viễn**. Khi cải tiến trích xuất hay đổi tham số fingerprint, phải chạy lại toàn kho từ bản gốc.

### 3.4 Repository (PostgreSQL)

- **Nhiệm vụ:** metadata tài liệu, câu đã chuẩn hóa, bảng fingerprint, thống kê DF, bản ghi check, outbox webhook.
- **Khó:** bảng fingerprint lớn nhanh (khoảng 6–8 nghìn dòng mỗi đồ án) → xem mục 7 và mục 10.

### 3.5 Extractor (trích xuất PDF)

- **Nhiệm vụ:** PDF → danh sách trang → dòng → từ, mỗi từ có `bbox`, font, cỡ chữ.
- **Công nghệ:** **pdfplumber** (dựa trên pdfminer.six) làm chính; `pdftotext` (poppler) làm đường dự phòng/so chéo. Lý do chọn xem mục 5 (đã test thật).
- **Cách làm:** pdfplumber `extract_words(x_tolerance=1.5, use_text_flow=True)`; phát hiện trang scan (gần như không có text nhưng có ảnh phủ gần hết trang) và PDF không có lớp text; phát hiện text rác do font cũ (VNI/TCVN3) bằng tỷ lệ âm tiết tiếng Việt hợp lệ; text kém hoặc nhiều từ dính thì chạy lại bằng `pdftotext -bbox-layout` và giữ bản tốt hơn (mục 5.2); sửa ligature (`ﬁ` → `fi`), gộp từ bị ngắt dòng bằng gạch nối.
- **Khó:** có. Phần này quyết định 50% chất lượng toàn hệ thống.

### 3.6 Structure analyzer (phân loại vùng)

- **Nhiệm vụ:** gắn nhãn mỗi dòng: `cover`, `toc`, `list_of_figures`, `header_footer`, `caption`, `body`, `references`, `appendix`, `code`, `unreadable`. Chỉ `body` (và tuỳ chọn `caption`) được đem so khớp.
- **Công nghệ:** luật (rule-based), không ML.
- **Luật chính:**
  - Mục lục / danh mục hình: trang có tiêu đề `MỤC LỤC`, `DANH MỤC HÌNH/BẢNG`; dòng có dấu chấm dẫn `. . .` và kết thúc bằng số trang. Đây là lỗi 5/7 kết quả của Coopy.
  - Header/footer: cùng một chuỗi lặp lại ở cùng vị trí y trên nhiều trang.
  - Tài liệu tham khảo: từ tiêu đề `TÀI LIỆU THAM KHẢO` đến hết (hoặc đến `PHỤ LỤC`).
  - Caption: dòng bắt đầu `Hình x.y`, `Bảng x.y`.
  - Code: font monospace (pdfplumber cho biết tên font), hợp với luật theo nội dung (ký tự `{}();=<>[]`, từ khóa, camelCase / snake_case, thụt lề, ít âm tiết tiếng Việt; làm mượt theo khối). Đường `pdftotext` không có tên font nên chỉ dùng luật nội dung (`code_detection: content`). Dòng văn xuôi tiếng Việt không bao giờ là `code` (DECISIONS 2026-12-07).
  - Trang không đọc được (cổng theo trang, sau các luật trên): xét trang không gần trống có dòng `body` / `caption`, trên từ của dòng không phải `code` / `header_footer`. Trang đọc được khi âm tiết có dấu / L ≥ 10% **hoặc** hư từ tiếng Anh / L ≥ 10% **hoặc** âm tiết hợp lệ thô / L ≥ 50% (ngưỡng TẠM, trong `Settings.quality`). Trang trượt: dòng `body` / `caption` thành `unreadable` (không so, tính vào `excluded_ratio`), số trang ghi vào `pages_unreadable`. Áp cho cả bài kiểm tra và tài liệu kho. Chi tiết: findings/page-gate.md.
  - Bìa: mọi trang trước `LỜI CẢM ƠN` / `LỜI MỞ ĐẦU` / `CHƯƠNG 1`.
- **Khó:** mỗi khoa một mẫu trình bày. Cần test trên nhiều PDF thật; luật sẽ phải bổ sung dần.

### 3.7 Normalizer + Segmenter

- **Nhiệm vụ:** chuẩn hóa văn bản và cắt thành câu, **giữ ánh xạ về từ gốc và tọa độ trên PDF** (cần cho highlight).
- **Cách làm:** Unicode NFC; thống nhất kiểu bỏ dấu (`hoà` = `hòa`, `thuỷ` = `thủy`); lowercase; bỏ dấu câu; số → token `<num>`. Cắt câu bằng luật (dấu `. ? ! ;` + danh sách viết tắt `TS.`, `v.v.`, `Tp.`) + ngắt ở đầu mục, bullet. Token = âm tiết (cách nhau bằng dấu cách), không cần tách từ.
- **Thư viện:** tự viết (\~200 dòng) + `unicodedata`, `regex`. Không dùng underthesea/pyvi: token = âm tiết, không cần tách từ.

### 3.8 Fingerprinter

- **Nhiệm vụ:** biến chuỗi âm tiết thành tập hash đại diện, kèm vị trí.
- **Thuật toán:** shingle k âm tiết → hash 64-bit (`xxhash`) → winnowing cửa sổ w. Chi tiết mục 4.
- **Khó:** không khó viết; khó ở chọn k, w → chọn bằng benchmark.

### 3.9 Candidate retriever

- **Nhiệm vụ:** từ fingerprint của bài check, tìm top-K tài liệu trong kho có nhiều hash chung nhất.
- **Cách làm:** 1 truy vấn SQL `JOIN` bảng fingerprint, bỏ hash có DF cao, `GROUP BY doc_id`, xếp hạng. Là interface `CandidateRetriever` để sau cắm thêm BM25, vector, Internet.

### 3.10 Aligner + Scorer

- **Nhiệm vụ:** với mỗi ứng viên, ghép câu bài check ↔ câu nguồn, chấm điểm, gộp thành đoạn, lọc nhiễu, tính tỷ lệ.
- **Thư viện:** `rapidfuzz` (so khớp mờ, tính đoạn khớp để highlight từng từ).
- **Khó:** chỉnh ngưỡng sao cho ít false positive — phải dựa vào eval set.

### 3.11 Report generator

- **Nhiệm vụ:** sinh `report.pdf` (Jinja2 + WeasyPrint) và `highlight.pdf` (PyMuPDF thêm annotation lên PDF gốc). Chi tiết mục 6.

### 3.12 Webhook dispatcher + Cleanup

- **Webhook:** job xong → ghi event vào bảng `outbox` trong cùng transaction → worker `webhook` gửi POST có chữ ký HMAC-SHA256, retry backoff (1m, 5m, 30m, 2h, 6h, 24h rồi bỏ; D7 TẠM), đánh dấu `delivered` khi .NET trả 2xx.
- **Cleanup:** Celery beat xóa file bài check và 2 PDF kết quả sau `RESULT_TTL` (mặc định 7 ngày), giữ dòng summary.
- **CLI quản trị (Typer):** `import-folder`, `reindex --all`, `stats`, `delete-document`.

## 4. Thuật toán phát hiện trùng

Pipeline 2 tầng: fingerprint để tìm nhanh tài liệu nghi ngờ, rồi so khớp chi tiết theo câu bằng LCS. Mọi tham số dưới đây là giá trị khởi đầu, sẽ chỉnh bằng eval set.

### 4.1 Fingerprint: shingle + winnowing

1. Chuỗi âm tiết đã chuẩn hóa của phần `body`: `t1 t2 t3 …`
2. Shingle = mọi cụm k âm tiết liên tiếp, **k = 5** (≈ 2–3 từ tiếng Việt). Hash mỗi shingle thành số 64-bit bằng xxhash.
3. Winnowing: trượt cửa sổ **w = 8** hash liên tiếp, lấy hash nhỏ nhất trong mỗi cửa sổ (bỏ trùng). Mỗi fingerprint giữ `(hash, vị trí âm tiết)`.
4. Bảo đảm toán học: mọi đoạn chung dài ≥ w + k − 1 = **12 âm tiết** chắc chắn có ít nhất 1 fingerprint chung; đoạn chung < 5 âm tiết không bao giờ khớp. Mật độ ≈ 2/(w+1) ≈ 22%, tức khoảng 6.000 fingerprint cho một đồ án 27.000 âm tiết.
5. Vì sao chịu được sửa nhẹ: đổi 1 từ chỉ phá khoảng k shingle quanh nó; các đoạn còn lại vẫn sinh fingerprint chung.

### 4.2 Truy xuất ứng viên

- Bỏ các hash có DF cao (xuất hiện ở > max(5, 1% số tài liệu kho)) — đó là cụm từ phổ biến.
- Điểm tài liệu = số hash chung phân biệt. Giữ tài liệu có ≥ 3 hash chung, lấy **top K = 50**.
- Loại theo `exclude_external_ids` và bộ lọc `sources` của request.

### 4.3 So khớp chi tiết theo câu

Với mỗi ứng viên: đổi các cặp vị trí hash chung thành cặp câu `(câu check, câu nguồn)` làm "neo", xét thêm các câu lân cận ±2 quanh neo (để bắt câu bị sửa nhiều hơn nằm cạnh câu copy). Mỗi cặp được chấm bằng độ tương đồng LCS trên chuỗi âm tiết (`rapidfuzz.distance.Indel`):

```latex
\mathrm{sim}(a,b) = \frac{2\,\mathrm{LCS}(a,b)}{|a| + |b|}
```

- ≥ 0.90 → **nguyên văn**; 0.70–0.90 → **gần nguyên văn**; < 0.70 → bỏ (v1).
- Câu check < 8 âm tiết không xét (Coopy dùng < 7 từ).
- Các từ nằm trong đoạn khớp của LCS là từ được highlight.
- **Cửa sổ con (M2, 2026-12-04):** khi một câu dài ≥ 1,5 lần câu kia (thường do tiêu đề hay dòng không có dấu kết câu dính vào câu chép, ở bài check hoặc ở nguồn), câu dài được chấm thêm bằng cửa sổ tốt nhất có độ dài bằng câu ngắn (±2 âm tiết). Chỉ xét cửa sổ khi câu ngắn ≥ 12 âm tiết và cửa sổ chứa một fingerprint chung của hai câu. sim của cặp là max(cả câu, cửa sổ). Chỉ các từ trong LCS của cửa sổ được highlight và được tính. Vẫn một match cho mỗi (câu check, tài liệu nguồn). Tham số ở `AlignSettings` (TẠM).
- Câu check liền nhau khớp với câu nguồn liền nhau (cách ≤ 1 câu) → gộp thành một **đoạn trùng**.

Ví dụ đã chạy thật với công thức trên (3 cặp đầu lấy từ report Coopy):

| Câu check | Câu nguồn | sim | Kết quả |
| --- | --- | --- | --- |
| Dưới đây là một số hình ảnh về các giao diện chức năng chính của hệ thống | dưới đây là một số thiết kế sơ lược về giao diện của một vài chức năng trong hệ thống | 0.65 | Bỏ (Coopy báo trùng) |
| Chương 2: Giới thiệu các cơ sở lý thuyết và công nghệ nền tảng… | chương 2: cơ sở lý thuyết: giới thiệu ngắn gọn các công nghệ nền tảng… | 0.59 | Bỏ (Coopy báo trùng) |
| Giá trị cosine nằm trong khoảng từ −1 đến 1 | giá trị của cosine similarity nằm trong khoảng từ -1 đến 1 | 0.91 | Nguyên văn (đúng là trùng, dù là định nghĩa phổ biến) |
| Hệ thống sử dụng thuật toán winnowing để phát hiện các đoạn văn bản bị sao chép | Hệ thống dùng thuật toán winnowing nhằm phát hiện những đoạn văn bản sao chép | 0.75 | Gần nguyên văn (sửa nhẹ 4 chỗ) |

Tao có thử thêm độ bao phủ 3-gram (containment): nó chỉ được 0.13 cho câu sửa nhẹ ở dòng cuối, tức quá khắt khi thay từ rải rác. Vì vậy LCS là điểm chính; containment chỉ dùng làm chỉ số phụ nếu benchmark cho thấy có ích.

### 4.4 Lọc nhiễu

1. Theo vùng (3.6): chỉ so phần `body`; phần bị loại được thống kê số từ trong report.
2. Theo độ dài: câu < 8 âm tiết.
3. **Câu phổ biến theo DF:** hash của câu đã chuẩn hóa có mặt ở ≥ N tài liệu kho (khởi đầu N = 5) → gắn nhãn `phổ biến`, không tính vào %, vẫn liệt kê riêng. Bộ lọc này tự tốt lên khi kho lớn dần.
4. Danh sách cụm từ mẫu do admin cấu hình (ví dụ các câu trong mẫu đồ án của khoa).

### 4.5 Tính tỷ lệ

- `eligible_words` = số âm tiết thuộc câu `body` ≥ 8 âm tiết.
- `word_coverage` = số âm tiết được highlight (hợp của mọi nguồn, mỗi âm tiết tính 1 lần) / `eligible_words`.
- `sentence_ratio` = số câu có khớp / số câu hợp lệ (cách của Coopy).
- Theo từng nguồn: mỗi âm tiết được gán cho nguồn khớp tốt nhất → các % theo nguồn **cộng lại đúng bằng % tổng** (Coopy không có tính chất này).
- Tách theo nhóm `source_id` (nội bộ / nguồn khác / Internet) và theo loại khớp (nguyên văn / gần nguyên văn).
- Mức cảnh báo: ngưỡng cấu hình được, mặc định lấy theo Coopy (< 2% thấp, 2–15% trung bình, > 15% cao).

### 4.6 Pseudo-code

```python
def check(pdf, opts):
    doc   = extract(pdf)                      # trang > dòng > từ + bbox + font
    zones = classify(doc)                     # cover/toc/body/refs/...
    sents = segment(normalize(body_of(doc, zones)))   # giữ map từ -> bbox
    fps   = winnow(shingles(sents, k=5), w=8)
    cands = retriever.top_k(fps, k=50, exclude=opts.exclude)
    matches = []
    for src in cands:
        for q, s in anchor_pairs(fps, src, neighbors=2):
            score, blocks = lcs_sim(q.tokens, s.tokens)
            if len(q.tokens) >= 8 and score >= 0.70 and not is_common(q):
                matches.append(Match(q, s, src, score, blocks))
    passages = merge_adjacent(matches)
    stats    = score_coverage(sents, passages)    # word_coverage, sentence_ratio, per source
    return render_report(stats, passages), render_highlight(pdf, passages)
```

## 5. Trích xuất PDF tiếng Việt: kết quả test thật

Chọn **pdfplumber** làm extractor chính: trên file `highlight_1.pdf` (90 trang, xuất từ LaTeX), PyMuPDF dính liền khoảng 11% ranh giới âm tiết, còn pdfplumber và poppler gần như đúng hoàn toàn.

| Thư viện | Số token trích được | Từ bị dính | Có font + cỡ chữ + bbox | Vai trò |
| --- | --- | --- | --- | --- |
| PyMuPDF `get_text()` | 24.310 | \~2.900 (`thểnhầm`, `chỉđo`, `ngữnghĩa`) | Có | Chỉ dùng để ghi highlight + render trang |
| poppler `pdftotext` | 27.252 | 1 | bbox có (`-bbox-layout`), font không | Dự phòng, so chéo; \~0,1 s cho 90 trang |
| pdfplumber `extract_words(x_tolerance=1.5)` | 27.214 | 1 | Có | **Extractor chính**; \~2 s cho 90 trang |

Nguyên nhân: PDF từ LaTeX không chứa ký tự dấu cách; thư viện phải tự đoán khoảng trắng từ khoảng cách giữa các glyph, và dấu thanh chồng của tiếng Việt làm PyMuPDF đoán sai. Nếu đã dùng PyMuPDF để lấy text, 11% ranh giới từ sai sẽ phá shingle và làm tụt recall mà không ai biết vì sao.

Bài học: **bộ test trích xuất phải có trong eval set** (PDF từ Word, LaTeX, Google Docs, bản in ra PDF, font cũ) và chạy lại mỗi khi đổi thư viện.

### 5.1 Đo lại ở M0 (2026-12-03)

Spike `eval/extract_spike.py` trên 33 mẫu, chi tiết ở `docs/findings/extraction.md`. 30 mẫu là bản Chrome in từ trình xem tài liệu trên web: chỉ dùng để kiểm độ bền, **không** dùng để chốt ngưỡng. 3 mẫu là PDF gốc (2 LaTeX, 1 Word đi qua công cụ chuyển đổi). Kho thật là PDF gốc (bài nộp qua app chính, file từ thư viện số của trường), nên các ngưỡng ghi `TẠM` dưới đây chờ đo lại trên PDF Word xuất thẳng (Save as PDF).

### 5.2 Cổng chất lượng

Chạy theo thứ tự, trước mọi bước so khớp. `CHỐT` = đã duyệt; `TẠM` = giá trị khởi đầu. Mọi số nằm trong `config.py` (nhóm `extraction`, `quality`, `limits`).

1. **Giới hạn:** ≤ 50 MB, ≤ 400 trang, không mật khẩu (cấu hình được) → `TOO_LARGE` / `ENCRYPTED_PDF`.
2. **Scan hoặc không có lớp text** → `SCANNED_PDF` (OCR để sau v1):
   - Trang gần trống: < 50 ký tự khác khoảng trắng (`TẠM`).
   - Trang giống scan: trang gần trống có ảnh phủ ≥ 80% diện tích trang (`CHỐT`).
   - `SCANNED_PDF` khi trang giống scan > 30% số trang (`CHỐT`) **hoặc** trang gần trống > 70% số trang (`TẠM`). Vế sau bắt PDF không có lớp text mà cũng không có ảnh lớn (ví dụ chữ vẽ thành đường vector). Không thêm mã lỗi riêng: `SCANNED_PDF` nghĩa là "không có lớp text, cần OCR".
   - Trang hình (ảnh phủ < 80% trang) và trang trắng không tính là scan: tài liệu nhiều trang hình hoặc khoảng 40% trang trắng vẫn được kiểm tra.
   - Tài liệu qua cổng vẫn ghi `pages_without_text` (số trang gần trống) vào kết quả và report, để trang scan lẻ không bị bỏ qua lặng lẽ.
3. **Trích xuất:** pdfplumber `extract_words(x_tolerance=1.5, use_text_flow=True)`. `use_text_flow` là `TẠM`: nó đọc theo thứ tự trong PDF, có thể đảo thứ tự ở trang có bảng, text box, 2 cột → đo lại trên PDF Word xuất thẳng.
4. **Chọn extractor** (cơ chế `CHỐT`, ngưỡng `TẠM`; luật chọn sửa theo Q6 ngày 2026-12-03):
   - Tỷ lệ hợp lệ thô < 80% hoặc tỷ lệ dính > 2% (xem bảng tỷ lệ bên dưới) → chạy lại bằng `pdftotext -bbox-layout` (giữ tọa độ từ cho highlight; timeout 120 s).
   - Xét bước 5 trên cả hai bản. Chỉ một bản qua → giữ bản đó.
   - Cả hai cùng qua hoặc cùng trượt → giữ `pdftotext` chỉ khi tỷ lệ hợp lệ **thô** của nó cao hơn ít nhất 2 điểm (`quality.extractor_switch_min_gain`, `TẠM`); không thì giữ pdfplumber (có tên font cho vùng `code`).
   - `pdftotext` lỗi hoặc quá giờ → giữ pdfplumber.
   - Ghi extractor đã dùng (`pdfplumber` / `pdftotext`) vào kết quả. Bản `pdftotext` không có tên font → luật vùng `code` tắt (mục 3.6), ghi vào stats.
5. **Text đọc được** (Q1, phương án P1, ngày 2026-12-03; cơ chế và ngưỡng đều `TẠM`), xét trên từng bản ở bước 4; bản được giữ không đạt → `UNREADABLE_TEXT`:
   - **Nhánh tiếng Việt (`vi`)** khi tỷ lệ âm tiết có dấu ≥ 10% **và** tỷ lệ mẫu số ≥ 30%. Đạt khi tỷ lệ hợp lệ ≥ 80% **và** tỷ lệ dính ≤ 2%. Trượt vì tỷ lệ hợp lệ (font mã cũ VNI/TCVN3, chữ vỡ): lý do `low_syllable_ratio`; vì tỷ lệ dính: `glued_tokens`.
   - **Nhánh khác (`other`)**: mọi tài liệu còn lại (chủ yếu tiếng Anh, hoặc rác ASCII do font hỏng). Đạt khi tỷ lệ hư từ tiếng Anh ≥ 10%; trượt: `not_vietnamese_or_english`.
   - Tỷ lệ hư từ tính trên **mọi** token chữ `L`, gồm cả rác, không tính trên tập đã lọc. Mục đích: thân bài là rác ASCII nhưng có abstract và tài liệu tham khảo tiếng Anh thật thì vẫn trượt.
   - Danh sách hư từ cố định trong code (50 từ: `the`, `of`, `and`, `to`, `a`, `in`, `is`…), có test, không dùng thư viện ngoài.
   - Ngưỡng 10% hư từ, 10% âm tiết có dấu và 30% mẫu số là `TẠM`: đo lại khi có PDF tiếng Anh thật (`docs/PLAN.md`, M1, Q4).
   - Luật (a) cũ ("token ASCII trông như chữ ≥ 80%") đã bỏ: loại oan 17 mẫu đọc được (`docs/DECISIONS.md`, `docs/findings/extraction.md` mục 9.3).
   - **Hạn chế đã biết:** ở nhánh `vi`, token ASCII khác âm tiết ra khỏi mẫu số `D`. Rác ASCII trộn với chữ tiếng Việt đọc được (ví dụ thân bài font hỏng, phần đầu font đúng) vì vậy không làm giảm tỷ lệ hợp lệ (số đo: findings mục 9.8).
   - **Stats** (ghi vào kết quả nội bộ và log, không chứa chữ): nhánh, mọi tỷ lệ ở bảng dưới (của cả hai bản nếu `pdftotext` đã chạy), extractor, lý do trượt, và số trang có tỷ lệ hợp lệ < 80%. Số trang này chỉ xét trang không gần trống và có `D` > 0, chỉ để thống kê, không đổi verdict; nó cũng không thấy trang rác ASCII, cùng lý do như trên.
   - Lý do của `SCANNED_PDF` và `UNREADABLE_TEXT` trả ra ngoài qua trường `error_detail` từ M4 (mục 8).

**Bảng tỷ lệ của bước 4–5.** Token được chuẩn hóa NFC và bỏ dấu câu hai đầu trước khi phân loại.

- `L` (token chữ) = token có ít nhất một chữ cái và không có chữ số. Token có chữ số (`IPv4`, `v1.2`) và token không có chữ cái không tính vào tỷ lệ nào.
- Mỗi token chữ thuộc đúng một loại:
  - **âm tiết hợp lệ** (định nghĩa cuối mục); token có `-` hoặc `/` hợp lệ khi từng phần hợp lệ (`và/hoặc`);
  - **ASCII khác âm tiết**: chỉ có ký tự ASCII, không phải âm tiết hợp lệ (tiếng Anh, code, viết tắt, rác ASCII);
  - **dính**: không phải âm tiết, có chữ tiếng Việt, tách được thành ≥ 2 âm tiết hợp lệ;
  - **không hợp lệ**: còn lại.
- `D` (mẫu số) = `L` − số token ASCII khác âm tiết.
- **Âm tiết có dấu** = âm tiết hợp lệ có ít nhất một chữ ngoài ASCII: dấu thanh, `â ă ê ô ơ ư`, `đ`.

| Tỷ lệ | Tử số | Mẫu số | Dùng ở |
| --- | --- | --- | --- |
| hợp lệ thô | âm tiết hợp lệ | `L` | bước 4: điều kiện chạy `pdftotext`, so 2 điểm |
| dính | token dính | `L` | bước 4: điều kiện chạy `pdftotext`; bước 5 nhánh `vi` |
| mẫu số | `D` | `L` | bước 5: chọn nhánh |
| âm tiết có dấu | âm tiết có dấu | `L` | bước 5: chọn nhánh |
| hợp lệ | âm tiết hợp lệ | `D` | bước 5 nhánh `vi`; số trang < 80% |
| hư từ | token thuộc danh sách hư từ tiếng Anh | `L`, gồm cả rác | bước 5 nhánh `other` |

**Âm tiết hợp lệ** (`CHỐT`): phụ âm đầu + vần đúng chính tả, tối đa 1 dấu thanh, không kiểm luật k/gh/ngh; so sau khi NFC và bỏ dấu câu hai đầu token. Từ tiếng Anh trùng dạng âm tiết ("do", "the") vẫn tính hợp lệ.

Bộ kiểm tra bắt buộc của cổng (fixture tổng hợp + mẫu thật): xem `docs/PLAN.md`, M1.

## 6. Report PDF và file highlight

Mỗi lần check sinh 2 file giống Coopy, nhưng nhóm theo đoạn, có điểm từng đoạn và màu theo nguồn. File highlight của Coopy là PDF gốc + 7 annotation highlight vàng, mỗi cái gắn số thứ tự khớp với cột "Chỉ số" trong report.

### 6.1 `report.pdf`

- **Công nghệ:** template HTML/CSS (Jinja2) → PDF bằng WeasyPrint; nhúng font tiếng Việt (ví dụ Noto Serif/Noto Sans). Một template, sửa bằng CSS, không cần vẽ PDF bằng tay như ReportLab.
- **Cấu trúc:**
  1. Thông tin tài liệu: tên file (decode đúng), tác giả, thời gian nộp/trả, số trang, **số trang không trích được chữ** (`pages_without_text`), extractor đã dùng, số câu, số từ hợp lệ, **số tài liệu đã đối chiếu**, phiên bản kho.
  2. Kết quả tổng: `word_coverage` (số lớn) + `sentence_ratio`; tách theo nhóm nguồn; mức cảnh báo; tách nguyên văn / gần nguyên văn.
  3. Phần bị loại trừ: số từ theo từng loại (bìa, mục lục, tham khảo, caption, câu ngắn, câu phổ biến).
  4. Bảng nguồn: màu, tên/metadata (ẩn danh nếu `private`), % đóng góp (cộng đúng bằng % tổng), số đoạn.
  5. Chi tiết đoạn trùng (sắp theo thứ tự trang): số thứ tự, trang ở bài check, trang ở nguồn, 2 cột cạnh nhau với **từ trùng được tô màu**, điểm, nhãn.
  6. Danh sách câu phổ biến đã bị bỏ qua (thu gọn).
  7. Chân trang: "Trùng lặp không đồng nghĩa với đạo văn; kết luận thuộc về người đánh giá."
- **Đánh số mục (TẠM, 2026-12-07):** bản demo (M5-lite) chỉ có phần 1, 2, 4, 5, 7 và đánh số lại trong report thành 1. Thông tin tài liệu, 2. Kết quả tổng, 3. Nguồn trùng, 4. Chi tiết đoạn trùng, cộng chân trang. Số mục cuối cùng chốt ở M5, khi đủ 7 phần.
- **Nguồn `private`:** chỉ in câu trùng + nhãn "Tài liệu nội bộ #12" (+ năm, khoa nếu cho phép); không in ngữ cảnh xung quanh.

### 6.2 `highlight.pdf`

- **Công nghệ:** PyMuPDF mở PDF gốc và thêm annotation (không sửa nội dung gốc).
- **Cách làm:** mỗi âm tiết được highlight đã có `(trang, bbox)` từ bước trích xuất → gộp các từ liền nhau trên cùng dòng thành hình chữ nhật → `add_highlight_annot` với màu của nguồn → popup ghi `[3] Nguồn: … · 0.91 · nguyên văn` → số thứ tự ở lề khớp với report → thêm bookmark "Đoạn trùng 1…N" để nhảy trang.
- **Khó:** ánh xạ ngược từ text đã chuẩn hóa về tọa độ PDF — phải giữ chỉ số từ gốc suốt pipeline (3.7); trang xoay hoặc có cropbox lệch cần test riêng.

Logo, tên trường và mẫu chính thức: tính sau, v1 dùng template test.

## 7. Mô hình dữ liệu (PostgreSQL)

Mười bảng; hai bảng lớn nhất là `fingerprints` (\~6.000 dòng/tài liệu) và `document_sentences` (\~900 dòng/tài liệu).

| Bảng | Cột chính | Ghi chú |
| --- | --- | --- |
| `api_clients` | id, name, key\_hash, webhook\_url, webhook\_secret | App .NET là client đầu tiên |
| `sources` | id, code, name, kind (`internal` / `external` / `internet`), default\_visibility | Dùng để tách % theo nhóm nguồn |
| `documents` | id, external\_id (unique), source\_id, collection, title, author, year, faculty, visibility, status, error\_code, file\_path, sha256, page\_count, pages\_without\_text, extractor, token\_count, **pipeline\_version** | Kho tài liệu; `pipeline_version` cho biết tài liệu nào cần index lại khi đổi thuật toán |
| `document_sentences` | doc\_id, sent\_no, page, zone, text, token\_count, sent\_hash | Hiển thị câu nguồn + trang nguồn trong report |
| `fingerprints` | hash (bigint), doc\_id, pos | Index trên `hash` (truy xuất) và `doc_id` (xóa) |
| `hash_df` | hash, df | Cập nhật khi ingest/xóa; lọc hash phổ biến |
| `sentence_df` | sent\_hash, df | Lọc câu phổ biến |
| `checks` | id, request\_id (unique theo client\_id, M4-Q1), client\_id, status, error\_code, sha256, page\_count, pages\_without\_text, extractor, params (jsonb), corpus\_size, timings (jsonb), expires\_at | Không có bảng fingerprint cho bài check |
| `check_results` | check\_id, word\_coverage, sentence\_ratio, level, matched\_sources, summary (jsonb), matches (jsonb), report\_path, highlight\_path | `matches` + 2 file bị xóa khi hết TTL; các cột số giữ lại |
| `outbox_events` | id, client\_id, type, payload, attempts, next\_attempt\_at, delivered\_at | Webhook tin cậy |

Trạng thái: `documents.status` = `queued → extracting → indexing → indexed` (hoặc `failed`, `deleted`); `checks.status` = `queued → extracting → matching → rendering → done` (hoặc `failed`).

Xóa tài liệu khỏi kho = xóa dòng `fingerprints` + `document_sentences` theo `doc_id`, giảm `hash_df` / `sentence_df`, đổi trạng thái `deleted`; file gốc xóa theo chính sách của trường.

## 8. API contract, webhook, retention

Giao tiếp bất đồng bộ: .NET gửi file → nhận `202` → nhận webhook khi xong → tải 2 file PDF về lưu. Polling `GET` là đường dự phòng.

```
# Kho tài liệu
POST   /v1/documents                    multipart: file + external_id, source_code, collection,
                                        visibility, title, author, year, faculty      -> 202 {document_id}
GET    /v1/documents/{external_id}      trạng thái index
PATCH  /v1/documents/{external_id}      đổi metadata / visibility
DELETE /v1/documents/{external_id}      xóa khỏi kho + index

# Kiểm tra
POST   /v1/checks                       multipart: file + request_id, title, author_name,
                                        sources[], exclude_external_ids[]             -> 202 {check_id}
GET    /v1/checks/{check_id}            trạng thái + summary
GET    /v1/checks/{check_id}/report.pdf
GET    /v1/checks/{check_id}/highlight.pdf

# Vận hành
GET    /v1/health
```

Webhook gửi tới URL đã đăng ký của client:

```json
{
  "event_id": "evt_01J…",
  "type": "check.completed",
  "check_id": "chk_01J…",
  "request_id": "dotnet-req-123",
  "summary": { "word_coverage": 0.124, "sentence_ratio": 0.081, "level": "medium",
               "matched_sources": 5, "documents_compared": 8421,
               "pages_without_text": 2, "extractor": "pdfplumber" },
  "files": { "report": "/v1/checks/chk_01J…/report.pdf",
             "highlight": "/v1/checks/chk_01J…/highlight.pdf" },
  "expires_at": "2026-12-05T10:00:00Z"
}
```

- **Contract chi tiết đã duyệt (2026-12-08): `docs/api/openapi-v0.json` (`0.1.0`, nay `0.2.2`) + `docs/api/API-v0.md` (D1–D13).** Phần bổ sung so với mục này: `GET /v1/checks/{check_id}/result` (D3, có `number` / `color`, không có văn bản câu); `415 NOT_PDF` trả ngay lúc nộp cùng `413 TOO_LARGE`, `422 ENCRYPTED_PDF` (D2); `request_id` unique theo client, gửi lại cùng file và cùng tham số → `200` check cũ, khác file hoặc khác tham số → `409` (D1, sửa ở `0.2.0`); `/v1/documents*` trả `501` tới M3; `summary` thêm `verbatim_coverage`, `near_verbatim_coverage`, `pipeline_version` (D11); `expires_at` + `410 EXPIRED` (D5); retry webhook timeout 10 s, 1m/5m/30m/2h/6h/24h rồi bỏ (D7, TẠM); `X-Timestamp` unix giây, lệch > 300 s thì từ chối (D8, TẠM). Mâu thuẫn giữa mục này và contract: theo contract.
- Event khác: `check.failed` (kèm `error_code`: `SCANNED_PDF`, `UNREADABLE_TEXT`, `ENCRYPTED_PDF`, `TOO_LARGE`, `INTERNAL`), `document.indexed`, `document.failed`. `SCANNED_PDF` dùng cho mọi PDF không có lớp text, kể cả không có ảnh (mục 5.2).
- Từ M4, event lỗi và `GET` có thêm trường tùy chọn `error_detail` (nullable; chỉ thêm, không đổi trường cũ): lý do của `SCANNED_PDF` (`image_pages` / `no_text_layer`) và của `UNREADABLE_TEXT` (nhánh, điều kiện trượt, các tỷ lệ của mục 5.2). Dạng cụ thể chốt ở kế hoạch M4.
- `pages_without_text`, `extractor` trong `summary` là trường thêm sau M0 (chỉ thêm, không đổi trường cũ).
- Header: `X-Signature: sha256=<HMAC(secret, timestamp + "." + body)>`, `X-Timestamp`. Phía .NET: kiểm chữ ký, từ chối nếu lệch giờ > 5 phút, xử lý idempotent theo `event_id`, trả 2xx thật nhanh rồi tải file sau.

**Retention** (trả lời câu hỏi của mày về lịch sử): đúng, % trùng phải giữ lâu dài, nhưng **nơi giữ chính là DB của .NET** — .NET lưu `summary` từ webhook cùng 2 file PDF, Angular đọc từ đó. Service:

| Dữ liệu | Thời gian giữ |
| --- | --- |
| File PDF bài check | Xóa ngay khi sinh xong 2 file kết quả |
| `report.pdf`, `highlight.pdf`, `matches` | `RESULT_TTL` (mặc định 7 ngày) |
| Dòng `checks` + các cột số của `check_results` | Lâu dài (vài trăm byte mỗi lần; dùng cho thống kê, audit, đối soát) |
| Tài liệu kho (gốc + index) | Vĩnh viễn, đến khi bị xóa qua API |

Lưu ý: `highlight.pdf` chứa toàn văn bài của người nộp — .NET cần phân quyền ai được tải nó.

## 9. Stack và thư viện

Python 3.12, chạy bằng Docker Compose với 6 container: `api`, `worker`, `worker-io`, `beat`, `postgres`, `redis`. Không có search engine, vector DB hay GPU ở v1.

| Lớp | Thư viện | Ghi chú |
| --- | --- | --- |
| API | FastAPI, Uvicorn, Pydantic v2 | OpenAPI tự sinh → .NET sinh client bằng NSwag/Kiota |
| ORM + migration | SQLAlchemy 2, Alembic, psycopg 3 |  |
| DB | PostgreSQL 16+ | Sau này thêm pgvector trên cùng DB |
| Queue | Celery + Redis (image `redis` chính thức), Flower |  |
| Trích xuất | pdfplumber (pdfminer.six) | Chính |
|  | poppler-utils (`pdftotext -bbox-layout`, gọi binary) | Dự phòng |
| Highlight + render | PyMuPDF | Chỉ ghi highlight + render trang; không dùng trích xuất text (mục 5) |
| Chuẩn hóa, cắt câu | tự viết + `unicodedata`, `regex` |  |
| Hash | xxhash | 64-bit, rất nhanh |
| So khớp | rapidfuzz | LCS/Indel + vị trí khớp, viết bằng C++ |
| Report | Jinja2 + WeasyPrint | Cần font tiếng Việt trong image |
| CLI | Typer | `import-folder`, `reindex`, `stats` |
| Log, test | structlog, pytest |  |
| Triển khai | Docker Compose trên server nội bộ | 4–8 vCPU, 16 GB RAM, SSD ≥ 200 GB |

Chưa dùng và lý do: OpenSearch/Elasticsearch (cần khi kho > \~100k tài liệu hoặc cần BM25), pgvector + embedding (phase semantic), underthesea/pyvi (chưa cần tách từ), MinIO (khi có nhiều node), Kubernetes (không cần ở quy mô này).

## 10. Khó khăn và cách xử lý

Ba rủi ro cao nhất đều nằm ở dữ liệu và PDF, không nằm ở thuật toán.

| Khó khăn | Mức | Vì sao | Cách xử lý |
| --- | --- | --- | --- |
| PDF đa dạng (Word, LaTeX, font cũ, 2 cột, bảng) | Cao | Sai từ đây là sai toàn bộ phía sau, và sai âm thầm | Bộ test trích xuất riêng; 2 extractor so chéo; chỉ số chất lượng text; từ chối rõ ràng thay vì cho ra kết quả sai |
| Nhận diện mục lục, tham khảo, header theo mẫu từng khoa | Cao | Coopy sai đúng chỗ này | Luật + DF; bổ sung luật khi gặp mẫu mới; report hiện số từ bị loại để kiểm chứng |
| Chưa có dữ liệu thật để chỉnh ngưỡng | Cao | Ngưỡng 0.70/0.90, k, w hiện là đoán có cơ sở | Eval set tự sinh; checkpoint hiệu chỉnh lại khi có PDF thật; mọi ngưỡng nằm trong cấu hình |
| Một người, 100 ngày | Cao | Scope dễ phình | Giữ đúng danh sách ngoài phạm vi (mục 1); ưu tiên engine + eval trước service |
| Ánh xạ text → tọa độ PDF cho highlight | Trung bình | Chuẩn hóa làm thay đổi chuỗi | Token giữ chỉ số từ gốc từ đầu đến cuối; test riêng cho trang xoay |
| Kiến thức phổ biến, trích dẫn hợp lệ | Trung bình | Trùng thật nhưng không phải đạo văn | Lọc DF; nhãn rõ ràng; report ghi "trùng lặp ≠ đạo văn". Nhận diện trích dẫn (ngoặc kép + `[n]`) để sau v1 |
| Đổi thuật toán phải index lại cả kho | Trung bình | Fingerprint cũ không tương thích | Giữ PDF gốc, `pipeline_version`, CLI `reindex` chạy nền trên queue `ingest` |
| Cao điểm mùa nộp | Trung bình | Không ước được lượt check | Queue + scale worker; benchmark ra số bài/giờ/worker để tính cấu hình |
| PDF độc hại hoặc làm treo parser | Trung bình | File do người dùng tải lên | Kiểm magic bytes, giới hạn dung lượng/trang, worker chạy non-root có timeout + giới hạn RAM, không render JavaScript/link trong PDF |
| Paraphrase mạnh, dịch từ tiếng Anh | Chấp nhận | v1 không bắt được | Phase semantic sau v1 (embedding local, GPU tuỳ benchmark) |
| Bảng fingerprint phình to | Thấp ở v1 | \~60 triệu dòng ở 10k tài liệu vẫn ổn với Postgres | Theo dõi; partition hoặc chuyển index khi vượt \~100k tài liệu |

## 11. Quyết định còn mở và bước tiếp theo

Cần chốt trước khi vào Phase 0:

- [ ] `RESULT_TTL` của service: 7 ngày có đủ cho .NET tải file không?
- [ ] Danh sách `source` ban đầu (đồ án, luận văn, bài báo, giáo trình…) và mặc định `visibility` của từng loại.
- [ ] Report có tính % riêng cho từng loại nguồn không, hay chỉ tách "nội bộ / nguồn khác"?
- [ ] Đồng ý chọn LCS làm điểm chính và ngưỡng khởi đầu 0.70 / 0.90.

Bước tiếp theo (Phase 0, chưa code service):

1. Gom 20–50 PDF bất kỳ có sẵn (Word, LaTeX, font cũ) → chạy thử 2 extractor, ghi lại lỗi gặp phải.
2. Thiết kế eval set: cách sinh cặp copy nguyên văn / sửa nhẹ / đảo câu / cùng chủ đề, định dạng nhãn, script đo precision/recall.
3. Viết luật nhận diện vùng (mục lục, tham khảo, caption, header/footer) và đo trên bộ PDF ở bước 1.
4. Chốt OpenAPI v0 với phía .NET.
