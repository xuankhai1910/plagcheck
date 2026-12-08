# Baseline thuật toán m2.11 (đóng băng 2026-12-08)

Số chốt của engine `PIPELINE_VERSION` m2.11, trước M4. Từ ngày này thuật toán **đóng băng**: không tinh chỉnh engine, không mở vòng gắn nhãn mới, trừ khi có lỗi làm sai kết quả trên tài liệu thật (DECISIONS 2026-12-08). Mọi số đo sau phải so với file này.

Đầu vào: kho 22 mẫu (S15, S17, S25 giữ ngoài), bộ tổng hợp `eval/datasets/plag-m2.11/<seed>/` (5 seed, mỗi seed 8 tài liệu), nhãn `eval/labels/cross_check_labels.tsv` 650 dòng. Lệnh: `make eval-plag`, `make cross-check` (chạy 2026-12-08 trên `post-demo`, sau khi nhập nhãn ở mục 3).

## 1. Bộ tổng hợp (`make eval-plag`, 5 seed)

| Tiêu chí | Ngưỡng | Kết quả | |
|---|---|---|---|
| 4. Recall chép nguyên đoạn (TB / thấp nhất) | ≥ 98% | 100,0% / 100,0% | ĐẠT |
| 5. Recall sửa vài từ (TB / thấp nhất) | ≥ 85% | 98,0% / 90,0% | ĐẠT |
| 6. Recall trộn nguồn (TB / thấp nhất); đúng nguồn | ≥ 90% / ≥ 85%; ≥ 95% | 96,2% / 92,9%; 100% | ĐẠT |
| 7. Recall viết lại ý (TB / thấp nhất) | chỉ báo | 67,9% / 64,7% | – |
| 8. Precision chung trừ viết lại ý (thấp nhất / cao nhất theo seed) | ≥ 95% | 96,2% / 99,3% | ĐẠT |
| 9. Báo oan câu gốc (seed tệ nhất) | ≤ 1% | **1,5%** (7/460, seed 20261208) | **TRƯỢT, chấp nhận** |
| 11. Đúng trang / phát hiện (gộp 5 seed; thấp nhất) | ≥ 98% | 99,3% (804/810); 98,5% (seed 20261207) | ĐẠT |

Báo oan câu gốc theo seed (đã đủ nhãn, 0 cặp chưa nhãn):

| Seed | 20261204 | 20261207 | 20261208 | 20261209 | 20261210 |
|---|---|---|---|---|---|
| Báo oan / câu gốc | 0,7% (3/411) | 1,1% (5/448) | 1,5% (7/460) | 0,7% (3/414) | 0,2% (1/444) |

Recall và precision theo seed: chạy lại `make eval-plag` (`eval/out/eval_plag.md`, git-ignored).

## 2. So chéo (`make cross-check`, dòng mặc định "khuôn mẫu + lấp lỗ kề đoạn ≥ 2")

| | Kết quả |
|---|---|
| Cặp câu `chep` / `khuon` / chưa nhãn | 234 / 377 / 0 |
| `chep` bị bộ lọc bỏ | 4 |
| 10. Báo oan trung vị (< 1%) | **0,21%** ĐẠT |
| Báo oan lớn nhất; mẫu báo oan > 1% | 1,52%; 4 |
| 10. Cặp mẫu oan > 5% (cần 0) | 0 ĐẠT |

## 3. Nhãn đã nhập để có baseline

- 47 ô so chéo (findings/false-alarms-original.md mục 1): +48 dòng. 4 cặp S16 ↔ S25 trái nhãn giữ `khuon`, vì nhãn theo cặp câu ưu tiên hơn nhãn gán theo đoạn (DECISIONS 2026-12-08).
- 4 cặp câu gốc bị báo chưa nhãn (`make eval-plag-labels`): U01–U03 `khuon`, U04 `chep`; +4 dòng, 0 dòng đổi. Seed 20261208: 8/460 → 7/460 (câu U04 thành bắt đúng); seed 20261209 hết câu chưa nhãn, giữ 3/414.

## 4. Trượt đã biết

- **Tiêu chí 9** (1,5% > 1%): cả 7 câu là văn mô tả use case (findings/false-alarms-original.md mục 2–3). Phương án xét thẻ `use_case` ở hai phía **bị bác**: bỏ 5 cặp `chep` thật trên so chéo, và tốt nhất chỉ xuống khoảng 1,1%. Với 410–460 câu gốc mỗi seed, mỗi câu là 0,2–0,25 điểm %, nên tiêu chí này nhiễu theo seed. Phân tích lấp lỗ và độ nhiễu: backlog M7.
