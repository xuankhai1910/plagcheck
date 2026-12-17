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

## M2 — So trùng end-to-end + eval (tuần 4–5)

**Trạng thái: kế hoạch đã duyệt 2026-12-04, đang làm.** Trả lời M2-Q1–Q5 ở DECISIONS 2026-12-04 và cuối mục này.

- Nguồn: ARCHITECTURE 3.8–3.10, 4.1–4.6, 5.2 (lỗ hổng P1); DECISIONS 2026-12-04; findings/zones.md, findings/extraction.md 9.8.
- Mục tiêu: chạy được so trùng trên tài liệu thật càng sớm càng tốt. Ưu tiên số 1 là lệnh `make check` (task 1–7).
  API, webhook, report PDF, Postgres để M3–M5.
- Mỗi task một commit. Trước commit: `make lint type test`; task cần poppler thì thêm `make test-docker`; task đụng cổng thì thêm `make gate-check`.

### Ràng buộc (giữ nguyên như M1)

1. **Tài liệu đem kiểm tra không bao giờ vào kho.**
   - `check_document()` chỉ đọc retriever, không ghi.
   - Test: trạng thái retriever (chỉ mục hash, `hash_df`, `sentence_df`) trước và sau khi check bằng nhau.
   - Tài liệu check không bao giờ vào cache chỉ mục của kho.
2. **Log không chứa chữ của tài liệu.**
   - `make check` in câu trùng *có chữ*, vì đó là đầu ra của lệnh. Chữ chỉ ra stdout hoặc file `--out` dưới `eval/out/` (git-ignored), không bao giờ qua structlog.
   - Test "log không có chữ" của M1 mở rộng sang đường check.
3. **Tên file mẫu thật không xuất hiện ở output.**
   - Tài liệu kho mang mã ẩn danh: `S..` lấy từ `eval/out/sample_ids.tsv` (chỉ đọc, như gate-check). Thư mục kho khác thì đánh mã `C01…`, bảng mã ↔ tên ghi vào `eval/out/` (git-ignored).
4. **Không gọi API/model ngoài, không mô hình ngữ nghĩa ở M2.** Semantic ngoài phạm vi v1 (AGENTS 2.3). Kiểu "viết lại ý" chỉ được đo, không được bắt.
5. **Dependency mới:** `xxhash`, `rapidfuzz`, `typer`. Cả ba có trong ARCHITECTURE mục 9.
6. **Mọi ngưỡng trong `config.py`.** Ngưỡng mới ghi TẠM kèm cách đo.

### Corpus thử và dữ liệu eval

- **Corpus thử** = 25 mẫu qua cổng (S01–S33 trừ 8 mẫu bị từ chối: S01, S04, S19, S22, S23, S26, S28, S29).
  Chỉ S30 đi đường pdftotext. Chưa có corpus thật.
- **So chéo:** mỗi mẫu check với 24 mẫu còn lại theo kiểu leave-one-out.
  - Retriever loại chính mẫu đó khỏi ứng viên.
  - Retriever trừ đóng góp của mẫu đó khỏi `hash_df` / `sentence_df`. Không trừ thì câu của chính bài làm tăng DF của nó.
  - Test: check mẫu X với kho 25 có loại X phải cho đúng kết quả của check X với kho 24 dựng không có X.
- **Bộ đạo văn tổng hợp:** 5–10 PDF trong `eval/datasets/plag/` (git-ignored, vì chứa chữ của mẫu thật).
  - Truth JSON chỉ ghi mã mẫu, trang, chỉ số câu, kiểu chép, tỷ lệ sửa. Không ghi chữ.
  - Sinh lại được từ seed cố định.

### Task

- [x] **1. Dependency + `fingerprint.py`.**
  - Thêm `xxhash`, `rapidfuzz`, `typer` (`uv add`).
  - `fingerprint.py`:
    - shingle k âm tiết trên chuỗi token của các câu được so (`body`; thêm `caption` nếu `include_captions`);
    - hash xxh64 của chuỗi token nối bằng dấu cách;
    - winnowing w, bản "robust" (chọn hash nhỏ nhất bên phải nhất, bỏ chọn lặp liên tiếp).
  - Mỗi fingerprint là `(hash, pos)`, với `pos` là chỉ số token đầu shingle trong tài liệu, nên tra ngược được về câu và `Word`.
  - Test:
    - tính chất "đoạn chung ≥ w + k − 1 = 12 token luôn có fingerprint chung": ngẫu nhiên có seed, 1.000 ca, cả đoạn chung đặt ở vị trí lệch nhau;
    - đoạn < k token không có shingle;
    - tất định qua các lần chạy;
    - mật độ ≈ 2/(w+1) trên fixture (in số đo).
- [x] **2. `pipeline.index_document()`.** `ExtractionResult` → `IndexedDocument`.
  - Câu kèm trang (trang của token đầu), vùng, số token, `sent_hash` (xxh64 của câu đã chuẩn hóa).
  - Fingerprint; thống kê vùng và cổng. Thuần, không I/O.
  - Câu < `min_sentence_tokens` vẫn được fingerprint (đoạn chép có thể chạy qua câu ngắn) nhưng không được chấm điểm.
  - Test: mọi `pos` rơi vào token của một câu được so; trang của câu khớp `Word`; không câu nào ngoài `body` (và `caption` khi bật).
- [x] **3. `retrieval.py`.**
  - Protocol `CandidateRetriever`:
    - `candidates(fingerprints, exclude) -> list[Candidate]`, mỗi `Candidate` gồm mã tài liệu, số hash chung phân biệt, các cặp `(pos check, pos nguồn)`;
    - `sentence_df(sent_hash, exclude)`;
    - `corpus_size(exclude)`.
  - `InMemoryRetriever.build(indexed_docs)`.
  - Lọc hash có `df > max(5, 1%·N)`, giữ ứng viên ≥ 3 hash chung, lấy top-K. Đã có trong `config.py`.
  - `exclude` vừa bỏ ứng viên vừa trừ DF (leave-one-out).
  - Test: lọc DF ở biên; top-K ổn định khi bằng điểm (xếp theo mã); tương đương leave-one-out; retriever bất biến.
- [x] **4. `align.py`.**
  - Cặp neo `(câu check, câu nguồn)` từ cặp `pos`, thêm câu lân cận ±2.
  - Sim = `rapidfuzz.distance.Indel.normalized_similarity` trên dãy token.
  - Token khớp lấy từ `Indel.opcodes` (để highlight).
  - Nhãn: ≥ 0,90 nguyên văn; ≥ 0,70 gần nguyên văn; bỏ câu check < 8 token.
  - Mỗi câu check giữ câu nguồn tốt nhất trong mỗi tài liệu.
  - Gộp đoạn: câu check liền nhau ↔ câu nguồn cách ≤ 1 câu.
  - Test:
    - 4 ví dụ ở bảng ARCHITECTURE 4.3 ra đúng sim (0,65 / 0,59 / 0,91 / 0,75, sai số 0,01) và đúng nhãn;
    - câu ngắn bị bỏ;
    - lân cận ±2 bắt được câu sửa nhiều nằm cạnh câu chép;
    - gộp đoạn.
- [x] **5. `scoring.py`.**
  - `eligible_words`, `word_coverage` (hợp các token khớp, mỗi token tính 1 lần), `sentence_ratio`.
  - Theo nguồn: mỗi token gán cho nguồn có sim cao nhất, bằng nhau thì lấy mã nhỏ hơn.
  - Tách nguyên văn / gần nguyên văn; mức cảnh báo.
  - Câu có `sentence_df ≥ 5` (đã trừ chính bài) gắn nhãn `common`: không tính %, vẫn liệt kê.
  - Thống kê từ bị loại theo vùng.
  - Test: tổng % theo nguồn = % tổng (ngẫu nhiên có seed); câu common không vào %; biên mức cảnh báo.
- [x] **6. `pipeline.check_document()` + cache chỉ mục kho.**
  - Thứ tự: `extract_checked` → zones → normalize → segment → fingerprint → retriever → align → scoring → `CheckResult`.
  - `CheckResult` gồm số %, các cặp câu (chỉ số token, trang, bbox), `pages_without_text`, `extractor`, `code_detection`.
  - Cache `IndexedDocument` của kho trong `storage/cache/` (git-ignored), khóa = sha256 file + `pipeline_version` + hash của các tham số ảnh hưởng chỉ mục.
  - Test:
    - fixture A chép một đoạn của fixture B thì được bắt, đúng trang ở cả hai bên;
    - retriever không đổi sau check;
    - log không có chữ;
    - cache tự làm mới khi đổi k/w.
- [x] **7. CLI `check-local` + `make check FILE=… CORPUS=…`** (Typer, chạy trong Docker vì cần poppler).
  - In ra:
    - mã tài liệu check;
    - `word_coverage`, `sentence_ratio`, mức cảnh báo, % theo nguồn;
    - từng cặp câu trùng: trang bài check, mã nguồn, trang nguồn, sim, nhãn, hai câu (chữ gốc từ `Word`);
    - câu common;
    - từ bị loại theo vùng; `code_detection`;
    - thời gian từng bước.
  - `--json PATH` ghi cùng nội dung dạng JSON.
  - FILE nằm trong CORPUS thì tự loại khỏi kho (theo sha256), có in ghi chú.
  - Lệnh chạy trong container, nên FILE và CORPUS phải nằm dưới thư mục repo (ví dụ `data/samples/`, `data/check/`).
    Đường dẫn ngoài repo thì `make check` dừng và in hướng dẫn, không tự mount thêm.
  - Test: CliRunner trên fixture; mã ẩn danh; không in tên file mẫu; file check không vào cache.
  - **Mốc 1: chạy `make check` trên mẫu thật, gửi chủ dự án kết quả đầu tiên trước khi làm tiếp.**
    Đã chạy 2026-12-04 trên S07, S12, S20, S30, S31, S33: `docs/findings/check-local.md`. **Chủ dự án duyệt mốc 1 (2026-12-04).**
  - Sau mốc 1: `ƣ`/`Ƣ` → `ư`/`Ư` ở chuẩn hóa và cổng (bảng chung), `make char-scan` (findings/extraction.md mục 11).
- [x] **8. So chéo 25 mẫu: `make cross-check`** (`eval/cross_check.py`).
  - Leave-one-out cho từng mẫu. Ghi `eval/out/cross_check.md`, chỉ số, được dán vào findings:
    - ma trận `word_coverage` theo cặp mẫu;
    - phân bố coverage của từng mẫu;
    - số câu khớp theo vùng, theo nhãn (nguyên văn / gần nguyên văn / common);
    - số câu bị bộ lọc `sentence_df` gỡ.
  - Ghi riêng `eval/out/cross_check_pairs.md` có chữ (git-ignored), để chủ dự án gắn nhãn từng cặp: cam đoan, cảm ơn, danh mục viết tắt, code boilerplate, kiến thức phổ biến, trùng thật.
  - Kết quả: `docs/findings/cross-check.md`.
  - Đã chạy 2026-12-04: 501 cặp câu, bộ lọc hiện tại (`sentence_df` ≥ 5) không gỡ câu nào; số cho ngưỡng 2/3/5 (`df câu`, `df khớp`) và lọc tiêu đề / use-case / cảm ơn ở findings mục 3.
  - Mục lục của S11: sửa `zones.py` (số trang dính dấu chấm dẫn), `PIPELINE_VERSION` m2.3; diff vùng ở findings mục 4.
- [x] **9. Bộ đạo văn tổng hợp: `make plag-set`** (`eval/make_plagiarism.py`).
  - Lấy câu `body` ≥ 8 token từ chỉ mục của các mẫu, dựng 8 tài liệu (2 tài liệu mỗi kiểu):
    1. **Chép nguyên đoạn**: 3–8 câu liên tiếp của 1 mẫu.
    2. **Chép rồi sửa vài từ**: như (1), mỗi câu sửa 10–25% âm tiết bằng danh sách thay từ viết tay (`sử dụng`→`dùng`, `nhằm`→`để`, `các`→`những`…), xóa hoặc chèn hư từ. Truth ghi tỷ lệ sửa thật.
    3. **Viết lại ý (luật, không LLM)**: đảo vế quanh dấu phẩy, thay 30–50% âm tiết, tách hoặc gộp câu. Kiểu này v1 dự kiến bỏ sót (ARCHITECTURE mục 10), chỉ đo.
    4. **Trộn 2–3 nguồn**: đoạn của 2–3 mẫu xen nhau, kiểu (1) và (2), có đảo thứ tự câu trong đoạn. Kiểu "đảo câu" của kế hoạch cũ nằm ở đây.
  - Phần còn lại của mỗi tài liệu (≥ 60% số câu) là **chữ gốc không có trong kho**: lấy từ mẫu giữ ngoài (câu hỏi M2-Q1).
  - PDF sinh bằng ReportLab qua helper của `tests/fixtures/make_pdfs.py`. Font Noto trong Docker, không có ký tự dấu cách ở 1 tài liệu (kiểu LaTeX).
  - Truth JSON theo câu: kiểu, mã mẫu nguồn, trang nguồn, chỉ số câu nguồn, tỷ lệ sửa.
  - Kiểu "cùng chủ đề" của kế hoạch cũ do so chéo (task 8) đo.
  - Test: tất định theo seed; truth khớp PDF (trích xuất lại, câu nằm đúng trang); truth không chứa chữ.
  - Đã chạy 2026-12-04: 8 tài liệu, 99–108 câu, 6 trang mỗi tài liệu; 19–28 câu chép mỗi tài liệu, 4 đoạn chép đặt giữa tài liệu; 6 đoạn chép chạy qua ngắt trang (5/8 tài liệu, có tài liệu LaTeX); round-trip (trích xuất lại, câu đúng trang) đạt 8/8.
- [x] **10. Đo precision/recall: `make eval-plag`** (`eval/eval_plagiarism.py`).
  - Check từng tài liệu tổng hợp với kho; so với truth theo câu ≥ 8 token.
  - Ghi `docs/findings/eval-v0.md`:
    - recall theo từng kiểu;
    - precision theo từng kiểu: trong các tài liệu của kiểu X, tỷ lệ câu bị báo trùng đúng là câu chép, đúng nguồn.
      Mỗi tài liệu tổng hợp chỉ có một kiểu chép, nên số này xác định rõ;
    - precision chung;
    - tỷ lệ báo oan trên câu gốc;
    - tỷ lệ đúng nguồn, đúng trang nguồn;
    - sai số `word_coverage` so với truth.
  - Mốc 2: báo số đo đầu tiên (task 8 + 10) cho chủ dự án.
    Đã chạy 2026-12-04: `docs/findings/eval-v0.md`. Recall nguyên đoạn 100%, sửa vài từ 98,0%, trộn nguồn 91,3% (đúng nguồn 100%), viết lại ý 54,5%; báo oan 38/489 câu gốc. **Mốc 2 đã duyệt (2026-12-04).**
- [x] **10a. Việc sau mốc 2** (chủ dự án yêu cầu khi duyệt mốc 2).
  - [x] Nhãn so chéo chuyển sang cặp câu: `eval/labels/cross_check_labels.tsv` (353 cặp).
  - [x] Nối đoạn chỉ xét phía bài kiểm tra.
  - [x] Tiêu chí 8, 9 tính theo nhãn: câu gốc bị báo có cặp `chep` là bắt đúng; mẫu số là mọi câu gốc.
  - [x] Câu bị gộp: so cửa sổ con của câu dài (`docs/findings/windows.md`).
  - [x] Tách tiêu đề có số mục dính chữ (`1.1.2.Tại …`) ở bước cắt câu (m2.5).
  - Số đo: `docs/findings/windows.md` (bộ tổng hợp m2.5: recall trộn nguồn 90,0% → 92,0% nhờ cửa sổ; báo oan câu gốc 27/494).
- [x] **10b. Đo nhiều seed (chủ dự án, câu 3, 2026-12-07).** 5 bộ, 5 seed cố định trong config; tiêu chí 6 = trung bình ≥ 90% và thấp nhất ≥ 85%.
  - Đã chạy (m2.7): trộn nguồn trung bình 92,9%, thấp nhất 89,5%: **đạt**. Báo oan câu gốc theo seed 2,9–5,2%. `docs/findings/eval-seeds.md`.
  - Sửa lỗi phân vùng tìm ra khi sinh bộ: tiêu đề phần đầu phải bắt đầu bằng chữ hoa (m2.7; 25 mẫu không đổi).
- [x] **10c. Nhãn nháp cho 88 ô trống của so chéo (chủ dự án, câu 4, 2026-12-07).** `de_xuat` / `do_chac` / `ly_do` dưới ô trống của `eval/out/cross_check_passages.md`, ô ít chắc lên đầu; nháp lưu ở `eval/labels/cross_check_drafts.tsv`.
  - Chủ dự án (2026-12-07): 50 ô `cao` (4 `chep` + 46 `khuon`) đã chép sang cột nhãn; 38 ô `vua` / `thap` chủ dự án đã điền; nhập bằng `make cross-check-labels`, 15 cặp mâu thuẫn / đổi nhãn duyệt lại (DECISIONS 2026-12-07). Xong.
- [x] **11. Nhận diện code theo nội dung** (backlog điểm 3 của M1, DECISIONS 2026-12-04).
  - Đã chạy 2026-12-04 (m2.6): `docs/findings/code-content.md`. `code_heavy` pdftotext 46,7% → 100% so với nguyên truth; 9 fixture 100% cả hai đường. **Điều kiện dừng kích hoạt** (body → code > 5%: S02, S20, S30, S32; không dòng nào sang `code` từ vùng khác).
  - **Chủ dự án duyệt có điều kiện (2026-12-07, DECISIONS):** S20, S32 là code thật; bảng mô tả CSDL (S02, S30, S09, S10, S16) là `code`.
    - [x] Văn xuôi tiếng Việt (≥ 8 token chữ, cổng nhánh `vi` cho qua) không bao giờ là `code`, kể cả theo font; test bảng chứa văn xuôi.
    - [x] `make code-diff`: vi phạm = văn xuôi → `code`, vùng khác → `code`, > 5% ở mẫu ngoài danh sách duyệt (S02, S20, S30, S32). Chạy 2026-12-07: exit 0.
    - [x] `excluded_ratio` theo vùng trên tổng token, cờ `high_exclusion` khi > 40% (TẠM): S30, S32 bị cờ.
  - Luật `zones._code_by_content` chạy khi không có tên font (`code_detection: content`).
  - Đặc trưng mỗi dòng:
    - mật độ ký tự `{}();=<>[]`;
    - dòng kết thúc bằng `;` `{` `}`;
    - từ khóa (`def class return import public void int function const #include SELECT FROM`…);
    - token camelCase / snake_case;
    - thụt lề so với lề trái của thân bài;
    - tỷ lệ âm tiết tiếng Việt thấp.
  - Làm mượt theo khối: dòng kẹp giữa hai dòng code là code.
  - Ngưỡng trong `Settings.zones` (TẠM). Chạy trên cả hai đường (M2-Q5): pdfplumber lấy hợp luật font và luật nội dung.
  - Sau task: chạy lại `make zone-ranges`, `make gate-check`; báo diff dòng/từ theo vùng trên S20, S31, S32, S33 so với bản đã duyệt
    và dòng nào chuyển từ vùng nào sang `code`. Có dòng chuyển sang `code` không phải từ `body`, hoặc `body` → `code`
    > 5% số dòng body của một mẫu → **dừng, báo chủ dự án trước task 12**.
  - Test và tiêu chí:
    - `code_heavy` ở đường pdftotext ≥ 95% dòng đúng nhãn so với **nguyên truth** (hiện 46,7%);
    - 8 fixture có chữ còn lại vẫn ≥ 95% so với nguyên truth ở cả hai đường;
    - 100% dòng mục lục không thành `body` hay `code`.
  - S30: in số dòng đổi nhãn và khoảng trang, chủ dự án xem bằng mắt.
  - Cột so với nguyên truth chuyển từ số theo dõi thành tiêu chí đạt/trượt cho `code_heavy`.
- [x] **12. Cổng theo trang** (backlog điểm 4, findings/extraction.md 9.8). Kết quả: findings/page-gate.md.
  - **Đổi so với kế hoạch (chủ dự án duyệt 2026-12-07):** P1 theo trang loại oan 99 trang đọc được; engine dùng luật trang riêng (CHỐT luật, TẠM ngưỡng; không siết tín hiệu hư từ). Vùng mới `unreadable` (CHỐT, ARCHITECTURE 3.6 đã sửa). Hai đường loại rác của `mixed_garbage` (`unreadable` / `code`) không tách.
  - Sau cổng toàn tài liệu và sau phân vùng, xét từng trang không gần trống trên token của dòng **không phải `code`** (dòng code giống rác ASCII; vì vậy task 11 phải xong trước).
  - Mỗi trang đi luật P1 như cổng toàn tài liệu: chọn nhánh `vi` / `other` theo tỷ lệ của trang.
  - Trang trượt bị loại khỏi so trùng (không fingerprint, không tính `eligible_words`). Số trang này ghi vào `pages_unreadable` của kết quả, log và output của `make check`.
  - Áp cho cả tài liệu kho (trang rác không vào chỉ mục).
  - Fixture mới `mixed_garbage`: trang tốt xen trang rác. Rác là "mỗi glyph → một chữ ASCII ngẫu nhiên" và "ký tự in được ngẫu nhiên", đúng hai ca lọt cổng ở 9.8. Truth ghi trang rác.
  - Test và tiêu chí:
    - `mixed_garbage`: 100% trang rác bị loại, 0 trang tốt bị loại;
    - 25 mẫu OK: 0 trang bị loại oan. In số trang bị loại theo mẫu; chủ dự án xem bằng mắt mọi trang bị loại. S20 (12 trang hợp lệ < 80%) và S32 (code) là ca khó;
    - `make gate-check` vẫn xanh.
  - Trường mới `pages_unreadable`: chỉ thêm, đưa vào contract ở M4 (câu hỏi M2-Q3).
- [x] **13. Chỉnh bộ lọc câu phổ biến** theo số của task 8.
  - Số đo theo nhãn chủ dự án (2026-12-07): `docs/findings/common-filter.md`. Chủ dự án duyệt: tiêu chí 10 theo báo oan (ĐẠT 0,75%), bộ lọc khuôn mẫu vào engine kèm lấp lỗ.
  - Đã cài (m2.9, `engine/boilerplate.py`); số đo 4 cấu hình: findings mục 4. **Điều kiện dừng kích hoạt:** lấp lỗ cứu 3/14, còn 11 cặp `chep` bị bỏ (> 5). Chờ chủ dự án.
  - Đã đo lấp lỗ "kề đoạn" (`gap_fill` = `adjacent`, có / không điều kiện khối ≥ 2): cả hai trượt báo oan câu gốc (2,0% / 1,6% > 1,4%) (findings mục 7).
  - **Chủ dự án duyệt (2026-12-07):** mặc định `adjacent`, khối ≥ 2, nới ngưỡng tiêu chí 9 cho task này. `PIPELINE_VERSION` m2.10 (findings mục 8, DECISIONS 2026-12-07). Xong.
  - Xem câu nào gây khớp giả: cam đoan, cảm ơn, danh mục viết tắt, code boilerplate.
  - Đề xuất cách xử lý **kèm số đo**, chờ chủ dự án chọn, vì đây là thuật toán lõi (câu hỏi M2-Q4).
  - Làm theo phương án được chọn, chạy lại task 8 và 10 để chắc bộ lọc không làm tụt recall.
  - Cập nhật dòng DECISIONS 2026-12-03 "Danh mục chữ viết tắt, lời cảm ơn, lời cam đoan vẫn là `body`".
- [ ] **14. Đo tốc độ và báo cáo M2.**
  - Đo:
    - dựng chỉ mục 25 mẫu (cache lạnh và cache nóng);
    - check 1 tài liệu với kho 25, tách theo bước;
    - so chéo cả bộ.
  - Ghi `docs/findings/eval-v0.md`. Báo cáo theo AGENTS mục 7.

### Tiêu chí hoàn thành M2

Ngưỡng ghi TẠM là đoán, chưa có dữ liệu. Ngưỡng nào sai hướng sau mốc 2 sẽ được đề xuất sửa kèm số đo, không tự hạ.

| # | Tiêu chí | Ngưỡng | Đo bằng |
|---|---|---|---|
| 1 | `make lint type test`, `make test-docker`, `make gate-check` xanh; mypy strict cho `engine/`; `engine/` không import service/DB | bắt buộc | Makefile |
| 2 | `make check FILE=… CORPUS=…` (từ 2026-12-07: `make check-local FILE=… CORPUS=…`) chạy trên mẫu thật, in % và các cặp câu (trang check, mã nguồn, trang nguồn, sim, nhãn) | bắt buộc | task 7, mốc 1 |
| 3 | Tài liệu check không làm đổi retriever / cache; log không có chữ; output không có tên file mẫu | bắt buộc (test) | task 3, 6, 7 |
| 4 | Recall **chép nguyên đoạn** (theo câu, đúng tài liệu nguồn) | ≥ 98% (TẠM) | task 10 |
| 5 | Recall **chép rồi sửa vài từ** (sửa ≤ 25% âm tiết) | ≥ 85% (TẠM) | task 10 |
| 6 | Recall **trộn 2–3 nguồn** trên 5 bộ tổng hợp (5 seed cố định, `evaluation.plag_seeds`): trung bình các seed và seed thấp nhất; tỷ lệ gán đúng nguồn | trung bình ≥ 90% **và** thấp nhất ≥ 85%; ≥ 95% (TẠM; định nghĩa CHỐT 2026-12-07) | task 10, `make eval-plag` (findings/eval-seeds.md) |
| 7 | Recall **viết lại ý** | chỉ báo số, không chặn (v1 không bắt paraphrase) | task 10 |
| 8 | Precision theo kiểu: chép nguyên đoạn / sửa vài từ / trộn nguồn (viết lại ý: chỉ báo số); và precision chung | ≥ 98% / ≥ 95% / ≥ 95%; chung ≥ 95% (TẠM) | task 10 |
| 9 | Báo oan trên câu gốc của bộ tổng hợp (câu không chép mà bị báo) | ≤ 1% (TẠM) | task 10 |
| 10 | Báo oan khi so chéo 25 mẫu, sau bộ lọc: trung vị theo mẫu của tỷ lệ trùng **chỉ tính cặp câu không có nhãn `chep`** (trùng `chep` là bắt đúng, không tính; DECISIONS 2026-12-07); số cặp mẫu > 5% mà phần `chep` < một nửa | < 1%; 0 (TẠM) | task 8, 13: `make cross-check`, mục "Bộ lọc theo nhãn chủ dự án" |
| 11 | Trang đúng: câu báo trùng có trang nguồn khớp truth | ≥ 98% (TẠM) | task 10 |
| 12 | Tổng % theo nguồn = % tổng | bằng nhau tuyệt đối (test) | task 5 |
| 13 | Nhận diện code theo nội dung: `code_heavy` đường pdftotext so với nguyên truth | ≥ 95% (chủ dự án đặt) | task 11 |
| 14 | Cổng theo trang: `mixed_garbage` loại 100% trang rác, 0 trang tốt; 25 mẫu OK có 0 trang bị loại oan (chủ dự án xem) | bắt buộc | task 12: **ĐẠT** (chủ dự án, 2026-12-07). `mixed_garbage` đạt ở cả hai đường (đo trên từ); 26 trang bị loại của S20 là code HTML/PHP, không phải loại oan (findings/page-gate.md mục 4) |
| 15 | Tốc độ: các bước sau trích xuất (fingerprint → scoring) của 1 lần check với kho 25 | ≤ 2 s / tài liệu (TẠM); trích xuất chỉ đo (M1: ~25 trang/s) | task 14 |
| 16 | Tốc độ: dựng chỉ mục từ cache nóng cho 25 mẫu | ≤ 5 s (TẠM) | task 14 |

Giới hạn của số đo: kho 25 mẫu là mẫu viewer, không phải PDF gốc. Với N = 25, `max(5, 1%·N)` = 5, nên ngưỡng DF chưa được thử ở quy mô thật.
Mọi ngưỡng của M2 giữ TẠM. Đo lại ở M3 (benchmark kho giả 1k/10k) và M7 (PDF thật).

### Câu hỏi cho chủ dự án (đã trả lời 2026-12-04, chi tiết ở DECISIONS)

- M2-Q1: đồng ý giữ S15, S17, S25 ngoài kho. Câu "không chép" khớp với kho gắn nhãn `common`, báo số riêng; báo cả hai số (có / không có câu `common`).
- M2-Q2: đồng ý; findings ghi PDF tổng hợp sạch hơn PDF thật, chỉ đo khâu so trùng.
- M2-Q3: đồng ý; chỉ đếm và loại trang, chưa từ chối cả tài liệu.
- M2-Q4: hỏi lại kèm số đo so chéo.
- M2-Q5: luật code theo nội dung chạy cả hai đường; pdfplumber lấy hợp với luật font.

Câu hỏi gốc:

- **M2-Q1: chữ gốc cho bộ đạo văn tổng hợp.** Phần "không chép" phải là chữ không có trong kho, nếu không thì không đo được báo oan.
  - Đề xuất (TẠM): giữ ngoài 3 mẫu viewer nhiều chữ (S15, S17, S25), chỉ dùng làm chữ gốc; 3 PDF gốc S31–S33 vẫn ở trong kho.
    Kho cho task 10 là 22 mẫu; so chéo (task 8) vẫn dùng đủ 25.
  - Phương án khác: chủ dự án gửi 2–3 đồ án không đưa vào kho.
- **M2-Q2: ReportLab trong `eval/`.** DECISIONS 2026-12-03 cho ReportLab chỉ trong `tests/fixtures/`.
  - `eval/gate_check.py` đã import `tests.fixtures.make_pdfs`.
  - Đề xuất (TẠM): `eval/make_plagiarism.py` dựng PDF qua helper của `tests/fixtures/make_pdfs.py`, không import ReportLab trực tiếp.
- **M2-Q3: cổng theo trang có từ chối cả tài liệu không?**
  - Đề xuất (TẠM): M2 chỉ đếm `pages_unreadable`, không thêm điều kiện từ chối.
  - Nếu muốn từ chối (ví dụ > 50% trang có chữ bị loại → `UNREADABLE_TEXT`), cần chốt ngưỡng.
  - `pages_unreadable` (và `code_detection`) là trường mới của `summary` / report: chỉ thêm, chốt ở M4 như `pages_without_text`.
- **M2-Q5: luật code theo nội dung có chạy trên đường pdfplumber không?**
  - Vấn đề: S20 (pdfplumber, đồ án web có code HTML) không có dòng nào được luật font gán `code` (findings/zones.md mục 2).
    S20 có 12 trang hợp lệ < 80% và 5,6% hư từ.
  - Theo kế hoạch hiện tại, task 11 chỉ chạy khi không có tên font, nên code của S20 vẫn là `body`.
    Task 12 xét trang trên dòng không phải `code`, nên các trang HTML của S20 nhiều khả năng bị đếm "không đọc được".
    Như vậy tiêu chí 14 (0 trang bị loại oan) sẽ trượt.
  - Hướng xử lý: chạy luật nội dung cả trên pdfplumber, hoặc chỉ khi luật font không tìm được dòng nào,
    hoặc lấy hợp của hai luật. Điều kiện hồi quy: khoảng trang đã xác nhận của S31–S33 không đổi, kể cả vùng `code` theo font của S32.
  - Chưa tự quyết, vì việc này đổi vùng của đường pdfplumber mà chủ dự án vừa duyệt.
- **M2-Q4: xử lý câu khuôn mẫu** (chờ số của task 8, hỏi lại kèm số). Các hướng:
  - (a) giữ `sentence_df` khớp chính xác, hạ ngưỡng cho kho nhỏ (ví dụ `max(3, 10%·N)`);
  - (b) thêm vùng cho phần `LỜI CAM ĐOAN` / `LỜI CẢM ƠN` / `DANH MỤC CHỮ VIẾT TẮT` (chỉ thống kê, không so);
  - (c) danh sách câu mẫu do admin cấu hình (ARCHITECTURE 4.4.4);
  - (d) kết hợp.
- **Quyết định TẠM sẽ ghi khi làm** (rẻ để đổi):
  - shingle chạy trên toàn chuỗi token `body`, kể cả qua ranh giới câu và qua vùng bị bỏ (đúng chữ ARCHITECTURE 4.1);
  - trang của câu là trang của token đầu;
  - bằng điểm thì xếp theo mã tài liệu;
  - cache ở `storage/cache/`;
  - đặt tên `pages_unreadable` và giá trị `code_detection: content`.

## Demo 2026-12-09 — M5-lite (chủ dự án, 2026-12-07)

**Trạng thái: xong, đóng băng 2026-12-08.** Tag `demo-2026-12-09` (`c5c7fe7`), image `plagcheck:demo-2026-12-09`, kết quả nén ngoài repo; cách khôi phục: `docs/DEMO.md` mục "Khôi phục bản demo". Không sửa `main` trước khi xong buổi demo.

Chủ dự án demo thứ 4 ngày 2026-12-09: thuật toán chạy được và trả về `report.pdf` + `highlight.pdf`. **Hoãn** M2 task 14, M3, M4, M6, M7 cho tới sau demo. Chỉ CLI, kho trong RAM, chạy trong Docker; không Postgres, API, worker, webhook, không chỉnh ngưỡng, không tối ưu tốc độ.

- [x] Thêm `pymupdf` (< 2), `weasyprint`, `jinja2` vào `pyproject.toml` / `uv.lock`.
- [x] `report/highlight_pdf.py`: annotation highlight trên PDF gốc (không sửa nội dung), từ trong LCS được tính (như scoring), gộp từ liền nhau trên một dòng, màu theo nguồn, popup `[n] Nguồn <mã> · trang nguồn · sim · nhãn`, bookmark "Đoạn trùng n". Match trên câu `common` / khuôn mẫu không tô.
- [x] `report/report_pdf.py` + `report/templates/report.html` (Jinja2 + WeasyPrint, Noto): phần 1, 2, 4, 5, 7 của ARCHITECTURE 6.1 (trong report đánh số lại 1–4 + chân trang).
- [x] `check-local --out <dir>`: `result.json`, `report.pdf`, `highlight.pdf`; `--exclude` bỏ mã khỏi kho; `--quiet`.
- [x] `make demo`: 3 ca (trộn nguồn và chép nguyên đoạn của bộ tổng hợp seed 20261204, mẫu ngoài kho S25) với kho 22 mẫu, ra `storage/demo/<ca>/`.
- [x] Chỉnh demo (chủ dự án, 2026-12-07): bảng màu 16 màu + nhóm "Nguồn khác" xám; tên file nguồn cạnh mã trong report / popup; phân tích ca (c) theo nguồn và nhãn (`eval/demo_breakdown.py`, findings/demo.md); nguyên nhân "c ần" (findings/demo.md mục 2); ghi chú TẠM đánh số mục ở ARCHITECTURE 6.1; số `[n]` ở lề highlight; `docs/DEMO.md`.
- [x] Chuẩn bị UI demo (repo riêng bên ngoài; repo này chỉ có CLI và tài liệu, chủ dự án 2026-12-07): `make check FILE=<pdf>` so một file với kho 22 tài liệu của `make demo`, ra `storage/demo/live/<tên>/` (`eval/check_live.py`; lệnh cũ thành `make check-local`); định dạng `result.json`, thư mục output, mã thoát, bảng màu ở `docs/result-schema.md`.
- Test: tổng % theo nguồn = % tổng; số thứ tự annotation / bookmark khớp report; bbox nằm trong trang; nội dung PDF gốc không đổi; report có đủ chữ tiếng Việt (`docker`).

## Sau demo (nhánh `post-demo`; thứ tự 1 → 8 chủ dự án duyệt 2026-12-08)

Mọi việc sau demo làm trên nhánh `post-demo` (tạo từ tag `demo-2026-12-09`); không merge vào `main` trước khi xong buổi demo 2026-12-09. Mục tiêu: đưa service tới API mà app .NET gọi được (ARCHITECTURE mục 8), không làm lệch số của engine mà không ai biết.

- [x] **0. Đóng băng + test hồi quy.** Tag, image, zip (DEMO.md). `tests/regression/test_demo_snapshot.py` so 3 ca demo (% thô, mức, số đoạn, số tài liệu so) với `tests/regression/demo_snapshot.json`; snapshot có `PIPELINE_VERSION` và sha256 đầu vào. Số đổi có chủ đích: tăng `PIPELINE_VERSION`, chạy lại với `UPDATE_DEMO_SNAPSHOT=1`, ghi lý do vào DECISIONS.
- [x] **0b. Đầu vào demo đóng băng riêng** (chủ dự án, 2026-12-08, bắt buộc trước mục 1). `demo-2026-12-09-inputs.zip` ngoài repo (sha256 ở DEMO.md); worktree `../plagcheck-demo` dùng bản copy giải nén, không trỏ về repo chính. Bộ tổng hợp mới vào **thư mục seed mới**, không ghi đè `20261204`; snapshot demo giữ bộ cũ, bộ mới có snapshot riêng.

Thứ tự (ước lượng là ngày làm của agent, chưa gồm thời gian chờ duyệt). Trang xoay / cropbox (mục 7) được chen sớm khi có chỗ trống (ước lượng là ngày làm của agent, chưa gồm thời gian chờ duyệt):

| # | Việc | Ước lượng | Phụ thuộc | Rủi ro chính |
|---|---|---|---|---|
| 1 | Sửa âm tiết bị tách "c ần" (mục 1 bên dưới, chủ dự án đã chốt làm đầu tiên) | 1–1,5 | không | Thuật toán lõi: nối nhầm hai âm tiết thật; đổi số recall và số demo (sinh lại bộ tổng hợp → snapshot báo "đầu vào đổi", phải cập nhật + DECISIONS) |
| 2 | M2 task 14: đo tốc độ + `findings/eval-v0.md` (mốc trước M3) | 0,5 | 1 | Thấp; số đo trên Windows + Docker Desktop chậm hơn server |
| 3 | **Contract + API giả.** (a) Soạn OpenAPI v0 (`docs/api/`): nộp file, trạng thái, kết quả, webhook, `error_detail`, `number` / `color`, `RESULT_TTL`; dừng chờ duyệt. (b) ~~Sau khi duyệt: API giả trả `result.json` + PDF của 3 ca demo đúng schema v0, chạy bằng một lệnh Docker~~ (**bỏ**, M4-Q4 2026-12-09). (c) Schema 10 bảng của M3, hỏi trước khi làm M3. Contract có phiên bản + changelog | (a) 0,5; (b) ~1; (c) 0,5 | không; không chặn 1–2 | Phải chờ chủ dự án + phía .NET (AGENTS 5.7) |
| 4 | M3: kho Postgres, `PostgresFingerprintRetriever`, ingest / xóa, CLI `import-folder`…, benchmark 1k / 10k | 4–5 | 1, 3 (schema) | Truy vấn chậm ở 10k; kết quả phải trùng `InMemoryRetriever` (dùng snapshot demo làm phép thử) |
| 5 | M4: FastAPI + Celery, upload, idempotent `request_id`, `openapi.json` (**làm trước M3**, chủ dự án 2026-12-08: kho trong RAM tới M3) | 4–5 | 3 (contract) | Giới hạn file / PDF có mật khẩu; Celery chỉ chạy trong Docker; contract đổi muộn làm .NET sửa lại |
| 6 | M6: outbox + webhook HMAC, dọn theo `RESULT_TTL`, `/v1/health` (**đã kéo về M4**, M4-Q4 2026-12-09; M6 chỉ còn Flower) | 2–3 | 5 | Chữ ký lệch với cách .NET kiểm: cần test vector chung. **Xong mục này là .NET tích hợp được đầu–cuối** |
| 7 | Backlog M5: trang xoay / cropbox (không phụ thuộc, chen sớm được nếu gặp PDF thật bị lệch); phần 3, 6 của report; ẩn danh nguồn `private` + metadata (cần 4, 5); logo / mẫu trường (cần chủ dự án gửi file); font mono; ngữ cảnh cột nguồn | 3–4 | xem từng mục | Report đổi thì demo snapshot không đổi (chỉ so số) nhưng ảnh chụp cũ hết đúng |
| 8 | M7: eval với PDF thật, chỉnh ngưỡng, luật code HTML / PHP, tiêu chí 9, benchmark bài/giờ, PDF độc hại, README tích hợp .NET | 5+ | 5 (benchmark), thêm PDF thật | Thiếu PDF thật có nhãn; chỉnh ngưỡng làm đổi số demo |

Ghi chú: số `[n]` ở lề highlight **đã xong** trước demo (DECISIONS 2026-12-07); còn lại là đưa `number` / `color` vào kết quả (mục 3).

### 3. Contract API v0 + API giả (chủ dự án duyệt, 2026-12-08)

- [x] (a) Bản nháp `docs/api/openapi-v0.json` (`0.1.0-draft`) + `docs/api/API-v0.md` (điểm cần quyết D1–D13, chính sách phiên bản, changelog). **Duyệt 2026-12-08 → `0.1.0`** (D5, D7, D8 TẠM chờ .NET).
- [x] ~~(b) API giả~~ **bỏ** (chủ dự án duyệt M4-Q4, 2026-12-09: M4 làm API thật; T1 kèm `make up` + `curl` mẫu cho .NET). Mô tả cũ: trả `result.json` + `report.pdf` + `highlight.pdf` của 3 ca demo đúng schema v0, webhook ký HMAC; một lệnh Docker. Test: response khớp schema.
- [ ] (c) Schema DB của M3 (hỏi trước).

### 1. Sửa âm tiết bị tách (chủ dự án, 2026-12-07)

Làm **trước** benchmark của M3.

- [ ] **Sửa âm tiết bị tách khi trích xuất** ("c ần", "hi ển"; chuyển từ M7). **Lý do:** S15 bị tách 578/1567 câu (khoảng 37%; S06 161/573, S24 80/341, S17 47/596; findings/demo.md mục 2). Câu bị tách không khớp với bản viết đúng ở tài liệu khác, và bộ tổng hợp lấy câu gốc từ S15, nên mọi số recall đo trên kho thật hiện đang sai lệch; đo M3 / M7 trước khi sửa thì phải đo lại.
  - [x] (i) 2026-12-08: luật nối `extraction.split_join` (khoảng hở ≈ 0 + ghép thành một âm tiết + cùng cỡ chữ; luật "từng mảnh không hợp lệ" cũ bỏ sót `hi|ển`), **mặc định tắt**, đo trước / sau: 3 189 lần nối ở 6 mẫu lỗi, 0 ở 27 mẫu sạch, cổng không đổi (findings/split-syllables.md). S17 (vỡ mảnh cách như dấu cách) và S30 (mất glyph) ngoài luật.
  - [x] (ii) Dời vị trí token của nhãn so chéo + nhãn nháp (`make remap-labels`): 793/793 dòng, 0 không dời được, test cùng chuỗi chữ; bản gốc `*.m2.10.orig`.
  - [x] (iii) Bật mặc định, `PIPELINE_VERSION` m2.11 (2026-12-08, số đo: findings/split-syllables.md mục 5); bộ tổng hợp mới 5 seed vào thư mục riêng (`eval/datasets/plag-m2.11/<seed>/`), bộ lọc câu bị tách trong bộ sinh, snapshot riêng cho bộ mới; snapshot demo (vẫn bộ `20261204`) cập nhật + DECISIONS; chạy `test-docker`, `gate-check`, `cross-check`, `eval-plag` 5 seed.
  - [x] Chỉ số `invalid_syllables` trong quality report, cổng chỉ cảnh báo; đo 49 tài liệu (findings/split-syllables.md mục 6).
  - [x] Gắn nhãn 48 cặp so chéo mới (chủ dự án, nhập 2026-12-08 bằng `make cross-check-labels ARGS=--keep-existing`): +48 dòng, 0 dòng đổi, 0 cặp chưa nhãn; tiêu chí 10 vẫn 0,21%. 4 cặp S16 ↔ S25 có nhãn trái nhau, giữ `khuon`, chờ chủ dự án (findings/false-alarms-original.md mục 1).
  - [x] Nhập 4 nhãn câu gốc (`make eval-plag-labels`: 3 `khuon`, 1 `chep`), chạy lại số m2.11 làm **baseline** (findings/baseline-m2.11.md). **Thuật toán đóng băng** từ 2026-12-08 (DECISIONS).
  - [x] Phân tích báo oan câu gốc ở seed tệ nhất 20261208 (8/460 = 1,7%): 5 khuôn mẫu lọt bộ lọc, 2 trùng mới do nối âm tiết, 0 câu ngắn, 1 khác. Nguyên nhân hay gặp nhất: thẻ `use_case` chỉ có ở câu nguồn (3/8). Đề xuất xét thẻ ở cả hai phía (tốt nhất 1,09%, riêng nó chưa đủ); chưa sửa, chờ chủ dự án (findings/false-alarms-original.md).
  - Ghi chú gốc: nối mảnh khi hai mảnh liền nhau trên một dòng ghép thành một âm tiết hợp lệ mà từng mảnh thì không. Đo trước / sau trên 25 mẫu (số câu có âm tiết bị tách, số âm tiết dính) và recall 5 seed; commit riêng, ngưỡng trong config (AGENTS 5.7).
  - Bộ sinh tổng hợp: không lấy câu gốc / câu chép có âm tiết bị tách; sinh lại bộ tổng hợp 5 seed sau khi sửa, cập nhật số của demo nếu đổi.

## M3 — Kho tài liệu trên Postgres (tuần 6–7)
- [ ] SQLAlchemy models 10 bảng + Alembic migration đầu (`documents`, `checks` có `pages_without_text`, `extractor`)
- [ ] `PostgresFingerprintRetriever` (1 truy vấn JOIN + GROUP BY), so kết quả với `InMemoryRetriever`
- [ ] Ingest: lưu câu, fingerprint, cập nhật `hash_df` / `sentence_df`; xóa tài liệu giảm DF
- [ ] `pipeline_version`; CLI `import-folder`, `reindex --all`, `stats`, `delete-document`
- [ ] Benchmark thời gian truy xuất với kho giả 1k / 10k tài liệu
- [ ] Ở kho 1k / 10k: đo lại xem bộ lọc `sentence_df` có tự xử lý được câu khuôn mẫu không; nếu được, cân nhắc tắt nhóm use-case của `Settings.boilerplate` để khỏi bảo trì danh sách cụm từ (chủ dự án, 2026-12-07)

## M4 — API + worker (tuần 8–9)

**Trạng thái: kế hoạch duyệt 2026-12-09** (M4-Q1..Q4 kèm sửa, bên dưới). Nhánh `m4-api` tách từ `post-demo` (`01d8a16`). Contract: `docs/api/openapi-v0.json` **`0.2.4`** (2026-12-10 `0.2.3`: chốt quyết định TẠM của T2, mã `CORRUPT_PDF`; 2026-12-15 `0.2.4`: chỉ mô tả, `branch` `en` = không phải tiếng Việt) (D1 sửa theo M4-Q1, `/v1/documents*` `501` tới M3; D5, D7, D8 TẠM chờ bên .NET). Engine đóng băng ở m2.11 (findings/baseline-m2.11.md): M4 không sửa `engine/`.

M4 làm **trước** M3 (chủ dự án, 2026-12-08), nên bảng thứ tự "Sau demo" đổi: M4 không còn chờ kho Postgres.

### Câu hỏi chặn T0–T1 (đã duyệt 2026-12-09, chi tiết ở DECISIONS)

- **M4-Q1. Schema DB: duyệt kèm sửa.** Alembic migration `0001` chỉ tạo 4 bảng M4 cần (ARCHITECTURE 7). Bảng kho (`sources`, `documents`, `document_sentences`, `fingerprints`, `hash_df`, `sentence_df`) để M3.
  - `api_clients`: `id`, `name`, `key_hash` (sha256 của key), `webhook_url`, `webhook_secret` (**lưu đọc lại được**, vì phải dùng để ký), `created_at`.
  - `checks`: `id` (`chk_<ULID>`), `request_id`, `client_id`, `status` (text + `CHECK` trên tập trạng thái), `error_code`, `error_detail` (jsonb), `file_name`, `sha256`, `params_sha256`, `page_count`, `pages_without_text`, `extractor`, `params` (jsonb: `title`, `author_name`, `sources`, `exclude_external_ids`), `corpus_size`, `pipeline_version`, `timings` (jsonb), `created_at`, `finished_at`, `expires_at`.
    - **Unique `(client_id, request_id)`**, không unique `request_id` toàn bảng.
    - Idempotent "cùng request" = cùng `sha256` file **và** cùng `params_sha256` (sha256 của tham số chuẩn hóa lúc nộp, dạng `p1`: `title`, `author_name`, `sources`, `exclude_external_ids`; không có `file_name`, sửa 2026-12-09); khác một trong hai → `409 REQUEST_ID_CONFLICT`. `params_sha256` không bị xóa khi hết TTL, nên gửi lại sau TTL vẫn ra `200` (chủ dự án chọn, 2026-12-09).
    - Hết TTL: null `author_name`, `title` (trong `params`), `file_name`, cùng `matches`.
  - `check_results`: `check_id`, `word_coverage`, `sentence_ratio`, `verbatim_coverage`, `near_verbatim_coverage`, `level`, `matched_sources`, `summary` (jsonb), `matches` (jsonb, xóa khi hết TTL), `report_path`, `highlight_path`.
  - `outbox_events`: `id` (`evt_<ULID>`), `client_id`, `type`, `payload` (jsonb), `attempts`, `next_attempt_at`, `delivered_at`, `given_up_at`, `last_error` (mã lỗi / HTTP status, không có body).
  - Index: `outbox_events (next_attempt_at)` partial `WHERE delivered_at IS NULL AND given_up_at IS NULL`; `checks (expires_at)`; `checks (status)`.
  - Test: `matches` jsonb không chứa chữ của bài (chỉ số / chỉ mục / trang).
  - Cột thêm so với ARCHITECTURE 7: `error_detail`, `file_name`, `params_sha256`, `pipeline_version`, `created_at`, `finished_at`, `verbatim_coverage`, `near_verbatim_coverage`, `given_up_at`, `last_error` (theo D4, D11, D7, D1); `started_at` (migration `0002`, T5, chủ dự án duyệt 2026-12-10).
- **M4-Q2. Kho trước khi có M3: duyệt TẠM.** Worker nạp `InMemoryRetriever` khi khởi động, từ cache index của thư mục `Settings.corpus.dir` (như `make demo`), sau Protocol `CandidateRetriever` sẵn có; M3 thay bằng `PostgresFingerprintRetriever` mà không đổi API. Hệ quả:
  - `/v1/documents*` trả `501 NOT_IMPLEMENTED` tới M3 (có trong contract `0.2.0`);
  - `sources[]` (D6): kiểm theo danh sách mã trong config (`thesis`, `paper`, `textbook`; mã lạ → `400 UNKNOWN_SOURCE`), mọi mã trỏ về cùng một kho, **chưa lọc tới M3** (ghi ở API-v0.md D6 và mô tả `sources` của contract);
  - `exclude_external_ids[]` so với mã tài liệu của kho trong RAM;
  - thư mục kết quả và thư mục upload tạm phải nằm **ngoài** `corpus.dir` và ngược lại (kiểm khi khởi động + unit test): bài nộp không bao giờ lọt vào kho, dọn TTL không bao giờ xóa file kho;
  - `highlight.pdf` là bản sao bài nộp (toàn văn), chịu `RESULT_TTL` như `report.pdf`;
  - RAM: mỗi tiến trình con của worker giữ một `InMemoryRetriever` riêng, nên RAM ≈ concurrency × cỡ chỉ mục; `max_tasks_per_child` (T8) làm tiến trình con mới nạp lại kho. Số đo RAM / worker ghi ở `docs/findings/` khi làm T1 (chưa đo).
- **M4-Q3. Dependency: duyệt.** `python-multipart` và `httpx` vào dependency **runtime** (cùng FastAPI, Uvicorn, SQLAlchemy 2, Alembic, psycopg 3, Celery, Redis của ARCHITECTURE 9). Webhook gửi bằng `httpx`, `follow_redirects=False`, timeout lấy từ `Settings.webhook.timeout_s`.
- **M4-Q4. API giả: bỏ "Sau demo" 3(b).** T1 kèm hướng dẫn `make up` + `curl` mẫu cho bên .NET. Mục M6 gỡ các việc đã kéo về M4, chỉ còn Flower.

### Task (mỗi task: commit riêng, `make lint type test` xanh; task có `integration` thì thêm `make test-int` xanh)

Dữ liệu test của M4 chỉ là PDF tổng hợp sinh từ `tests/fixtures/` (kho + bài nộp), không dùng `data/samples`, để `make test-int` chạy được trên bản checkout sạch (AGENTS 2.6).

- [x] **T0. Khung.** Xong 2026-12-09: `make up` = build image runtime → postgres + redis → `alembic upgrade head` → `api` + `worker`; health `0.2.0` (nay `0.2.1`) / `m2.11`; unit + `make test-int` (6) + `make test-docker` xanh. Test `matches` không chứa chữ: làm ở T1.
  - Việc:
    - thêm dependency (M4-Q3): FastAPI, Uvicorn, SQLAlchemy 2, Alembic, psycopg 3, Celery, Redis, `python-multipart`, `httpx` (runtime);
    - `Settings.api` (`api_key` để seed client dev, `public_base_url`), `Settings.corpus.dir`; kiểm khi khởi động: thư mục kết quả / upload tạm nằm ngoài `corpus.dir` và ngược lại (M4-Q2);
    - `Settings.webhook`: thêm `timeout_s` 10, `retry_backoff_s` 60/300/1800/7200/21600/86400 (hiện thiếu 6 h, 24 h), `max_clock_skew_s` 300;
    - app FastAPI, `/v1/health`, Celery app, Alembic `0001` (M4-Q1: unique `(client_id, request_id)`, `params_sha256`, `status` text + `CHECK`, index), CLI `add-client`;
    - `make up` chạy được `api` + `worker` (bỏ profile `app` khỏi hai service này).
  - Xong khi:
    - `GET /v1/health` trả `200` với `api_version` = `0.2.x` (hằng số trong code, unit test so với `info.version` của `openapi-v0.json`) và `pipeline_version` = `m2.11`;
    - `alembic upgrade head` rồi `downgrade base` chạy được trên DB trống do test tự tạo / xóa, không đụng DB dev (`integration`);
    - unit test ghim giá trị TTL / timeout / retry / lệch giờ trong mô tả của `openapi-v0.json` với mặc định của config (đổi config mà quên contract thì test đỏ).
- [x] **T1. Luồng end-to-end tối thiểu** (chạy được đầu tiên). Xong 2026-12-09: `make test-int` tự đủ (project `plagcheck-int`, kho tổng hợp A/B + `check.pdf`, receiver trong mạng compose), 9 test xanh; test rò chữ đã thử cho đỏ (log một câu của bài → 2 test đỏ). Số đo RAM: findings/worker-ram.md. Hướng dẫn .NET: `docs/api/QUICKSTART-dotnet.md`. Idempotent cơ bản (200 / 409) đã có, test đủ ở T3.
  - Việc:
    - `POST /v1/checks` (`X-API-Key`, ghi stream xuống đĩa, chỉ kiểm `%PDF`) → dòng `checks` `queued` → `202 {check_id}`;
    - task `check`: trích xuất → so với kho → `report.pdf` + `highlight.pdf` → xóa PDF bài nộp → `check_results` + `outbox_events` trong một transaction;
    - task `webhook`: gửi `check.completed` có chữ ký, **một lần**;
    - `GET .../report.pdf`, `GET .../highlight.pdf`;
    - bộ dữ liệu thử chữ ký D8 (`docs/api/webhook-test-vector.json`: secret, timestamp, body, chữ ký đúng) cho bên .NET;
    - hướng dẫn cho bên .NET: `make up` + `curl` mẫu (nộp, xem trạng thái, tải file) (M4-Q4);
    - đo RAM / worker với kho mẫu, ghi `docs/findings/` (M4-Q2).
  - Xong khi (test `integration` trên compose: api, worker, postgres, redis, và một receiver webhook trong mạng compose):
    - có key → `202` + `chk_<ULID>`; không có key → `401`;
    - receiver nhận `check.completed` trong ≤ 60 s. Chữ ký được kiểm bằng code độc lập với `webhook.py`, và cùng code đó cho đúng chữ ký của bộ dữ liệu thử;
    - tải `files.report`, `files.highlight`: `200`, thân bắt đầu bằng `%PDF`;
    - `word_coverage`, `sentence_ratio`, số đoạn bằng đúng kết quả gọi `check_document` trực tiếp trên cùng đầu vào (engine đóng băng);
    - ràng buộc cứng:
      - trạng thái retriever không đổi sau check (`retriever.state()`), bài nộp không vào kho;
      - file bài nộp đã bị xóa;
      - log của lần chạy không chứa câu nào của bài nộp;
    - contract test cho các đường T1 làm: openapi sinh từ FastAPI khớp `openapi-v0.json` sau chuẩn hóa (path, method, status, trường bắt buộc, kiểu).
- [x] **T2. Kiểm upload (D2).** (2026-12-09: middleware ASGI `UploadGuard` + parser streaming `api/upload.py`; test `tests/unit/test_upload.py`, `tests/integration/test_upload_errors.py`. Duyệt 2026-12-10, quyết định TẠM chốt: `max_form_parts` 64, trường đơn trùng tên → `400`, `CORRUPT_PDF` ở worker; contract `0.2.3`)
  - `413 TOO_LARGE` (quá `limits.max_file_bytes`: dừng khi đang stream; quá `limits.max_pages`), `415 NOT_PDF`, `422 ENCRYPTED_PDF`, body `{error_code, message, error_detail}`.
  - Tên file UTF-8, cả dạng NFD.
  - Xong khi: mỗi mã có test; lỗi nào cũng **không** tạo dòng `checks` và không để lại file tạm; upload lớn hơn giới hạn không bị đọc hết vào RAM (test đếm byte đã đọc).
- [x] **T3. `request_id` idempotent (D1).** (2026-12-15: code có từ T1 trong `_register`; test `tests/integration/test_idempotency.py` trong tiến trình, DB riêng, Celery giả đếm job. Race ép vào nhánh `IntegrityError` bằng barrier trong `_earlier`; đột biến: bỏ `except IntegrityError` → 2 test đỏ, bỏ xóa file của request thua → 2 test đỏ. Đề xuất TẠM: check `failed` và sau `RESULT_TTL`, DECISIONS 2026-12-15) Xong khi: gửi lại cùng file → `200` cùng `check_id`, không job mới (đếm task); khác file → `409 REQUEST_ID_CONFLICT`; hai request song song cùng `request_id` → đúng một check.
- [x] **T4. Trạng thái + kết quả (D3, D11).** (2026-12-15: `GET /v1/checks/{id}` + `/result` trong `api/app.py`; worker ghi `check_results.matches` đúng dạng `CheckResult` (`format` 2, `service/checks.py` `result_of`). Test: `tests/unit/test_result_body.py`, `tests/integration/test_check_views.py` (DB riêng), `test_check_flow.py` (`[n]` của `report.pdf` đọc bằng pdfplumber = `/result`, trạng thái chỉ tiến), `test_failure_flow.py` (`GET` của check lỗi). Kiểm schema bằng `jsonschema`, đóng `additionalProperties` (`tests/support/contract.py`). Đột biến: thêm khóa chữ, `check_pages` dạng khoảng, đánh số ngược (cả trên stack), đếm từ layout, `Summary` nhận khóa thừa, hạn theo giờ app → đỏ. T7 (b) làm luôn ở đây)
  - `GET /v1/checks/{id}`: trạng thái `queued → extracting → matching → rendering → done | failed`; `summary` có `pages_without_text`, `extractor`, `verbatim_coverage`, `near_verbatim_coverage`; `pipeline_version` ở cấp đầu của `Check` (theo contract), không nằm trong `summary`.
  - `GET /v1/checks/{id}/result`: `number` / `color`, **không có văn bản câu** (`result.json` của demo có `check_text` / `source_text`; phải bỏ).
  - Xong khi:
    - response hợp lệ theo schema của `openapi-v0.json`;
    - `/result` không có khóa chữ nào;
    - `passages[].number` khớp `[n]` của `report.pdf`;
    - `409` khi chưa xong.
- [x] **T5. Nhánh lỗi (D4).** Xong 2026-12-10: `service/failures.py` (D4, `CORRUPT_PDF`), migration `0002` `checks.started_at`, chuyển trạng thái có điều kiện, time limit 900 s + handler `WorkerLostError` / `TimeLimitExceeded`, `service/sweeper.py` + beat, giới hạn vòng đời con theo số đo (findings/worker-ram.md mục T5). Test: `tests/unit/test_failures.py`, `tests/integration/test_sweeper.py`, `tests/integration/test_failure_flow.py`; đột biến: tắt beat / sweeper → 7 test đỏ, bỏ giới hạn bộ nhớ → test thay con đỏ.
  - `SCANNED_PDF`, `UNREADABLE_TEXT` (fixture có sẵn), `INTERNAL` (lỗi bất ngờ, quá time limit) → `failed` + `error_detail` + `check.failed`.
  - Xong khi: mỗi mã có test `integration`; `error_detail` đúng dạng D4; không có văn bản bài trong `error_detail` / log.
  - **Sweeper** (chủ dự án, 2026-12-09; task `maintenance` chạy định kỳ bằng beat, ngưỡng trong config):
    - check `queued` quá `sweeper.requeue_after` (N phút) → đẩy lại job (an toàn khi chạy hai lần: task bỏ qua check không còn `queued`);
    - check `extracting` / `matching` / `rendering` quá time limit của task check → `failed` `INTERNAL` + `check.failed` + xóa file bài nộp và thư mục kết quả của nó;
    - file trong `uploads/` và thư mục trong `storage/checks/` không ứng với dòng DB hợp lệ (không có dòng, hoặc dòng `failed` / hết hạn) và cũ hơn `sweeper.orphan_after` (X phút) → xóa.
    - Xong khi (test `integration`, ngưỡng ngắn qua env): check `queued` không có job → được chạy xong; check kẹt `rendering` → `failed INTERNAL`, file bài nộp và kết quả bị xóa, có `check.failed`; một `highlight.pdf` mồ côi (thư mục kết quả không có dòng DB) bị xóa sau `orphan_after`, còn thư mục của check `done` chưa hết hạn thì giữ nguyên; file mới hơn `orphan_after` không bị đụng (upload đang ghi).
- [x] **T6. Retry webhook (D7).** Outbox: timeout, lịch retry, bỏ sau mốc cuối, giao ít nhất một lần. (2026-12-16: `service/outbox.py` (`attempt` khóa dòng `FOR UPDATE SKIP LOCKED`, `next_attempt_at` theo đồng hồ DB + `retry_backoff_s`, `given_up_at` sau 1 + len mốc; `dispatch_due`), task `plagcheck.outbox` (beat mỗi `webhook.poll_interval`, queue `webhook`, Redis gate `webhook.redispatch_after`). Test: `tests/unit/test_outbox_schedule.py`, `tests/integration/test_outbox.py` (DB riêng, mặc định 1m…24h, backdate), `tests/integration/test_webhook_retry.py` (stack, mốc 2 s / 3 s, poll 1 s, timeout 2 s; receiver có chế độ `fail-<n>` / `fail-always` / `slow-<n>`). Đột biến: bỏ kiểm đến hạn, lệch chỉ số mốc, bỏ cuộc trễ một lần, bỏ khóa dòng, poll bỏ gate, `event_id` mới mỗi lần, mốc = ngay → đỏ; bỏ beat của poll → 3 test stack đỏ. Quyết định: DECISIONS 2026-12-16, CHỐT 2026-12-17)
  - [x] Follow-up (chủ dự án, 2026-12-17): lỗi `send` của một sự kiện không dừng lượt poll (xóa key gate, log, đi tiếp); `webhook.poll_batch` = 500 (`LIMIT`, cũ nhất trước). DECISIONS 2026-12-17
  - Xong khi: receiver trả `500` hai lần rồi `200` → nhận đủ, `attempts` = 3, các mốc theo config (test đặt backoff ngắn qua env); receiver luôn lỗi → `given_up_at` có giá trị; `event_id` giữ nguyên giữa các lần.
- [x] **T6b. Tách service `worker-io`** (chủ dự án, 2026-12-15; bắt buộc trước khi đóng M4; duyệt kèm điều chỉnh và xong 2026-12-17). Test: `tests/unit/test_corpus_startup.py` (`WorkController` thật, pool solo, theo `-Q`), `tests/integration/test_failure_flow.py` (`test_webhooks_and_sweep_go_on_while_long_checks_hold_the_pool`, `test_worker_io_fails_a_stuck_check_while_the_worker_is_down`), `test_two_workers_share_the_queues`. Đột biến: bỏ điều kiện nạp kho → unit đỏ; compose cũ → test pool bận đỏ; bỏ `-d` trong `celery_json` → đỏ ("expected the reply of one worker"). Số đo: findings/worker-ram.md mục 7. Quyết định: DECISIONS 2026-12-17
  - Việc: service compose `worker-io` chạy `-Q webhook,maintenance`, **không nạp kho** (`worker_init` nạp khi và chỉ khi worker nghe một queue cần kho: `check`), `mem_limit` nhỏ; `worker` hiện tại chỉ còn `-Q check,ingest`.
  - Lý do: hiện `check` / `webhook` / `maintenance` dùng chung pool concurrency 2, nên (a) webhook chờ tới 900 s sau các check dài; (b) sweep (`expires` 60 s) bị bỏ khi tải nặng; (c) sweeper chạy trong chính container `worker` mà `fail_stuck` sinh ra để cứu: container đó chết thì không ai quét, tới khi nó restart.
  - Xong khi (chủ dự án duyệt 2026-12-15): test `integration` webhook / sweep vẫn chạy trong lúc hai check dài chiếm hết pool `check` (gộp với tiêu chí queue riêng của T8); dừng `worker`, `worker-io` vẫn đánh `failed` một check kẹt; unit test: worker không nghe `check` thì không nạp kho; `make test-docker` xanh sau T6b (sửa compose).
- [ ] **T7. TTL (D5).** Celery beat dọn file theo `retention.result_ttl`, giữ cột số.
  - Xong khi (test đặt TTL vài giây qua env): sau hạn, `report.pdf` / `highlight.pdf` / `/result` trả `410 EXPIRED`, `files` = `null`, `GET` vẫn có `summary`; file trên đĩa đã bị xóa.
  - (chủ dự án, 2026-12-15) T7 **không xóa dòng `checks`** (giữ `sha256`, `params_sha256`, `status`): test gửi lại cùng `request_id` sau TTL → `200`, `status` `done`, file → `410`.
  - [x] (chủ dự án, 2026-12-15) `_file` trong `app.py` (và mọi chỗ khác của API) so `expires_at` bằng `now()` của DB, như đã sửa ở `delete_orphans`; có test lệch đồng hồ app. **Làm ở T4** (2026-12-15): `_owned` dùng chung cho `GET`, `/result`, file; test `test_expiry_follows_the_database_clock`.
  - [ ] Đề xuất (TẠM, agent 2026-12-15, chờ chủ dự án): `expires_at` / `finished_at` hiện do **worker** ghi bằng `datetime.now(UTC)` (`run_check`, `fail_check`), chỉ phép so là theo `now()` của DB. Một đồng hồ cho cả chuỗi: trong transaction cuối của `run_check` đọc `select(func.now())` một lần, dùng cho `finished_at`, `expires_at`, `created_at` / `expires_at` của sự kiện; `fail_check` cũng vậy. Đổi mốc giờ trong webhook nên cần chủ dự án duyệt.
- [ ] **T8. Cứng hóa Celery.** Còn lại: `acks_late` và unit test cấu hình. ~~4 queue, `prefetch=1`~~ (đã có từ T0), ~~queue riêng~~ (T6b), ~~time limit, `max_tasks_per_child`~~ (đã làm ở T5, 2026-12-10: `worker.check_time_limit_s`, `worker.max_tasks_per_child`, `worker.max_memory_per_child_kib`).
  - Xong khi: unit test cấu hình. Tiêu chí "webhook vẫn được gửi trong lúc check dài đang chạy" đã gộp vào T6b.
- [ ] **T9. Xuất `docs/api/openapi.json` + contract test đủ mọi đường.** Xong khi: `make openapi` sinh file; test so với `openapi-v0.json` (chuẩn hóa như T1) xanh cho mọi path, kể cả `/v1/documents*` (`501` tới M3).
- [ ] **T10. Vận hành tối thiểu.** Log có `check_id`, không có chữ; `/v1/health` báo DB / Redis / kho. Xong khi: test log; health trả `503` khi DB tắt.
- Cuối M4: `make test-int`, `make test-docker`, `make cov`; báo cáo theo AGENTS mục 7.

### Để sau M4

- `/v1/documents*` thật, lọc theo `sources[]`: M3.
- Flower: M6.
- `sources[]` lọc thật (D6): M3.
- Ẩn danh nguồn `private` (D12): M5.

Ánh xạ việc cũ của M4: FastAPI + upload → T1, T2; `summary` → T4; `error_detail` → T5; `request_id` → T3; Celery → T1, T8; `Storage` → T1; `openapi.json` → T9; tên file có dấu → T2. Từ M6 kéo về: HMAC (T1), retry (T6), dọn theo TTL (T7), `/v1/health` (T0, T10).

## M5 — Report + highlight (tuần 10–11)
- [ ] `report.pdf` đủ 7 phần theo `ARCHITECTURE.md` mục 6.1 (mục 1 có số trang không trích được chữ, extractor), nguồn `private` ẩn danh
- [ ] `highlight.pdf`: annotation theo màu nguồn, popup, số thứ tự khớp report, bookmark
- [ ] Test trang xoay / cropbox lệch
- [ ] Font mono cho report (đoạn code, mã tài liệu): Noto Mono thiếu chữ tiếng Việt → chọn Noto Sans Mono hoặc DejaVu Sans Mono, thêm vào Docker image, test in đủ chữ tiếng Việt
- Backlog sau M5-lite (demo 2026-12-09):
  - [ ] Phần 3 của report: từ bị loại theo loại (bìa, mục lục, tham khảo, caption, câu ngắn, câu phổ biến, câu khuôn mẫu)
  - [ ] Phần 6: danh sách câu phổ biến / khuôn mẫu đã bỏ qua (thu gọn)
  - [ ] Nguồn `private` ẩn danh ("Tài liệu nội bộ #12"), metadata nguồn (tên, năm, khoa), tác giả và thời gian nộp / trả ở phần 1
  - [ ] Logo, tên trường, mẫu chính thức
  - [ ] Ngữ cảnh quanh câu trùng ở cột nguồn; tô từ nguồn theo đúng cửa sổ so khớp (hiện LCS lại với các từ trùng của bài)

## M6 — Webhook + vận hành (tuần 12)
- [ ] Flower
- Đã kéo về M4 (M4-Q4, 2026-12-09): outbox + HMAC (T1), retry backoff (T6), dọn theo `RESULT_TTL` (T7), `/v1/health` + log có `check_id` (T0, T10)

## M7 — Cứng hóa + chỉnh ngưỡng (tuần 13–14)
- [ ] Chạy eval với PDF thật, chỉnh k / w / ngưỡng, ghi `docs/findings/eval-v1.md`
- [ ] Âm tiết vỡ mảnh cách như dấu cách (S17, 8,3% âm tiết lỗi sau m2.11), mất glyph ở bản pdfplumber (S30; bản pdftotext trong kho sạch) và fixture `english` bị phân loại sai ngôn ngữ (vào nhánh `vi`, cảnh báo 6,1%): findings/split-syllables.md mục 7. Chỉnh ngưỡng cảnh báo `warn_invalid_syllable_ratio` (TẠM 4%) khi kho có khoảng 100 tài liệu
- [ ] Luật code cho HTML / PHP (thẻ `<tr>`, `<td>`, `<?php`…): 26 trang của S20 hiện bị cổng trang loại thay vì thành `code` (findings/page-gate.md mục 4)
- [ ] Chỉnh ngưỡng `high_exclusion` (TẠM 40%) và ngưỡng cổng theo trang
- Âm tiết bị tách khi trích xuất: đã chuyển lên "Sau demo" (task đầu tiên, chủ dự án 2026-12-07)
- [ ] Tiêu chí 9 của M2 (báo oan câu gốc ≤ 1%): trượt đã biết, chấp nhận (DECISIONS 2026-12-08). Baseline m2.11: 1,5% (7/460, seed 20261208; findings/baseline-m2.11.md). Khi có PDF thật: phân tích lấp lỗ "kề đoạn ≥ 2" (cứu lại câu khuôn mẫu cạnh câu `khuon` không thẻ) và độ nhiễu của tiêu chí (410–460 câu gốc mỗi seed, mỗi câu ≈ 0,22 điểm %); findings/false-alarms-original.md, common-filter.md mục 8. Phương án `use_case` hai phía đã bị bác
- [ ] Benchmark số bài/giờ/worker; đề xuất cấu hình server
- [ ] Mức trần cho `requeue_lost` (hiện chỉ gửi lại khi queue `check` rỗng; tải nặng kéo dài thì check mất job chờ không giới hạn): ví dụ gửi lại bất kể queue khi `queued` quá 1 giờ (DECISIONS 2026-12-15)
- [ ] Đo lại `worker.max_memory_per_child_kib` và `WORKER_MEM_LIMIT` với kho cỡ thật (chủ dự án, 2026-12-15). `ru_maxrss` tính cả phần kho dùng chung copy-on-write, nên với kho lớn mức nền của con có thể vượt 1 GiB: con bị thay sau **mọi** task, giới hạn thành vô dụng. Cân nhắc đổi thành mức nền đo lúc fork + delta (findings/worker-ram.md)
- [ ] Test PDF độc hại / treo parser; worker non-root, giới hạn RAM
- [ ] README triển khai + hướng dẫn tích hợp cho .NET
