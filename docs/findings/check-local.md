# `make check` trên mẫu thật: mốc 1 của M2

Ngày chạy: 2026-12-04, Docker image (poppler 25.03). Lệnh: `make check FILE=<mã> CORPUS=data/samples`.
Kho = 33 file của `data/samples`, trừ 8 file cổng từ chối và trừ chính bài kiểm tra: **24 tài liệu được so**.
Output có chữ nằm ở `eval/out/check/` (git-ignored). File này chỉ ghi mã mẫu và số đo, không ghi chữ của tài liệu.
Tham số mặc định của `config.py` (k = 5, w = 8, sim 0,70 / 0,90, câu ≥ 8 token, câu phổ biến khi `sentence_df` ≥ 5).
Chưa có bộ lọc câu khuôn mẫu nào ngoài `sentence_df` (task 13).

## 1. Kết quả 6 mẫu

| Mẫu | Extractor | Từ hợp lệ | `word_coverage` | `sentence_ratio` | Mức | Nguồn (số từ) | Đoạn |
|---|---|---|---|---|---|---|---|
| S31 | pdfplumber | 23.800 | 0,03% | 0,12% | low | S05 (8) | 1 |
| S33 | pdfplumber | 9.065 | 0,00% | 0,00% | low | - | 0 |
| S20 | pdfplumber | 7.906 | 8,26% | 8,81% | medium | S10 (391), S02 (170), S21 (51), S03 (41) | 7 |
| S30 | pdftotext | 8.294 | 0,33% | 1,21% | low | S11 (27) | 6 |
| S07 | pdfplumber | 7.496 | 0,19% | 0,75% | low | S14 (8), S17 (6) | 3 |
| S12 | pdfplumber | 2.988 | 11,68% | 12,00% | medium | S21 (223), S17 (43), S02 (24), S16 (23), S25 (22), S27 (9), S13 (5) | 18 |

Không câu nào bị gắn `common`: với 24 tài liệu, chưa câu nào có mặt ở ≥ 5 tài liệu kho.

## 2. Đọc từng cặp câu (người làm đọc trên máy, phân loại)

1. **Trùng thật.** S20 ↔ S10, S20 ↔ S21, S20 ↔ S02 và S12 ↔ S21 có các đoạn nhiều câu liên tiếp giống nhau, sim 0,72–1,0, đúng trang.
   Đây là đoạn giới thiệu công nghệ / mở đầu chép chung (có thể cùng từ một nguồn ngoài). Thuật toán bắt đúng.
2. **Tiêu đề mục có đánh số.** Ví dụ S31 ↔ S05, S30 ↔ S11 / S15 / S08, S07 ↔ S17: tiêu đề chương/mục ngắn (5–7 chữ, cùng chủ đề phân tích/thiết kế hệ thống).
   Số mục (`2.2.1.3.`) thành token `<num>` nên tiêu đề 7 chữ đủ ngưỡng 8 token. Đây là báo oan.
3. **Mục lục lọt vào `body` ở phía nguồn.** S30 khớp với các dòng mục lục có dấu chấm dẫn của S11 (trang 3). Luật mục lục chưa bắt được mục lục của S11.
   Đã sửa 2026-12-04 (`PIPELINE_VERSION` m2.3): số trang dính dấu chấm dẫn, xem `cross-check.md` mục 4. Số đo trong file này là trước bản sửa.
4. **Câu theo mẫu đặc tả use case.** S12 ↔ S02 / S13 / S15 / S16 / S25 / S27 có sim 0,70–0,82: câu ngắn 8–12 token theo khuôn đặc tả (tên ca sử dụng, bước đăng nhập).
   Ở câu ngắn, khác 1–2 từ vẫn đạt 0,70. Báo oan, hoặc ít nhất là "kiến thức phổ biến".
5. **Lời cảm ơn.** S07 ↔ S14 / S17: một câu cảm ơn 8 token giống hệt. `sentence_df` = 2 < 5 nên vẫn được tính.
6. **Ký tự thay thế trong S21.** S21 dùng `ƣ` (U+01A3, LATIN SMALL LETTER OI) thay cho `ư` (U+01B0) ở 25 chỗ trong các câu khớp (font mã cũ ánh xạ sai).
   Câu chứa chữ `ư` của S21 vì vậy chỉ đạt 0,90–0,97 thay vì 1,0. Ở câu có nhiều chữ `ư`, sim có thể tụt dưới 0,70 và mất match.

Các nhóm 2–5 sẽ được đếm có hệ thống bằng so chéo (task 8) trước khi đề xuất cách lọc (task 13, M2-Q4).

## 3. Tốc độ

- Dựng chỉ mục kho lần đầu (cache lạnh, 33 file, gồm cổng chất lượng và pdftotext dự phòng): **88,4 s**. Từ cache: **2,1 s**.
- Trích xuất + chỉ mục bài kiểm tra: 1,2–7,8 s (S30 chậm nhất: chạy cả pdftotext).
- Các bước so khớp (truy xuất + căn câu + tính điểm): **< 0,01 s** mỗi bài với kho 24 tài liệu.
- Mỗi lần `make check` còn tốn vài giây khởi động container (không tính ở trên).

## 4. Sửa trong lúc chạy

- `make` in lại dòng lệnh, gồm cả tên file: recipe `check` giờ chạy im lặng (`@`, `--progress quiet`).
- Tên file có dấu bị hỏng khi make trên Windows chuyển sang `docker`: `FILE` nhận thêm mã mẫu (`make check FILE=S20`),
  CLI tra tên file trong `eval/out/sample_ids.tsv`. Cách này cũng giữ tên file khỏi dòng lệnh.
