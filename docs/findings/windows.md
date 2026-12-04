# So cửa sổ con cho câu bị gộp (M2, sau mốc 2)

Ngày chạy: 2026-12-04, Docker image, `PIPELINE_VERSION` m2.4 (index không đổi). Đo trên **cùng 8 PDF** của bộ tổng hợp (seed 20261204), dựng lại bằng `generator_align` của truth (DECISIONS 2026-12-04). Nhãn: `eval/labels/cross_check_labels.tsv`.

## 1. Vấn đề

- Ở eval-v0, 4/5 câu chép bị sót vì bị cắt câu gộp với câu gốc đứng trước (dòng không có dấu kết câu). Sim của cả câu tụt xuống dưới 0,70.
- Chủ dự án thấy cùng lỗi trên tài liệu thật: tiêu đề có số mục dính vào câu sau (S20, mục 1.1.2; 41 token).

## 2. Cách làm

Xem ARCHITECTURE §4.3 và DECISIONS 2026-12-04 (TẠM).

- Một câu dài ≥ 1,5 lần câu kia thì chấm thêm cửa sổ tốt nhất của câu dài, độ dài bằng câu ngắn ± 2 token. Áp dụng cả hai phía (check dài hoặc nguồn dài).
- sim của cặp = max(sim cả câu, sim cửa sổ). Chỉ từ trong LCS của cửa sổ được tô và được tính.
- Điều kiện: câu ngắn ≥ 12 token, và cửa sổ chứa điểm bắt đầu của một fingerprint chung của hai câu.

## 3. Các phương án đã thử

Các phương án đánh dấu * đo trước khi đổi cách gán câu báo (gán theo cả câu), nên precision và báo oan của chúng lệch về phía xấu. Recall không bị ảnh hưởng.

| Phương án | Recall nguyên đoạn / sửa / trộn | Báo oan câu gốc (không `common`) | Cặp so chéo |
|---|---|---|---|
| Không cửa sổ (trước) | 100 / 98,0 / 91,3% | 31 (0) | 501 |
| Câu ngắn ≥ 8, không cần fingerprint * | 100 / 100 / 97,8% | 69 (36) | 1127 |
| Câu ngắn ≥ 12, không cần fingerprint * | 100 / 100 / 95,7% | 38 (6) | 596 |
| Câu ngắn ≥ 16, không cần fingerprint * | 100 / 98,0 / 93,5% | 34 (3) | 539 |
| Câu ngắn ≥ 8, cần fingerprint | 100 / 100 / 97,8% | 59 (26) | 935 |
| **Câu ngắn ≥ 12, cần fingerprint (chọn)** | **100 / 100 / 95,7%** | **35 (3)** | **583** |

- Câu ngắn 8–11 token rất dễ khớp nhầm: phần lớn cặp mới là khuôn use-case ("Hệ thống hiển thị …", "Người dùng nhập …") hay cụm từ chung. 5 âm tiết giống nhau cộng thêm vài từ là đủ đạt 0,70 trong một cửa sổ 8 token.
- 12 token là độ dài mà một đoạn chép chung chắc chắn có fingerprint (k = 5, w = 8).

## 4. Kết quả phương án chọn (so với không cửa sổ, cùng PDF)

| Kiểu | Recall trước → sau | Precision trước → sau |
|---|---|---|
| chép nguyên đoạn | 100% → 100% (41/41) | 85,4% → 85,4% (41/48) |
| sửa vài từ | 98,0% → **100%** (50/50) | 100% → 100% (50/50) |
| viết lại ý (chỉ báo số) | 54,5% → 59,1% (26/44) | 60,8% → 61,9% |
| trộn nguồn | **91,3% → 95,7%** (44/46) | 91,3% → 91,7% (44/48) |

- Đúng nguồn / tìm thấy vẫn 100%, đúng trang vẫn 100% ở kiểu sửa vài từ và trộn nguồn. Precision chung (trừ viết lại ý): 92,3% → 92,5%.
- Báo oan trên câu gốc: 31 → 35 / 489 (6,3% → 7,2%): `khuon` 29, chưa có nhãn 6.
  - 6 cặp chưa nhãn đều là S25 → S16 (khuôn CRUD, vùng chủ dự án đã gắn nhãn trộn `chep` / `khuon`). Danh sách có chữ ở `eval/out/eval_plag_unlabelled.md`, chờ nhãn.
  - Câu gốc không `common`: 0 → 3 báo oan.
- Câu sót còn lại: 2 câu trộn nguồn < 12 token (P07).
  - Một câu 8 token không có fingerprint chung (như eval-v0).
  - Một câu chép ngắn hơn 12 token bị gộp với câu gốc: dưới ngưỡng cửa sổ.
- `word_coverage`: P03 −5,0 → −4,0 điểm, P08 −1,7 → +0,4 điểm; P01, P02, P07 không đổi.

## 5. So chéo (25 mẫu)

- Cặp câu: 501 → 583, từ trùng 6.179 → 7.179. Thời gian 25 lần check: 0,32 → 0,48 s.
- Đoạn để gắn nhãn (`eval/out/cross_check_passages.md`): 344 đoạn.
  - 79 ô trống có cặp câu mới chưa nhãn; 1 ô trống có nhãn trái nhau.
  - 265 đoạn đã có nhãn đủ: 22 `chep`, 243 `khuon`.
- Bộ lọc khuôn mẫu 4 loại (tham khảo cho task 13): trung vị 0,00% → 0,31%.

## 6. Giới hạn

- Vẫn một match cho mỗi (câu check, tài liệu nguồn). Một câu dài chứa hai câu chép từ cùng một nguồn chỉ được tính một.
- Câu chép < 12 token bị gộp vẫn bị sót. Việc tách tiêu đề có số mục ở bước cắt câu (bước tiếp theo) xử lý một phần.
- Tần suất câu gộp trên PDF thật chưa đo được bằng truth. Số cặp so chéo tăng thêm 82 là ước lượng gián tiếp, chờ nhãn.
