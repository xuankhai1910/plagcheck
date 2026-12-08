# Âm tiết bị tách khi trích xuất ("c ần", "hi ển")

PLAN "Sau demo" mục 1. Đo ngày 2026-12-08 trên 33 mẫu `data/samples` (chỉ mã, chỉ số đếm). Lệnh: `python -m eval.split_syllables` (bảng ở `eval/out/split_syllables.md`), `make gate-check` có / không `PLAGCHECK_EXTRACTION__SPLIT_JOIN=true`.

## 1. Ba kiểu lỗi, không phải một

Dấu hiệu chung: hai từ liền nhau trên một dòng mà ghép lại thành **một** âm tiết hợp lệ ("cặp"). Ở mẫu sạch, dấu hiệu này gần như không có (S16: 0 cặp trên 7 542 cặp từ; S25: 1 trên 12 405), nên nó tách được lỗi khỏi văn bản thường. Khoảng hở giữa hai mảnh (chia cho cỡ chữ) cho thấy 3 kiểu khác nhau:

| Kiểu | Mẫu | Khoảng hở của cặp (trung vị) | Dấu cách thường của mẫu | Ví dụ mảnh |
|---|---|---|---|---|
| A. Mảnh dính nhau (glyph dấu vẽ riêng) | S15, S06, S24, S12 | ≈ 0 (−0,01 … 0,05) | ≈ 0,22 | `th\|ống`, `hi\|ển`, `c\|ần`, `q\|uản` |
| B. Âm tiết vỡ nhiều mảnh, cách như dấu cách | S17 | ≈ 0,29 | ≈ 0,22 | `h\|ệ`, `ố\|n`, `á\|c` |
| C. **Mất glyph** (không phải tách) | S30 | ≈ 0,55 | ≈ 0,30 | `c\|a` (= "của" mất "ủ"), `kho\|n` (= "khoản") |

- Luật "từng mảnh không hợp lệ" của PLAN cũ **không** đủ: ở `hi|ển` cả hai mảnh đều hợp lệ (S15: 391 cặp kiểu này).
- Kiểu C mà nối lại thì ra **chữ sai** ("ca" thay "của"): phải loại, và khoảng hở loại được.
- Cặp sai ở mẫu sạch: `và|c`, `ngữ|c` (ngôn ngữ C), `n|hóa`: khoảng hở = dấu cách thường (0,2–0,25), bị loại. `a|i`, `b|i`, `s|i` của S31 (khoảng hở 0, nghi là chỉ số dưới trong công thức): bị loại nhờ điều kiện cùng cỡ chữ.

## 2. Luật (`extraction.split_join`, `quality.join_split_syllables`)

Nối từ `a` với từ kế bên phải `b` trên cùng dòng khi đủ cả 4 điều kiện: không có dấu câu ở chỗ nối, hai mảnh chỉ có chữ cái và ghép thành một âm tiết hợp lệ, khoảng hở trong [−0,1; 0,1] × cỡ chữ lớn hơn, cỡ chữ nhỏ / lớn ≥ 0,9. Lặp từ trái sang phải, nên âm tiết vỡ 3 mảnh cũng được nối. Từ nối = text ghép, bbox hợp, font của mảnh đầu: ánh xạ token → từ → (trang, bbox) giữ nguyên. Chỉ áp cho pdfplumber; pdftotext đã có luật nối riêng (`pdftotext_join_gap`). Ngưỡng 0,1 nằm giữa cụm ≈ 0 và cụm dấu cách ≈ 0,2.

## 3. Số đo trước / sau (luật bật)

| Mẫu | Lần nối | Cặp trước → sau | Âm tiết hợp lệ / L trước → sau |
|---|---|---|---|
| S15 | 1 651 | 1 746 → 142 | 0,8833 → 0,9247 |
| S06 | 681 | 1 074 → 333 | 0,8289 → 0,8873 |
| S24 | 434 | 649 → 209 | 0,8256 → 0,8905 |
| S12 | 3 | 4 → 1 | 0,9380 → 0,9390 |
| S17 | 127 | 967 → 873 | 0,8320 → 0,8400 |
| S30 | 293 | 2 299 → 2 081 | 0,6153 → 0,6243 (mẫu dùng pdftotext: không ảnh hưởng) |
| 27 mẫu còn lại | **0** | không đổi | không đổi |

- **Không có lần nối nào ở mẫu sạch** (283 072 từ). Tổng 3 189 lần nối, tất cả ở 6 mẫu có lỗi.
- Cổng chất lượng (`make gate-check`, 49 tài liệu gồm fixture): kết luận và extractor được chọn **giống hệt** khi bật / tắt, `required_failures=0`. S06: tỷ lệ từ dính 1,9% → 0,2% (trước đó sát ngưỡng chuyển pdftotext 2%).
- Còn lại sau khi sửa: kiểu B (S17, 873 cặp) và kiểu C (S30) không thuộc luật này; xem mục 4.

## 4. Chưa xử lý

- **S17 (kiểu B):** mảnh cách nhau như dấu cách thường, hình học không phân biệt được với hai từ thật. Nối theo chữ (bỏ điều kiện khoảng hở) sẽ nối nhầm `và|c` ở mẫu sạch. Để M7 nếu gặp nhiều PDF như vậy.
- **S30 (kiểu C, mới):** mất glyph ("của" → "c a"), là lỗi font / trích xuất khác. S30 qua cổng bằng pdftotext (62,4% với pdfplumber). Cần chủ dự án biết: văn bản của S30 trong kho có chữ hỏng.

## 5. Bật mặc định (chưa làm, cần ở bước sau)

Luật đổi vị trí token của S06, S12, S15, S17, S24 → phải: tăng `PIPELINE_VERSION`; ánh xạ lại nhãn so chéo (`eval/labels/cross_check_labels.tsv`: 37 dòng chạm S06, 36 S12, 44 S15, 73 S17) theo từ, có test; sinh bộ tổng hợp mới vào thư mục riêng (bộ `20261204` của demo giữ nguyên, truth cũ gắn với m2.10 nên eval từ chối chạy trên bộ cũ); cập nhật snapshot demo.
