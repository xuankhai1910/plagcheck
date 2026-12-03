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
