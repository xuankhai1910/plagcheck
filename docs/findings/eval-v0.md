# Đo precision / recall trên bộ đạo văn tổng hợp (`make eval-plag`): task 10 của M2

Ngày chạy: 2026-12-04, Docker image (poppler 25.03, font Noto), `PIPELINE_VERSION` m2.4, seed 20261204.
Lệnh: `make plag-set` rồi `make eval-plag`. Script: `eval/make_plagiarism.py`, `eval/eval_plagiarism.py`.
Bảng gốc: `eval/out/eval_plag.md` (chỉ số, theo mã tài liệu). PDF và truth ở `eval/datasets/plag/` (git-ignored: PDF chứa chữ mẫu, truth chỉ có mã).

**Giới hạn (M2-Q2):**
- PDF tổng hợp do ReportLab vẽ, sạch hơn PDF thật.
- Câu nguồn được chọn để trích xuất lại không mất chữ. Các số dưới đây chỉ đo khâu so trùng (fingerprint → căn câu → chấm điểm), không đo trích xuất.
- Bộ nhỏ: 181 câu chép, 489 câu gốc.

## 1. Bộ tổng hợp

- Kho: 22 mẫu = 25 mẫu qua cổng trừ S15, S17, S25 (M2-Q1).
- 8 tài liệu, mỗi tài liệu 99–108 câu, 6 trang, có header chạy và số trang.
- P02 kiểu LaTeX: không có ký tự dấu cách.

| Tài liệu | Kiểu | Mẫu giữ ngoài (chữ gốc) | Câu chép (≥ 8 token) |
|---|---|---|---|
| P01, P02 | chép nguyên đoạn | S15, S17 | 22, 19 |
| P03, P04 | chép rồi sửa vài từ (10–25% âm tiết) | S25, S15 | 22, 28 |
| P05, P06 | viết lại ý theo luật (30–50%, đảo vế, tách/gộp câu) | S17, S25 | 23, 21 |
| P07, P08 | trộn 2–3 nguồn, đảo thứ tự câu | S15, S17 | 21, 25 |

- Mỗi tài liệu có 4 đoạn chép nằm giữa tài liệu, 3–8 câu mỗi đoạn. 6 đoạn chạy qua ngắt trang (P02, P06, P07, P08).
- Chữ gốc là ≥ 80 câu liên tiếp của một mẫu giữ ngoài, giữ nguyên cả câu khuôn mẫu.
- Câu gốc khớp với kho 22 mẫu được gắn `common` (42/489 câu).
- `make plag-set` trích xuất lại từng PDF: mọi câu truth tìm thấy ≥ 95% token và đúng trang (8/8 tài liệu).

## 2. Kết quả theo kiểu chép

Định nghĩa: DECISIONS 2026-12-04, TẠM; docstring của `eval/eval_plagiarism.py`.

| Kiểu | Câu chép | Recall (đúng nguồn) | Đúng nguồn / tìm thấy | Đúng trang / phát hiện | Đoạn phát hiện | Precision | Precision không tính `common` |
|---|---|---|---|---|---|---|---|
| chép nguyên đoạn | 41 | **100%** (41/41) | 100% | 97,6% (40/41) | 8/8 | 85,4% (41/48) | 100% (41/41) |
| sửa vài từ | 50 | **98,0%** (49/50) | 100% | 100% | 8/8 | 100% (49/49) | 100% |
| viết lại ý | 44 | 54,5% (24/44) | 100% | 100% | 8/8 | 47,1% (24/51) | 100% (24/24) |
| trộn nguồn | 46 | **91,3%** (42/46) | 100% | 100% | 8/8 | 91,3% (42/46) | 100% (42/42) |

- Precision chung (trừ viết lại ý): 92,3% (132/143). Không tính `common`: 100% (132/132).
- Đúng trang (trừ viết lại ý): 131/132 = 99,2%.
- Báo oan trên câu gốc:

  | | Báo oan |
  |---|---|
  | Tất cả câu gốc | 7,8% (38/489) |
  | Không tính `common` | 0,0% (0/447) (gần như bằng 0 theo cách dựng, xem mục 3.1) |
  | Câu `common` | 90,5% (38/42) |

  Theo loại câu gốc: bước use-case 15, câu thường 12, tiêu đề 11.

### So với tiêu chí của M2 (PLAN)

| # | Tiêu chí | Ngưỡng (TẠM) | Đo được |
|---|---|---|---|
| 4 | Recall chép nguyên đoạn | ≥ 98% | 100% |
| 5 | Recall sửa vài từ | ≥ 85% | 98,0% |
| 6 | Recall trộn nguồn; gán đúng nguồn | ≥ 90%; ≥ 95% | 91,3%; 100% |
| 7 | Recall viết lại ý | chỉ báo số | 54,5% |
| 8 | Precision nguyên đoạn / sửa / trộn; chung | ≥ 98 / 95 / 95%; ≥ 95% | có `common`: 85,4 / 100 / 91,3%, chung 92,3% (**không đạt**); không `common`: 100% cả bốn (không phải cách tính thay thế, mục 3.1) |
| 9 | Báo oan trên câu gốc | ≤ 1% | có `common`: 7,8% (**không đạt**); không `common`: 0% (theo cách dựng, mục 3.1) |
| 11 | Đúng trang nguồn | ≥ 98% | 99,2% |

Tiêu chí 8 và 9 tính trên mọi câu gốc thì **không đạt**. Cột "không `common`" không phải là cách tính thay thế (mục 3.1).

## 3. Đọc số

1. **Mọi báo oan đều là câu gốc `common`, nhưng điều đó gần như đúng theo cách dựng.**
   - `common` là câu của mẫu giữ ngoài mà chính engine này đã khớp với chính kho 22 mẫu. Bỏ `common` là bỏ trước gần hết những câu có thể bị báo oan.
   - Vì vậy 0/447 chỉ chứng minh một điều hẹp: lưới neo ±2 quanh đoạn chép không kéo câu gốc bên cạnh vào khớp. Con số này không nói gì về báo oan do văn khuôn mẫu.
   - Tương tự, precision "không `common`" = 100% chủ yếu do bỏ các báo oan đó. Phần độc lập là gán nguồn: 100% câu tìm thấy đều đúng nguồn.
   - Báo oan đến từ S17 (chữ gốc của P02, P05, P08) và S25 (chữ gốc của P06; S25 ↔ S16 đã thấy ở so chéo). Theo tài liệu: P02 7, P05 10, P06 17, P08 4.
   - 26/38 là bước use-case hoặc tiêu đề: văn khuôn mẫu, task 13 lọc theo cấu trúc.
   - 12/38 là "câu thường", nhưng đó chỉ là heuristic của script, chỉnh trên chính các cặp so chéo. **Chờ nhãn**, chưa coi là `chep`: nguyên tắc gắn nhãn nói về đoạn nhiều câu, và P06 (17 báo oan) lấy chữ gốc từ S25, nơi so chéo thấy mô tả CRUD theo một khuôn mà heuristic có thể xếp nhầm.
2. **Câu sót.** 5 câu sót ở các kiểu bắt buộc, đã đọc từng ca (chỉ số). 4/5 do cắt câu gộp, 1/5 do không có fingerprint/neo:
   - **4 câu** (P03 #42, P07 #49, P08 #13, P08 #90) bị gộp với câu gốc đứng trước. Câu gốc đó không có dấu kết câu (8–32 token), nên câu kiểm tra dài 32–63 token, gấp 2–4 lần câu chép. Sim tính trên cả câu tụt xuống 0,43–0,64 < 0,70.
     - Một phần là do cách dựng bộ: trong tài liệu thật các câu gốc này đứng riêng vì có ngữ cảnh ngắt (tiêu đề, gạch đầu dòng, đổi vùng); bố cục tổng hợp mất ngữ cảnh đó nên dòng chạy thẳng vào câu chép.
     - Điểm yếu của engine là thật: câu bị gộp thì sim bị pha loãng. Tần suất trên PDF thật chưa biết. Recall trộn nguồn 91,3% sát ngưỡng 90%, nên điểm này đáng theo dõi.
   - **1 câu** (P07 #45, 8 token, nguyên văn) nằm trong đoạn trộn nguồn đã đảo thứ tự. Câu không có fingerprint chung nào, và câu kề đến từ nguồn khác nên không có neo ±2. Đúng như thiết kế: chỉ đoạn chung ≥ 12 token mới chắc chắn có fingerprint (k = 5, w = 8).
   - Không câu sót nào bị khớp nhầm sang nguồn khác.
3. **Sai trang:**
   - 1 ca (P02 #38, tài liệu LaTeX): câu chép bị cắt câu tách thành mảnh, một mảnh ngắn khớp câu tương tự ở trang khác của cùng nguồn S31 (sim 0,82).
   - 2 ca của P08 khớp đúng một đoạn mà nguồn S27 lặp lại nguyên văn ở trang khác. Ca này được tính đúng: định nghĩa "đúng trang" chấp nhận câu nguồn giống hệt.
4. **Sai số `word_coverage`:**
   - Chép nguyên đoạn P01: 0,00 điểm. P02: +3,5 điểm, do báo oan `common`.
   - Sửa vài từ: −3,9 và −5,0 điểm; trộn nguồn: −1,7 và −2,6 điểm.
   - Lý do: engine chỉ đếm từ nằm trong LCS, còn từ bị sửa không đếm. Đây là chủ ý, vì trong phần trăm chỉ những từ thật sự giống mới được tô.
5. **Viết lại ý 54,5%** cao hơn dự kiến của ARCHITECTURE mục 10.
   - Luật viết lại (thay từ, chèn hư từ, đảo vế quanh dấu phẩy) giữ phần lớn trật tự âm tiết, nên LCS vẫn ≥ 0,70 với câu sửa 30–40%.
   - Người viết lại thật đổi cấu trúc nhiều hơn. Con số này **không** nói v1 bắt được paraphrase.

## 4. Câu hỏi cho chủ dự án (để chốt tiêu chí 8, 9)

- Tiêu chí 8 (precision) và 9 (báo oan trên câu gốc): **không** đề xuất bỏ `common` khỏi mẫu số, vì như vậy tiêu chí 9 đạt hiển nhiên.
  - Đề xuất: giữ tính trên mọi câu gốc; đo lại sau task 13 (lọc khuôn mẫu: 26/38 báo oan hiện tại).
  - 12 "câu thường" còn lại tính theo nhãn của chủ dự án: câu nằm trong đoạn được gắn `chep` thì không tính là báo oan.
- Câu chép bị gộp với dòng không có dấu kết câu (4/5 câu sót): sửa ở M2 hay để sau? Hướng có thể là cắt câu hoặc so cửa sổ con trong câu dài. Chưa sửa, trừ khi được yêu cầu.

## 5. Cập nhật 2026-12-04: tính câu gốc theo nhãn của chủ dự án

Chủ dự án đã duyệt cách tính (DECISIONS 2026-12-04, CHỐT):
- Mẫu số của tiêu chí 9 là mọi câu gốc.
- Câu gốc bị báo được tra nhãn theo cặp câu (câu của mẫu giữ ngoài ↔ câu nguồn của match chiếm nhiều token nhất): `chep` là bắt đúng (tính vào precision), `khuon` là báo oan.
- Cặp chưa có nhãn tạm tính là báo oan và được liệt kê ở `eval/out/eval_plag_unlabelled.md` (có chữ, không commit) để chủ dự án gắn, rồi chuyển vào `eval/labels/` bằng `make eval-plag-labels`.

Kết quả (vẫn m2.4, chưa có bộ lọc của task 13):

| | Số |
|---|---|
| Câu gốc | 489 (`common` 42) |
| Câu gốc bị báo | 38 |
| Nhãn `chep` (bắt đúng) | 7, đều ở P06 (chữ gốc S25) |
| Báo oan | **31 = 6,3%** (`khuon` 29, chưa có nhãn 2) |
| Báo oan theo loại | bước use-case 14, tiêu đề 11, câu thường 6 |
| Báo oan theo tài liệu | P02 7, P05 10, P06 10, P08 4 |

- Precision của chép nguyên đoạn / sửa vài từ / trộn nguồn không đổi (85,4 / 100 / 91,3%), vì 7 câu `chep` nằm ở P06 (viết lại ý). Precision kiểu viết lại ý: 47,1% → 60,8%.
- Tiêu chí 8 và 9 vẫn **không đạt**. Đo lại sau task 13 (lọc khuôn mẫu theo cấu trúc: 25/31 báo oan là bước use-case hoặc tiêu đề).
