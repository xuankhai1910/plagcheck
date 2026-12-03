# Quyết định

Nhãn: `CHỐT` = đã xác nhận; `TẠM` = giá trị mặc định để làm tiếp, chờ chủ dự án xác nhận.

| Ngày | Quyết định | Nhãn | Lý do / ghi chú |
|---|---|---|---|
| 2026-11-28 | Thuật toán v1: shingle + winnowing → so khớp câu bằng LCS; không AI/embedding | CHỐT | ARCHITECTURE.md mục 4 |
| 2026-11-28 | Extractor chính pdfplumber, dự phòng pdftotext; PyMuPDF chỉ cho highlight | CHỐT | Test thật: PyMuPDF dính ~11% ranh giới âm tiết trên PDF LaTeX |
| 2026-11-28 | Tài liệu đem check không bao giờ vào kho | CHỐT | Yêu cầu của trường |
| 2026-11-28 | Ngoài phạm vi v1: DOCX, OCR, semantic, Internet, trích dẫn hợp lệ | CHỐT | |
| 2026-12-03 | `RESULT_TTL` = 7 ngày | TẠM | Chờ xác nhận với phía .NET |
| 2026-12-03 | Ngưỡng sim 0.70 (gần nguyên văn) / 0.90 (nguyên văn) | TẠM | Chỉnh lại ở M7 bằng eval set |
| 2026-12-03 | Report tách % theo `sources.kind` (internal / external / internet), chưa tách từng source | TẠM | Đổi được chỉ bằng template + scoring |
| 2026-12-03 | Danh sách source ban đầu: `thesis` (đồ án/luận văn, private), `paper` (bài báo, public), `textbook` (giáo trình, public) | TẠM | Seed bằng migration, sửa được qua DB |
| 2026-12-03 | Máy dev Windows dùng `uv` (winget `astral-sh.uv`, uv tự cài Python 3.12) và GNU make (winget `ezwinports.make`) | CHỐT | Máy chỉ có Python 3.11, chưa có uv/make; cần để chạy `make lint type test` |
| 2026-12-03 | Mọi thứ cần `pdftotext` (spike trích xuất, extractor dự phòng) chạy trong Docker image của dự án (poppler-utils). Cấm dùng `pdftotext` xpdf trên Windows | CHỐT | `pdftotext` trên PATH Windows là xpdf 4.06, không có `-bbox-layout`, kết quả khác poppler. Code kiểm tra `pdftotext -v` phải là poppler, không thì dừng |
| 2026-12-03 | ReportLab là dependency **dev**, chỉ import trong `tests/fixtures/`, dùng sinh PDF tổng hợp (kể cả kiểu LaTeX: đặt từng từ, không có ký tự dấu cách). Fixture cần WeasyPrint thì sinh trong Docker | CHỐT | Mục 9 không có lựa chọn dùng được: PyMuPDF chỉ cho `highlight_pdf.py`, WeasyPrint trên Windows cần GTK |
| 2026-12-03 | Trang "gần như không có text" = < 50 ký tự khác khoảng trắng (`quality.near_empty_page_chars`) | TẠM | ARCHITECTURE mục 5 chưa có số; chỉnh theo spike/M1 |
| 2026-12-03 | Ngưỡng từ dính: > 2% token dính → chạy lại bằng poppler (`quality.max_glued_token_ratio`). Token dính = không phải âm tiết hợp lệ nhưng tách được thành ≥ 2 âm tiết hợp lệ | TẠM | ARCHITECTURE chỉ nói "tỷ lệ cao"; PyMuPDF trên PDF LaTeX là ~11%, pdfplumber ~0% |
| 2026-12-03 | Timeout `pdftotext` 120 s mỗi file (`extraction.pdftotext_timeout_s`) | TẠM | Chưa có trong ARCHITECTURE |
| 2026-12-03 | Không so khớp vùng `caption` ở v1 (`filters.include_captions=false`) | TẠM | Mục 3.6 nói "tuỳ chọn caption", mục 4.5 chỉ tính `body` |
| 2026-12-03 | Toán tử ngưỡng: hash giữ khi `df ≤ max(5, 1%·N)`; câu phổ biến khi `df ≥ 5`; mức thấp khi `< 2%`, cao khi `> 15%`; ứng viên giữ khi `≥ 3` hash chung; sim `≥ 0.70` / `≥ 0.90` | TẠM | Ghi đúng chữ của ARCHITECTURE mục 4.2–4.5 |
| 2026-12-03 | Biến môi trường dạng `PLAGCHECK_<NHÓM>__<TRƯỜNG>`; sai tên trường trong nhóm → lỗi khi khởi động | CHỐT | Bắt lỗi gõ nhầm cấu hình sớm. Chủ dự án duyệt sau M0 |
| 2026-12-03 | Docker image: `python:3.12-slim-trixie`, poppler 25.03, `fonts-noto-core` (Noto Serif/Sans có tiếng Việt), `fonts-noto-mono` (Noto Mono, **không** phủ đủ chữ tiếng Việt, chỉ dùng cho code) | TẠM | M5: font mono của report đổi sang Noto Sans Mono hoặc DejaVu Sans Mono (`fonts-dejavu-core`), cả hai có đủ chữ tiếng Việt |
| 2026-12-03 | Redis chạy bằng image chính thức `redis:8-alpine` (service `redis`) | CHỐT | Chủ dự án chọn Redis thay Valkey sau M0 |
| 2026-12-03 | Cổng host mặc định: postgres `55432`, redis `56379`, chỉ bind `127.0.0.1` | CHỐT | Chủ dự án duyệt sau M0. Máy dev đã có container khác chiếm 5432; đổi qua `POSTGRES_PORT`/`REDIS_PORT` trong `.env` |
| 2026-12-03 | `api`/`worker`/`beat` nằm sau compose profile `app` đến M4; `make up` chỉ chạy postgres + redis | CHỐT | Chủ dự án duyệt sau M0; chưa có code service trước M4 |
| 2026-12-03 | Makefile có target chạy trong container (`make test-docker`, `make spike`) cho phần cần poppler/WeasyPrint; test thuần Python chạy trên Windows bằng `make test` | CHỐT | Theo chủ dự án |
| 2026-12-03 | "Âm tiết hợp lệ" (cổng UNREADABLE_TEXT) = phụ âm đầu + vần đúng chính tả, tối đa 1 dấu thanh; không kiểm luật k/gh/ngh; từ tiếng Anh trùng dạng âm tiết vẫn tính hợp lệ. Bản mẫu ở `eval/vn_syllable.py`, chuyển vào `engine/extract/quality.py` ở M1 | TẠM | ARCHITECTURE không định nghĩa; cố ý dễ dãi vì chỉ dùng làm tỷ lệ chất lượng. `docs/findings/extraction.md` |
| 2026-12-03 | Cổng UNREADABLE_TEXT (M1): nếu tỷ lệ hợp lệ tính trên mọi token có chữ < 80% hoặc từ dính > 2% thì chạy lại bằng `pdftotext`, giữ bản có tỷ lệ cao hơn; sau đó xét UNREADABLE_TEXT bằng tỷ lệ **bỏ token ASCII không phải âm tiết** (tiếng Anh/code) khỏi mẫu số | TẠM | Spike: luật hiện tại loại oan 1 mẫu nhiều tiếng Anh/code (S20) và 1 mẫu pdfplumber cắt vụn từ mà pdftotext đọc tốt (S30); vẫn loại đúng mẫu font mã cũ (S28). Rủi ro: rác toàn ASCII lọt qua, M1 thêm fixture |
| 2026-12-03 | Kết quả đo trên mẫu thật chỉ ghi bằng mã ẩn danh `S01…`; bảng mã ↔ tên file ở `eval/out/sample_ids.tsv` (git-ignored) | CHỐT | Tên file mẫu thật có thể chứa họ tên + MSSV: không được xuất hiện trong commit, docs hay log (AGENTS mục 2.6) |
| 2026-12-03 | Bỏ quy tắc giấy phép (AGENTS mục 2.7 cũ): không kiểm GPL/AGPL nữa. Vẫn giữ: PyMuPDF chỉ dùng cho highlight, không dùng trích xuất text; không dùng underthesea/pyvi; không thêm dependency ngoài ARCHITECTURE mục 9 khi chưa hỏi | CHỐT | Chủ dự án quyết sau M0. PyMuPDF bị loại khỏi trích xuất vì chất lượng (dính ~11% ranh giới âm tiết), không vì giấy phép; token = âm tiết nên không cần tách từ |
