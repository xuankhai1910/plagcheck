# Phân vùng (`engine/zones.py`, M1 task 9)

Ngày đo: 2026-12-03, trong Docker image (poppler 25.03).
- Khoảng trang (mục 2) và tốc độ (mục 8) do `make zone-ranges` (`eval/zone_ranges.py`) in ra `eval/out/zone_ranges.md`.
  Script chỉ in mã mẫu, khoảng trang, số dòng/từ/token/câu và thời gian.
- Các mục 3–5 là *thử tay* bằng script tạm, không commit. Script chỉ in vị trí y và "hình dạng" dòng
  (chữ thay bằng `a`, số thay bằng `#`), không in chữ của tài liệu.

Luật và thứ tự ưu tiên: docstring của `engine/zones.py`. Mọi ngưỡng ở `Settings.zones` (TẠM, DECISIONS).

## 1. Fixture tổng hợp

So từng dòng trích xuất với nhãn trong truth JSON (`tests/unit/test_zones.py`, tiêu chí 4 của PLAN M1: ≥ 95% dòng đúng,
100% dòng mục lục/danh mục hình không bị gán `body`). Fixture không qua cổng (`garbage_english`, `ascii_garbage`) được phân vùng
trên bản trích xuất thô.

| Fixture | Dòng | pdfplumber | pdftotext (truth `code` tính là `body`) | pdftotext (so nguyên truth) |
|---|---|---|---|---|
| word_style | 110 | 100% | 100% | 95,5% (5 dòng `code` → `body`) |
| latex_style | 110 | 100% | 100% | 95,5% (5 dòng `code` → `body`) |
| figure_heavy | 44 | 100% | 100% | 100% |
| blank_40 | 40 | 100% | 100% | 100% |
| english | 38 | 100% | 100% | 100% |
| code_heavy | 45 | 100% | 100% | 46,7% (24 dòng `code` → `body`) |
| owner_password | 21 | 100% | 100% | 100% |
| garbage_english | 65 | 100% | 100% | 100% |
| ascii_garbage | 49 | 100% | 100% | 100% |

Đường pdftotext không có tên font nên luật `code` tắt (ARCHITECTURE 3.6). Dòng code thành `body` là hành vi đã định,
nên test so với truth sau khi đổi `code` → `body` (chủ dự án chấp nhận 2026-12-04, DECISIONS). Cột "so nguyên truth"
là số theo dõi, không dùng để đạt/trượt: `make test-docker` in lại ở mục "tracking numbers (not pass/fail)".
Kết quả của tài liệu đi đường pdftotext mang cờ `code_detection: off`. M2 làm nhận diện code theo nội dung,
mục tiêu ≥ 95% trên `code_heavy` ở đường pdftotext.

## 2. Khoảng trang trên mẫu thật (chủ dự án xác nhận bằng mắt)

`dòng / từ` là số dòng và số từ của vùng. Trang đánh số từ 1 theo file PDF.

**S31** (90 trang, pdfplumber)

| Vùng | Dòng / từ | Trang |
|---|---|---|
| cover | 35 / 465 | 1, 3, 5 (trang 2 và 4 không có chữ) |
| toc | 104 / 2.579 | 14–17 |
| list_of_figures | 48 / 1.234 | 19–21 |
| header_footer | 80 / 80 | 11–90 |
| caption | 44 / 466 | 29, 31, 33, 35, 37, 42, 44, 46–47, 49–61, 63, 65–67, 69–70, 72–73, 75–76, 79–84, 86–87 |
| body | 1.882 / 24.809 | 6–13, 18, 22–59, 61–79, 81–89 |
| references | 20 / 145 | 90 |

**S32** (48 trang, pdfplumber)

| Vùng | Dòng / từ | Trang |
|---|---|---|
| cover | 21 / 112 | 1, 3 |
| toc | 28 / 635 | 6–7 |
| list_of_figures | 20 / 473 | 9–10 |
| header_footer | 50 / 55 | 5, 9–48 |
| caption | 18 / 176 | 12–14, 16–18, 20–24, 40, 47 |
| body | 587 / 4.742 | 5, 11–13, 15–16, 18–48 |
| code | 499 / 2.196 | 23, 25–39, 41–46 |
| references | - | - |

S32 không có dòng nào chứa `THAM KHẢO`, `REFERENCES` hay `BIBLIOGRAPHY`, nên không có vùng `references`.
Chủ dự án xem tài liệu (2026-12-04): S32 không có mục tài liệu tham khảo, kết quả đúng.

**Chủ dự án xác nhận bằng mắt khoảng trang của S31, S32, S33 (2026-12-04): đúng. Tiêu chí 4 của PLAN M1 đạt.**

**S33** (51 trang, pdfplumber)

| Vùng | Dòng / từ | Trang |
|---|---|---|
| cover | 12 / 65 | 1 |
| toc | 63 / 419 | 2–3 |
| list_of_figures | 103 / 1.017 | 4–6 |
| header_footer | 51 / 51 | 1–51 |
| caption | 96 / 860 | 11–15, 17–18, 20–49 |
| body | 719 / 9.332 | 7–50 |
| references | 7 / 67 | 51 |

**Mẫu viewer dùng để dò luật** (không bắt buộc xác nhận):

| Mẫu | Extractor | cover | toc | list_of_figures | header_footer | caption | references | appendix | code |
|---|---|---|---|---|---|---|---|---|---|
| S20 (118 tr.) | pdfplumber | 1–2 | 3 (18 dòng) | - | 3–118 (116 dòng) | - | 118 | - | - |
| S25 (88 tr.) | pdfplumber | - | 2–3 (69 dòng) | - | 1–88 (264 dòng) | - | 88 | - | - |
| S30 (81 tr.) | pdftotext | - | 1 (1 dòng) | 48 (1 dòng) | 1–81 (248 dòng) | 31 (1 dòng) | 49–50 | 51–81 | `code_detection: off` |

- S30: trang 1 chỉ có tiêu đề `MỤC LỤC` và footer, trang 48 chỉ có một tiêu đề `DANH MỤC HÌNH…`: các dòng mục lục
  không có trong lớp chữ của bản này.
- S20 không có dòng nào khớp luật caption; luật `code` không gán dòng nào.

## 3. Dải mép trang (`edge_band`) cho header/footer

Đo vị trí các dòng chỉ có số trang (`12`, `- 12 -`, `Trang 3`, `iv`…) trên 25 mẫu có chữ: khoảng cách từ dòng tới mép trên/dưới,
tính theo tỷ lệ chiều cao trang.

| Mẫu | Trang | Dòng chỉ có số | ≤ 0,08 | ≤ 0,10 | ≤ 0,12 |
|---|---|---|---|---|---|
| S02 | 37 | 37 | 37 | 37 | 37 |
| S03 | 41 | 33 | **0** | 33 | 33 |
| S05 | 40 | 78 | **1** | 41 | 41 |
| S06 | 94 | 94 | 94 | 94 | 94 |
| S07 | 99 | 111 | 68 | 68 | **100** |
| S08 | 28 | 0 | 0 | 0 | 0 |
| S09 | 59 | 51 | 51 | 51 | 51 |
| S10 | 33 | 40 | **0** | 32 | 32 |
| S11 | 49 | 120 | 51 | 58 | 58 |
| S12 | 37 | 38 | 37 | 37 | 37 |
| S13 | 77 | 84 | 76 | 76 | 76 |
| S14 | 17 | 9 | 9 | 9 | 9 |
| S15 | 237 | 235 | 235 | 235 | 235 |
| S16 | 49 | 6 | 0 | 0 | 0 |
| S17 | 76 | 67 | 67 | 67 | 67 |
| S18 | 77 | 76 | 76 | 76 | 76 |
| S20 | 118 | 116 | **0** | 116 | 116 |
| S21 | 48 | 7 | 0 | 0 | 0 |
| S24 | 59 | 107 | 59 | 59 | 61 |
| S25 | 88 | 88 | 88 | 88 | 88 |
| S27 | 53 | 0 | 0 | 0 | 0 |
| S30 | 81 | 283 | 81 | 86 | 99 |
| S31 | 90 | 99 | 80 | 80 | 80 |
| S32 | 48 | 190 | 41 | 45 | 56 |
| S33 | 51 | 51 | 51 | 51 | 51 |

- Với dải 0,08, số trang của S03, S05, S10, S20 (nằm cách mép 8–10%) bị tính là `body`. Dải 0,10 bắt đủ.
- S07 có khoảng 32 trang đánh số cách mép 10–12%. Dải 0,12 bắt được, nhưng cũng bắt thêm các dòng chỉ có số ở S30, S32
  (ô bảng, số dòng code), và dải rộng hơn chạm tới dòng đầu/cuối của thân bài. Chọn 0,10 (TẠM). Số trang lọt vào `body` chỉ thêm một
  token `<num>` vào câu nối qua trang.
- Dòng chỉ có số cách mép > 20% (S05, S11, S30, S32…) là ô bảng, số dòng code, v.v.; không phải số trang.

## 4. Watermark URL/email

- S25: dòng có URL lặp trên 88/88 trang, cùng vị trí y = 0,91 chiều cao trang.
- S20 (đồ án web): các dòng code HTML có link (`<a href='http://…`) lặp trên 15 trang (13%) ở y từ 0,09 đến 0,84.
  Luật cũ ("URL/email lặp ≥ 3 trang, ở bất kỳ đâu") gán 25 dòng code này là `header_footer`.
- Luật mới: cùng vị trí y (sai lệch ≤ `watermark_y_tolerance` = 1% chiều cao) **và** trên ≥ `watermark_min_page_share` = 50% số trang.
  ARCHITECTURE 3.6 viết "cùng một chuỗi lặp lại ở cùng vị trí y". Chỉ điều kiện cùng y thì còn 3 dòng code của S20
  tình cờ cùng y = 0,74 (trang 39, 63, 80). Điều kiện 50% số trang loại nốt.

## 5. Mục lục mất số trang (S20)

Mục lục của S20 còn dấu chấm dẫn nhưng không có số trang. Dòng đầu tiên `MỞ ĐẦU……` giống tiêu đề phần mở đầu nên đóng khối mục lục,
và 17 dòng mục lục thành `body`. Sửa: dòng có dấu chấm dẫn được tính là dòng mục lục (cùng với dòng kết thúc bằng số trang),
và dòng mục lục không bao giờ là tiêu đề. S20: mục lục 18 dòng (trước 1); S25: 69 dòng (trước 22).

**Cập nhật 2026-12-04 (m2.3):** mục lục có số trang dính dấu chấm dẫn được nhận ra; vùng của S09, S11, S12, S21, S25 đổi (S25: 70 dòng mục lục). Bảng vùng trong file này là trước bản sửa; diff ở `cross-check.md` mục 4.

## 6. Lỗi tìm ra khi viết test

Lớp ký tự `[.:{dấu gạch}]` trong regex caption, phụ lục và số trang thành `[.:-–—]`. Ở đó `:-–` là một dải ký tự từ `:` đến `–` (U+2013),
gồm cả chữ Latin và hầu hết chữ tiếng Việt. Hậu quả: `Hình 2 cho thấy…` được coi là caption có dấu phân cách,
`Phụ lục 1 trình bày…` thành tiêu đề phụ lục. Sửa bằng `re.escape`; test giữ lại các ca này.
Caption trên mẫu thật giảm: S31 từ 67 xuống 44 dòng, S33 từ 100 xuống 96.

## 7. Câu hỏi mở / để sau

- ~~S32 không có vùng `references`~~: đóng 2026-12-04, tài liệu không có mục này.
- ~~S07: khoảng 32 số trang cách mép 10–12% vẫn là `body` (mục 3)~~: chủ dự án chấp nhận 2026-12-04, giữ `edge_band` = 0,10.
- Danh mục chữ viết tắt, lời cảm ơn, lời cam đoan vẫn là `body` (DECISIONS, TẠM). Các câu này giống nhau giữa nhiều đồ án;
  bộ lọc `sentence_df` của M2 sẽ cho biết có cần vùng riêng không.
- Luật caption chỉ gắn nhãn dòng chưa có nhãn, nên caption trong phụ lục là `appendix`.

## 8. Tốc độ (tiêu chí 7 của PLAN M1)

`make zone-ranges` đo trên 25 mẫu qua cổng, mỗi tài liệu chạy riêng từng bước bằng `time.perf_counter`:
trích xuất + cổng (gồm pdftotext khi chạy dự phòng), phân vùng, chuẩn hóa, cắt câu.
Không tính thời gian dựng image và khởi động container. Máy: Docker trên host Windows 11, mẫu nằm trên ổ mount từ Windows.
8 mẫu bị cổng từ chối không tính (S01, S04, S19, S22, S23, S29: SCANNED_PDF; S26: TOO_LARGE; S28: UNREADABLE_TEXT).

| ID | Extractor | Trang | Trích xuất + cổng (s) | Phân vùng (s) | Chuẩn hóa (s) | Cắt câu (s) | Tổng (s) | Trang/s | Token | Câu |
|---|---|---|---|---|---|---|---|---|---|---|
| S02 | pdfplumber | 37 | 1,04 | 0,06 | 0,03 | 0,01 | 1,13 | 32,7 | 3886 | 306 |
| S03 | pdfplumber | 41 | 0,56 | 0,03 | 0,01 | 0,00 | 0,61 | 67,5 | 1396 | 120 |
| S05 | pdfplumber | 40 | 2,80 | 0,13 | 0,07 | 0,02 | 3,02 | 13,2 | 9311 | 522 |
| S06 | pdfplumber | 94 | 4,72 | 0,19 | 0,12 | 0,03 | 5,07 | 18,5 | 15336 | 1247 |
| S07 | pdfplumber | 99 | 5,12 | 0,12 | 0,10 | 0,02 | 5,35 | 18,5 | 9740 | 879 |
| S08 | pdfplumber | 28 | 0,65 | 0,04 | 0,03 | 0,00 | 0,73 | 38,5 | 2342 | 152 |
| S09 | pdfplumber | 59 | 2,23 | 0,09 | 0,05 | 0,01 | 2,39 | 24,7 | 6720 | 483 |
| S10 | pdfplumber | 33 | 1,15 | 0,04 | 0,03 | 0,01 | 1,23 | 26,9 | 3933 | 293 |
| S11 | pdfplumber | 49 | 1,89 | 0,10 | 0,06 | 0,01 | 2,07 | 23,6 | 7928 | 662 |
| S12 | pdfplumber | 37 | 1,05 | 0,07 | 0,04 | 0,01 | 1,17 | 31,7 | 4451 | 398 |
| S13 | pdfplumber | 77 | 2,00 | 0,10 | 0,06 | 0,01 | 2,18 | 35,3 | 8570 | 665 |
| S14 | pdfplumber | 17 | 0,32 | 0,02 | 0,01 | 0,00 | 0,35 | 48,3 | 1271 | 68 |
| S15 | pdfplumber | 237 | 6,71 | 0,35 | 0,22 | 0,09 | 7,37 | 32,1 | 30824 | 2347 |
| S16 | pdfplumber | 49 | 1,99 | 0,09 | 0,07 | 0,03 | 2,18 | 22,5 | 8462 | 453 |
| S17 | pdfplumber | 76 | 3,16 | 0,16 | 0,13 | 0,02 | 3,47 | 21,9 | 13203 | 965 |
| S18 | pdfplumber | 77 | 2,37 | 0,09 | 0,06 | 0,01 | 2,53 | 30,5 | 7756 | 531 |
| S20 | pdfplumber | 118 | 4,49 | 0,16 | 0,08 | 0,03 | 4,76 | 24,8 | 9212 | 659 |
| S21 | pdfplumber | 48 | 2,17 | 0,11 | 0,06 | 0,01 | 2,36 | 20,4 | 8112 | 603 |
| S24 | pdfplumber | 59 | 2,32 | 0,12 | 0,07 | 0,02 | 2,52 | 23,4 | 9346 | 512 |
| S25 | pdfplumber | 88 | 3,35 | 0,16 | 0,10 | 0,02 | 3,64 | 24,2 | 13855 | 1008 |
| S27 | pdfplumber | 53 | 1,47 | 0,11 | 0,07 | 0,02 | 1,67 | 31,8 | 8441 | 639 |
| S30 | pdftotext | 81 | 7,19 | 0,15 | 0,13 | 0,03 | 7,49 | 10,8 | 14790 | 1020 |
| S31 | pdfplumber | 90 | 2,90 | 0,30 | 0,21 | 0,08 | 3,48 | 25,8 | 26642 | 1396 |
| S32 | pdfplumber | 48 | 1,77 | 0,10 | 0,05 | 0,01 | 1,93 | 24,8 | 7150 | 1073 |
| S33 | pdfplumber | 51 | 3,68 | 0,13 | 0,09 | 0,04 | 3,94 | 13,0 | 11646 | 779 |

**25 mẫu, 1.686 trang, 72,6 s: 23,2 trang/s trên tổng, trung vị 24,8 trang/s.**

- Trích xuất + cổng chiếm 92,4% thời gian, phân vùng 4,1%, chuẩn hóa 2,7%, cắt câu 0,7%.
- Mẫu duy nhất chạy pdftotext dự phòng (S30) chậm nhất: 10,8 trang/s, vì phải trích xuất hai lần.
- S05 và S33 (13 trang/s) chậm vì pdfplumber chậm trên các file này. Bước sau cổng của hai mẫu vẫn dưới 0,3 s.
- Chưa đặt mục tiêu tốc độ ở M1 (PLAN).
