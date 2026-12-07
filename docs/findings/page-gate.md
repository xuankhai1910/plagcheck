# Cổng theo trang (M2 task 12), 2026-12-07

Lệnh: `make page-gate` → `eval/out/page_gate.md` (git-ignored, chỉ số đếm). `PIPELINE_VERSION` m2.8.

Mỗi trang không gần trống có dòng `body` / `caption` được xét trên từ của các dòng **không phải `code` / `header_footer`**.
Lý do bỏ `header_footer`: header chạy có dấu sẽ thêm âm tiết có dấu cho mọi trang rác.
Trang trượt: các dòng `body` / `caption` của nó chuyển sang vùng mới `unreadable` (không fingerprint, không tính `eligible_words`).
Áp cho cả bài kiểm tra và tài liệu kho.

## 1. Luật P1 theo trang (như PLAN viết) loại oan nhiều trang đọc được

Đo trên 25 mẫu OK (1.386 trang được xét), 34 trang fixture có chữ và 244 trang của 5 bộ tổng hợp:

| Nhóm | Trang xét | P1 nguyên | P1 bỏ điều kiện dính | **Luật trang (engine)** | Từ body/caption mất (luật trang) | Dòng văn xuôi tiếng Việt mất |
|---|---|---|---|---|---|---|
| 25 mẫu | 1.386 | 99 | 53 | **26 (chỉ S20)** | 1.111 | 0 |
| fixture | 34 | 3 | 3 | 3 (`mixed_garbage`) | 141 | 0 |
| 5 bộ tổng hợp | 244 | 2 | 2 | **0** | 0 | 0 |

Các trang đọc được mà P1 loại oan:

- **Điều kiện dính** (glued > 2%): S06 (27 trang), S24 (19 trang), S17 (2), S11 p28. Đây là văn bản tiếng Việt thật, dính chữ do PDF.
- **Tiếng Việt không dấu** (nhánh `other`, hư từ tiếng Anh ~1–2%): S25 p78–81 (hợp lệ / L 67–80%, có dấu / L 7–9%); bộ tổng hợp 20261204/P06 p6 và 20261207/P03 p3 (chép từ đoạn không dấu).
- **Bảng thực thể dính chữ** (nhánh `vi`, hợp lệ / D 44–68%): S11 p24–27 (có dấu / L 31–53%).
- **Danh sách use case tiếng Anh ngắn** (hư từ 3,3%): S05 p28 (có dấu / L 23%).

## 2. Luật trang của engine (TẠM, `quality.page_readable`)

Một trang **đọc được** khi có ít nhất một tín hiệu mà rác ASCII do font hỏng không đạt được:

- âm tiết có dấu / L ≥ `min_accented_syllable_ratio` (10%, dùng lại ngưỡng của cổng). Rác: ≤ 0,4% (findings/extraction.md 9.5);
- hư từ tiếng Anh / L ≥ `min_function_word_ratio` (10%, dùng lại ngưỡng của cổng);
- hợp lệ thô / L ≥ `page_min_raw_valid_ratio` (50%, mới). Tiếng Việt không dấu: 67–91%; rác chữ cái: ≤ 34% trên cả văn bản.

Trang có L < `page_min_letters` (10) không bị xét. Trang không có dòng `body` / `caption` không bị xét (không có gì để loại).
Không dùng hợp lệ / D và tỷ lệ dính ở mức trang: đó là hai nguồn loại oan ở mục 1.
Tắt được bằng `PLAGCHECK_QUALITY__PAGE_GATE=false`; `make code-diff` tắt nó ở cả hai lần gắn nhãn.

## 3. Fixture `mixed_garbage` (tiêu chí 14)

10 trang: `TLTTPTLTPT`. T = đoạn chương tốt, L = một đoạn qua ánh xạ "glyph → chữ ASCII ngẫu nhiên" (`GARBAGE_SEED` 7),
P = một đoạn qua ánh xạ "glyph → ký tự in được ngẫu nhiên" (`PRINTABLE_SEED` 11, ánh xạ riêng của fixture, không import `eval/ascii_garbage.py`).
Truth ghi `garbage_pages` = 2, 5, 7, 9.

- Cổng toàn tài liệu cho qua (nhánh `vi`, hợp lệ / D 100%, hợp lệ thô 77,1%), đúng ca lọt của 9.8.
- **Rác bị loại theo hai đường, giống nhau ở cả pdfplumber và pdftotext:**

| Trang rác | Kiểu | Loại vì | Ghi chú |
|---|---|---|---|
| 2 | chữ cái | `unreadable` | L 32, hợp lệ / L 0% |
| 5 | in được | `code` | cả 3 dòng thành `code` (luật nội dung), L = 0 nên luật trang không xét |
| 7 | chữ cái | `unreadable` | L 61, hợp lệ / L 4,9% |
| 9 | in được | `unreadable` + `code` | 1 dòng `code`, 3 dòng còn lại `unreadable` (L 30, hợp lệ / L 10%) |

- Kết quả: 100% từ của trang rác ra khỏi vùng được so; 0 trang tốt mất từ. `pages_unreadable` = 3, không phải 4: trang 5 đã là `code`.
- Test đo trên **từ**, không trên số trang: `test_mixed_garbage_with_pdfplumber`, `test_mixed_garbage_with_pdftotext` (docker).

## 4. S20: 26 trang bị loại (chủ dự án xem bằng mắt)

Agent đã xem bằng mắt (trên máy, không chép chữ ra đây): các trang là code HTML/PHP mà luật code bỏ sót
(thẻ `<tr>`, `<td>`, `<link>`, `<meta>`, `<?php … ?>`), có vài nhãn tiếng Việt ngắn trong thẻ.
**0 dòng văn xuôi tiếng Việt** (`is_vietnamese_prose`, ≥ 8 token) nằm trên các trang này.

| Trang | L | hợp lệ / L | có dấu / L | hư từ / L | Từ body bị loại |
|---|---|---|---|---|---|
| 13 | 31 | 6,5% | 6,5% | 0,0% | 32 |
| 14 | 38 | 7,9% | 7,9% | 0,0% | 48 |
| 17 | 45 | 6,7% | 2,2% | 0,0% | 50 |
| 19 | 50 | 4,0% | 4,0% | 0,0% | 62 |
| 22 | 24 | 12,5% | 4,2% | 0,0% | 27 |
| 25 | 40 | 7,5% | 2,5% | 0,0% | 45 |
| 36 | 22 | 36,4% | 4,5% | 9,1% | 25 |
| 39 | 42 | 7,1% | 2,4% | 0,0% | 47 |
| 46 | 20 | 10,0% | 0,0% | 0,0% | 28 |
| 49 | 40 | 7,5% | 2,5% | 0,0% | 45 |
| 53 | 68 | 11,8% | 8,8% | 0,0% | 68 |
| 55 | 44 | 4,5% | 2,3% | 0,0% | 47 |
| 63 | 39 | 7,7% | 2,6% | 0,0% | 45 |
| 71 | 32 | 9,4% | 3,1% | 0,0% | 38 |
| 72 | 44 | 4,5% | 2,3% | 0,0% | 47 |
| 78 | 36 | 16,7% | 2,8% | 2,8% | 49 |
| 80 | 39 | 7,7% | 2,6% | 0,0% | 43 |
| 88 | 30 | 10,0% | 3,3% | 0,0% | 35 |
| 93 | 47 | 10,6% | 8,5% | 0,0% | 52 |
| 98 | 32 | 12,5% | 3,1% | 3,1% | 38 |
| 99 | 20 | 0,0% | 0,0% | 0,0% | 23 |
| 100 | 27 | 18,5% | 0,0% | 0,0% | 36 |
| 103 | 25 | 12,0% | 4,0% | 0,0% | 30 |
| 104 | 42 | 4,8% | 2,4% | 0,0% | 45 |
| 106 | 45 | 4,4% | 0,0% | 2,2% | 50 |
| 111 | 50 | 14,0% | 8,0% | 0,0% | 56 |

- Trang 53, 93, 111 có âm tiết có dấu 8–9%, sát ngưỡng 10%: là nhãn form / tiêu đề trang trong thẻ HTML, không phải câu văn.
- Hệ quả: `excluded_ratio` của S20 tăng từ 30,61% lên **42,17%** (`code` 26,23% + `unreadable` 11,56%) → S20 có cờ `high_exclusion`, cùng S30 (40,28%) và S32 (40,13%).
- Theo nhãn: đây là code bị luật code bỏ sót, không phải trang rác. **Chủ dự án (2026-12-07):** chấp nhận, tiêu chí 14 ĐẠT; luật code cho HTML để backlog M7.

## 5. Biên an toàn trên rác mô phỏng

Văn bản 3 chương (587 token) qua 4 kiểu biến đổi của `eval/ascii_garbage.py`, 200 seed, cắt thành "trang" có kích thước cố định:

| Kích thước trang (token) | Số trang rác | Lọt luật trang | Tỷ lệ lọt | Đạt tín hiệu hư từ | … và có ≥ 5 hư từ khác nhau | Đạt hợp lệ / L | Đạt có dấu |
|---|---|---|---|---|---|---|---|
| 30 | 15.051 | 168 | 1,1% | 162 | 1 | 10 | 0 |
| 60 | 7.200 | 49 | 0,7% | 48 | 7 | 1 | 0 |
| 120 | 3.200 | 11 | 0,3% | 11 | 3 | 0 | 0 |
| 240 | 1.600 | 5 | 0,3% | 5 | 4 | 0 | 0 |

- Cả văn bản: không seed nào trong 20 seed đầu lọt (test `test_page_gate_margin_on_simulated_garbage`, kèm điều kiện ≤ 1% ở trang 60 token).
- **Điểm yếu là tín hiệu hư từ:** một âm tiết tiếng Việt hay gặp ("và", "của", "là"…) bị ánh xạ thành đúng một hư từ tiếng Anh ngắn ("a", "to", "is"…) rồi lặp lại khắp trang. Cổng toàn tài liệu có cùng điểm yếu (cả văn bản: hư từ tới 7,2% ở một seed, ngưỡng 10%).
- Phương án siết (**không làm**, chủ dự án 2026-12-07: rác lọt không khớp nguồn nào nên không gây báo oan, chỉ lệch thống kê): tín hiệu hư từ cần thêm ≥ 5 hư từ **khác nhau** trên trang.
  Trên rác mô phỏng nó giúp nhiều ở trang ngắn (30 token: 162 → 1) nhưng ít ở trang dài (120 token: 11 → 3; 240 token: 5 → 4).
  Chưa đo trên PDF tiếng Anh thật (dự án chưa có).

## 6. Không đổi

- `make gate-check` xanh (fixture mới `mixed_garbage`: OK, pdfplumber, nhánh `vi`).
- `make code-diff` mã thoát 0.
- So chéo m2.8: 592 cặp câu (như m2.7), 264 đoạn có nhãn + 88 ô trống có nháp, mọi nhãn vẫn khớp. Header file nhãn và file nháp chuyển sang m2.8.
- 5 seed: số liệu giống hệt m2.7, tiêu chí 6 vẫn đạt (trộn nguồn: trung bình 92,9%, thấp nhất 89,5%). 0 trang tổng hợp bị loại.
