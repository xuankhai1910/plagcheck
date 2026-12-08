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
- **S30 (kiểu C, mới):** mất glyph ("của" → "c a"), là lỗi font / trích xuất khác. S30 qua cổng bằng pdftotext (62,4% với pdfplumber); bản pdftotext trong kho sạch (mục 6).

## 5. Bật mặc định: m2.11 (2026-12-08)

`extraction.split_join` = true, `PIPELINE_VERSION` m2.11.

**Nhãn so chéo dời vị trí** (`make remap-labels`, `eval/remap_labels.py`; bản gốc `eval/labels/*.m2.10.orig`): 598/598 nhãn chính thức và 195/195 nhãn nháp dời được, **0 không dời được**; 202 đầu nhãn đổi vị trí (S06 45, S12 31, S15 51, S17 75). Test `tests/regression/test_remap_labels_real.py` (docker): mỗi đầu nhãn sau khi dời phủ cùng chuỗi chữ (bỏ khoảng trắng) như trước, tính riêng từ từ cũ và từ mới; file đã ghi bằng đúng kết quả dời từ bản gốc.

**Bộ tổng hợp mới** `eval/datasets/plag-m2.11/<seed>/` (5 seed; bộ `eval/datasets/plag/` của m2.10 giữ nguyên, P07 của `20261204` cùng sha256). Bộ sinh bỏ câu nguồn / câu gốc còn dấu hiệu bị tách (`quality.split_pairs`). Tài liệu của bộ mới khác bộ cũ, nên số theo seed không so cặp được; so trung bình / thấp nhất:

| | m2.10 (bộ cũ) | m2.11 (bộ mới) |
|---|---|---|
| Recall chép nguyên đoạn TB / min | 99,6% / 97,9% | 100,0% / 100,0% |
| Recall sửa nhẹ TB / min | 99,1% / 97,7% | 98,0% / 90,0% |
| Recall viết lại ý TB / min | 57,5% / 48,9% | 67,9% / 64,7% |
| Recall trộn nguồn TB / min (tiêu chí 6) | 92,4% / 89,5% | **96,2% / 92,9%** (ĐẠT) |
| Báo oan câu gốc, seed tệ nhất (tiêu chí 9) | 1,6% | 1,7% (seed 20261208, 4 câu chưa nhãn; nếu là `chep`: 0,9%) |

- Sửa nhẹ min 90,0% (seed 20261207, 27/30): một seed, chưa xem từng câu.

**So chéo** (`make cross-check`, dòng mặc định "khuôn mẫu + lấp lỗ kề đoạn ≥ 2"):

| | m2.10 | m2.11 | m2.11 sau nhập nhãn (2026-12-08) |
|---|---|---|---|
| Cặp câu `chep` / `khuon` / chưa nhãn | 238 / 354 / 0 | 232 / 331 / **48** | 234 / 377 / 0 |
| `chep` bị bỏ | 4 | 4 | 4 |
| Báo oan trung vị (tiêu chí 10, < 1%) | 0,10% | 0,21% (ĐẠT) | 0,21% (ĐẠT) |
| Báo oan lớn nhất | 1,92% | 1,52% | 1,52% |

- 48 cặp chưa nhãn là trùng **mới**: câu của S06 / S12 / S15 / S17 / S24 trước bị tách nên không khớp, nay khớp. Chủ dự án gắn nhãn ngày 2026-12-08: 46 `khuon`, 2 `chep`. 4 cặp S16 ↔ S25 có nhãn trái nhau, đang giữ `khuon` (findings/false-alarms-original.md mục 1).
- 6 `chep` / 23 `khuon` đã có nhãn không còn xuất hiện: cặp câu đổi do câu được nối (chưa xem từng cặp).

**Demo** (`tests/regression/demo_snapshot.json`, vẫn bộ `20261204` của m2.10): ca (a) 32,55% → 32,45% (21 đoạn), (b) không đổi, (c) S25 8,22% → 8,24%, 39 → 42 đoạn. Bản demo đóng băng (tag) không đổi. Bộ mới: `demo_snapshot_m2.11.json`.

## 6. Chỉ số âm tiết lỗi (`invalid_syllables`, cảnh báo)

`TextQuality.invalid_syllables` / L: token `INVALID` (có chữ Việt, không phải âm tiết) + token ASCII không phải âm tiết dài ≤ 2 chữ ("c", "n", "ng": mảnh âm tiết, glyph mất). Nhánh tiếng Việt, > `quality.warn_invalid_syllable_ratio` (0,04 TẠM) → cảnh báo `high_invalid_syllables` trong `QualityReport.warnings` và log; **không chặn**. Đã thử 2 định nghĩa khác: chỉ `INVALID` (mẫu sạch S16 1,6% cao hơn S15 bị tách 0,3%), mọi token không hợp lệ (tiếng Anh, code: S20 55%) — đều không tách được mẫu lỗi.

49 tài liệu của `make gate-check` (m2.11, nối bật; extractor được giữ). Cột "tắt" đo cùng định nghĩa với `split_join` tắt.

| Tài liệu | Kết luận | Extractor | Âm tiết lỗi (tắt) | Âm tiết lỗi (m2.11) | Cảnh báo |
|---|---|---|---|---|---|
| S02 | OK | pdfplumber | 0,4% | 0,4% | |
| S03 | OK | pdfplumber | 1,5% | 1,5% | |
| S05 | OK | pdfplumber | 0,9% | 0,9% | |
| S06 | OK | pdfplumber | 6,9% | 2,4% | |
| S07 | OK | pdfplumber | 0,1% | 0,1% | |
| S08 | OK | pdfplumber | 1,2% | 1,2% | |
| S09 | OK | pdfplumber | 0,4% | 0,4% | |
| S10 | OK | pdfplumber | 0,5% | 0,5% | |
| S11 | OK | pdfplumber | 5,6% | 5,6% | có |
| S12 | OK | pdfplumber | 0,7% | 0,6% | |
| S13 | OK | pdfplumber | 0,3% | 0,3% | |
| S14 | OK | pdfplumber | 0,1% | 0,1% | |
| S15 | OK | pdfplumber | 5,3% | 0,8% | |
| S16 | OK | pdfplumber | 1,6% | 1,6% | |
| S17 | OK | pdfplumber | 9,2% | 8,3% | có |
| S18 | OK | pdfplumber | 3,8% | 3,8% | |
| S20 | OK | pdfplumber | 8,4% | 8,4% | có (code PHP trong `body`, M7) |
| S21 | OK | pdfplumber | 1,1% | 1,1% | |
| S24 | OK | pdfplumber | 8,2% | 3,0% | |
| S25 | OK | pdfplumber | 1,2% | 1,2% | |
| S27 | OK | pdfplumber | 0,5% | 0,5% | |
| S28 | UNREADABLE_TEXT | (pdfplumber) | 54,7% | 54,7% | (bị từ chối) |
| S30 | OK | **pdftotext** | 1,7% | 1,7% | |
| S31 | OK | pdfplumber | 1,5% | 1,5% | |
| S32 | OK | pdfplumber | 1,9% | 1,9% | |
| S33 | OK | pdfplumber | 0,2% | 0,2% | |
| S01, S04, S19, S22, S23, S29 | SCANNED_PDF | – | – | – | |
| S26 | TOO_LARGE | – | – | – | |
| fixture `english` | OK | pdfplumber | 6,1% | 6,1% | có |
| fixture `mixed_garbage` | OK | pdfplumber | 6,1% | 6,1% | có |
| fixture `code_heavy` | OK | pdfplumber | 1,1% | 1,1% | |
| fixture `ascii_garbage`, `garbage_english`, `legacy_tcvn3` | UNREADABLE_TEXT | – | 15–62% | 15–62% | (bị từ chối) |
| 6 fixture còn lại qua cổng | OK | pdfplumber | 0,0–0,5% | 0,0–0,5% | |
| fixture `blank_pages`, `scanned`, `vector_text`, `encrypted` | SCANNED_PDF / ENCRYPTED_PDF | – | – | – | |

- **S30 sạch trong kho**: cổng giữ bản pdftotext (âm tiết lỗi 1,7%, ngang S31). "Mất glyph" (mục 1, kiểu C) chỉ có ở bản pdfplumber, đã bị cổng bỏ (hợp lệ thô 62%).
- Cảnh báo ở fixture `english`: tài liệu chủ yếu tiếng Anh nhưng bị phân loại sai ngôn ngữ, vào nhánh `vi`. Đã đưa vào backlog M7 (mục 7). Ngưỡng 4% giữ TẠM, xem lại khi kho có khoảng 100 tài liệu (DECISIONS 2026-12-08).

## 7. Backlog (chưa sửa)

- **S17**: âm tiết vỡ mảnh với khoảng hở như dấu cách (8,3% âm tiết lỗi sau khi bật nối): M7.
- **Fixture `english`**: phân loại ngôn ngữ sai (vào nhánh `vi`), nên bị cảnh báo âm tiết lỗi 6,1%: M7 (chủ dự án, 2026-12-08).
- **S30**: mất glyph ở bản pdfplumber; bản trong kho (pdftotext) sạch. Giữ trong kho; xem lại nếu cổng đổi sang giữ pdfplumber: M7.
