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
| 2026-12-03 | ReportLab (BSD) là dependency **dev**, chỉ import trong `tests/fixtures/`, dùng sinh PDF tổng hợp (kể cả kiểu LaTeX: đặt từng từ, không có ký tự dấu cách). Fixture cần WeasyPrint thì sinh trong Docker | CHỐT | Mục 9 không có lựa chọn dùng được: PyMuPDF chỉ cho `highlight_pdf.py`, WeasyPrint trên Windows cần GTK |
| 2026-12-03 | Makefile có target chạy trong container (`make test-docker`, `make spike`) cho phần cần poppler/WeasyPrint; test thuần Python chạy trên Windows bằng `make test` | CHỐT | Theo chủ dự án |
