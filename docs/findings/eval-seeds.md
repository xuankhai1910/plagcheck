# Đo bộ đạo văn tổng hợp trên 5 seed (tiêu chí 6 của M2)

Ngày chạy: 2026-12-07, Docker image, `PIPELINE_VERSION` m2.7. Lệnh: `make plag-set`, `make eval-plag`. Bảng đầy đủ (theo seed, theo tài liệu): `eval/out/eval_plag.md` (chỉ số đếm).

- Seed cố định trong `Settings.evaluation.plag_seeds`: 20261204, 20261207, 20261208, 20261209, 20261210. Seed 20261204 là bộ cũ, nên số của nó so được với findings/code-content.md mục 4.
- Mỗi seed một bộ 8 tài liệu (2 tài liệu mỗi kiểu), ở `eval/datasets/plag/<seed>/`. Kho 22 mẫu, như trước.
- Recall của một seed = câu phát hiện / câu chép của 2 tài liệu cùng kiểu trong seed đó. Trung bình và thấp nhất lấy trên 5 seed.
- PDF tổng hợp sạch hơn PDF thật: chỉ đo khâu so trùng (M2-Q2).

## 1. Recall

| Kiểu | 20261204 | 20261207 | 20261208 | 20261209 | 20261210 | Trung bình | Thấp nhất |
|---|---|---|---|---|---|---|---|
| chép nguyên đoạn | 100% (41/41) | 100% (38/38) | 97,9% (47/48) | 100% (52/52) | 100% (40/40) | 99,6% | 97,9% |
| sửa vài từ | 100% (41/41) | 100% (53/53) | 97,7% (42/43) | 98,0% (50/51) | 100% (44/44) | 99,1% | 97,7% |
| **trộn nguồn** | 89,5% (51/57) | 95,7% (44/46) | 90,9% (40/44) | 93,0% (53/57) | 95,3% (41/43) | **92,9%** | **89,5%** |
| viết lại ý (chỉ báo số) | 48,9% (22/45) | 72,2% (26/36) | 60,0% (24/40) | 50,0% (18/36) | 56,2% (18/32) | 57,5% | 48,9% |

**Tiêu chí 6 (trung bình ≥ 90%, thấp nhất ≥ 85%): đạt.**

- Đúng nguồn / tìm thấy: 100% ở mọi kiểu, mọi seed.
- Tiêu chí 4 (≥ 98%) vẫn đo theo định nghĩa cũ (một bộ). Theo seed: thấp nhất 97,9% (seed 20261208, sót 1 câu).

## 2. Precision

| Kiểu | Trung bình | Thấp nhất |
|---|---|---|
| chép nguyên đoạn | 90,3% | 82,0% |
| sửa vài từ | 100% | 100% |
| trộn nguồn | 93,5% | 83,7% |
| viết lại ý (chỉ báo số) | 75,9% | 70,7% |

- Precision chung (trừ viết lại ý) theo seed: 93,7% / 93,8% / 96,3% / 94,0% / 94,0%.
- Câu báo sai đều là câu gốc khuôn mẫu bị báo (mục 3). Việc này thuộc task 13.

## 3. Báo oan trên câu gốc, theo seed

| Seed | Câu gốc | Bị báo | `chep` (bắt đúng) | Báo oan | `khuon` | Chưa nhãn | Báo oan / câu gốc | Nếu chưa nhãn là `chep` | Trên câu không `common` |
|---|---|---|---|---|---|---|---|---|---|
| 20261204 | 462 | 18 | 0 | 18 | 18 | 0 | 3,9% | 3,9% | 0 |
| 20261207 | 497 | 34 | 8 | 26 | 20 | 6 | 5,2% | 4,0% | 0 |
| 20261208 | 533 | 24 | 6 | 18 | 11 | 7 | 3,4% | 2,1% | 1 |
| 20261209 | 497 | 27 | 7 | 20 | 9 | 11 | 4,0% | 1,8% | 1 |
| 20261210 | 475 | 16 | 2 | 14 | 11 | 3 | 2,9% | 2,3% | 0 |

- Seed mới tạo cặp (câu gốc ↔ câu kho) chưa ai gắn nhãn: 27 câu báo, 20 cặp khác nhau, liệt kê có chữ ở `eval/out/eval_plag_unlabelled.md`. Chủ dự án gắn rồi chạy `make eval-plag-labels`.
- Tiêu chí 9 (≤ 1%) vẫn trượt ở mọi seed, kể cả khi mọi câu chưa nhãn là `chep`. Bộ lọc khuôn mẫu là việc của task 13.

## 4. Câu trộn nguồn bị sót (18 câu trên 5 seed)

| Seed | < 12 token | ≥ 12 token |
|---|---|---|
| 20261204 | 1 | 5 |
| 20261207 | 1 | 1 |
| 20261208 | 2 | 2 |
| 20261209 | 2 | 2 |
| 20261210 | 2 | 0 |
| **Tổng** | **8** | **10** |

- Không câu sót nào khớp với nguồn khác: lỗi là bỏ sót, không phải gán sai nguồn.
- Tiêu chí 6 đạt, nên chưa tách câu sót theo nguyên nhân (cắt câu / cửa sổ / vùng code / khác). Điều kiện dừng của chủ dự án chỉ yêu cầu bảng này khi trượt.

## 5. Lỗi phân vùng tìm ra khi sinh bộ (m2.7)

- Lần sinh đầu, 2/40 tài liệu trượt round-trip: seed 20261209 P02 (48 câu) và seed 20261208 P05 (61 câu).
  - Recall chép nguyên đoạn của seed 20261209 khi đó: 65,4%.
- Nguyên nhân là lỗi của `zones.py`, không phải của bộ sinh.
  - Một câu xuống dòng có dòng cuối bắt đầu bằng "danh mục của …" (chữ thường), nằm ở trang 4–5.
  - Luật tiêu đề phần đầu khớp dòng đó, nên các trang trước nó thành `cover` và không được so.
- Sửa: tiêu đề phần đầu phải bắt đầu bằng chữ hoa. `PIPELINE_VERSION` m2.7.
- Ảnh hưởng tới mẫu thật: trên 25 mẫu, 0 dòng đổi vùng. Có 18 dòng chữ thường khớp luật cũ (S07 8, S24 9, S27 1). Tất cả nằm ở trang 23 trở đi, sau tiêu đề thật đầu tiên, nên không đổi gì.
- Không đổi seed. Bộ được sinh lại với cùng 5 seed: 40/40 tài liệu qua round-trip.
