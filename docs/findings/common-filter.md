# Bộ lọc câu khuôn mẫu (M2 task 13), 2026-12-07

Lệnh: `make cross-check` → `eval/out/cross_check.md`, mục "Bộ lọc theo nhãn chủ dự án" (mới). `PIPELINE_VERSION` m2.8.
Nhãn: `eval/labels/cross_check_labels.tsv` sau khi chủ dự án điền đủ (428 cặp câu; 592 cặp có hướng: 238 `chep`, 354 `khuon`, 0 chưa nhãn).
Các bộ lọc là luật của script eval (`VARIANTS` trong `eval/cross_check.py`), **chưa có trong engine**.

## 1. Bộ lọc chấm theo nhãn

`Báo oan` = tỷ lệ trùng của mẫu chỉ tính cặp không phải `chep` còn lại sau lọc. `Cặp mẫu oan` = cặp (bài, nguồn) > 5% mà phần `chep` < một nửa.

| Bộ lọc | chep bỏ | khuon bỏ | Từ chep giữ | Báo oan trung vị | Báo oan lớn nhất | Mẫu báo oan > 1% | Cặp mẫu oan > 5% |
|---|---|---|---|---|---|---|---|
| không lọc = hiện tại (df câu ≥ 5) | 0 | 0 | 100% | 0,75% | 5,70% | 9 | 0 |
| df câu ≥ 3 (phương án a, `max(3, 10%·N)`) | 0 | 5 | 100% | 0,75% | 5,70% | 9 | 0 |
| df câu ≥ 2 | 48 | 10 | 85,8% | 0,69% | 5,70% | 9 | 0 |
| df khớp ≥ 3 | 3 | 66 | 99,4% | 0,75% | 4,58% | 9 | 0 |
| df khớp ≥ 2 | 99 | 162 | 66,2% | 0,69% | 4,05% | 9 | 0 |
| mục lục + tiêu đề | 2 | 88 | 99,7% | 0,42% | 4,50% | 7 | 0 |
| bước use-case | 12 | 206 | 97,2% | 0,46% | 3,25% | 5 | 0 |
| cảm ơn / cam đoan | 0 | 5 | 100% | 0,69% | 5,70% | 9 | 0 |
| **khuôn mẫu (4 loại trên)** | 14 | 299 | 96,9% | **0,10%** | 1,70% | 3 | 0 |
| khuôn mẫu + df khớp ≥ 2 | 109 | 306 | 63,9% | 0,07% | 1,55% | 2 | 0 |

## 2. Nhận xét

- **Phương án (a) (hạ ngưỡng `sentence_df`) gần như vô tác dụng:** ngưỡng hiện tại (5) không bỏ cặp nào; `≥ 3` chỉ bỏ 5 cặp `khuon`. Ở kho 25 mẫu, câu khuôn mẫu hiếm khi giống hệt ở ≥ 3 mẫu. Hạ xuống 2 thì bỏ 48 cặp `chep`.
- **Lọc theo số tài liệu khớp (`df khớp`) giết cụm chép thật:** S10/S20/S21 chép chung một đoạn giới thiệu PHP, nên `df khớp ≥ 2` bỏ 99 cặp `chep` (mất 34% từ chép).
- **Khuôn mẫu theo luật (b + c)** bỏ 299/354 cặp `khuon`, trung vị báo oan 0,75% → 0,10%. Mất 14 cặp `chep` (3,1% từ chép): đều là câu ngắn 8–20 token kiểu "Hệ thống kiểm tra tính hợp lệ…", "Ngược lại trạng thái của hệ thống không thay đổi", tiêu đề "Phạm vi dự án…", nằm **trong** đoạn chép dài (S16↔S25, S09↔S17, S10↔S21). Câu dài của các đoạn đó vẫn được báo, nên không cặp mẫu chép nào biến mất.
- **Tiêu chí 10 phụ thuộc cách đọc:**
  - Đọc "tỷ lệ trùng" là mọi trùng (kể cả `chep`): hiện tại trung vị 2,21% → **trượt**; khuôn mẫu 0,32% → đạt.
  - Đọc là "báo oan" (trừ trùng mà chủ dự án gắn `chep`): hiện tại 0,75% → **đã đạt**; cặp mẫu oan > 5% = 0 ở mọi bộ lọc.

## 3. Nếu đưa vào engine (chưa làm)

- Luật `mục lục`, `tiêu đề` xét cả câu nguồn → chỉ áp được lúc so khớp (align / scoring), không ở zones.
- `bước use-case`, `cảm ơn / cam đoan` chỉ xét câu bài → có thể làm ở zones / segment (đánh dấu câu "khuôn mẫu", không so), hoặc ở scoring (vẫn so, không tính %).
- Danh sách động từ / chủ ngữ của bước use-case là tiếng Việt cố định trong code eval: phải chuyển vào `config.py` (phương án c của ARCHITECTURE 4.4.4 là danh sách do admin cấu hình).
- Phải đo lại recall 5 seed: bộ tổng hợp chép từ mẫu, có cả đoạn use-case.

## 4. Đưa vào engine (m2.9), 2026-12-07

Cài theo quyết định của chủ dự án: `engine/boilerplate.py`, `Settings.boilerplate` (4 nhóm + `gap_fill`, mặc định bật; danh sách cụm từ trong config). Từ mục 7: `gap_fill` là chế độ `off` / `sandwich` / `adjacent`.

- **Đổi vị trí so với đề xuất (CHỐT, chủ dự án 2026-12-07):** use-case và cảm ơn **không** bị loại ở bước phân vùng. Nếu loại ở đó, câu không còn được so khớp nên luật lấp lỗ không có match để cứu (12/14 cặp `chep` bị mất là use-case). Thay vào đó mọi câu được **gắn nhãn khi lập chỉ mục** (lưu trong cache, danh sách cụm từ nằm trong khóa cache). Match trên câu khuôn mẫu vẫn được liệt kê nhưng không tính, như câu `common`. Mục lục và tiêu đề xét cả hai phía (bài và nguồn); use-case và cảm ơn chỉ xét câu bài, đúng luật đã đo.
- Lấp lỗ: match khuôn mẫu nằm giữa hai match **được tính** cùng nguồn, trong một chuỗi câu bài cách nhau ≤ 2 chỉ số (`align.merge_max_gap_sentences` = 1, trùng với luật nối đoạn để gắn nhãn).
- Engine cho đúng số của luật eval: cả hai cùng bỏ 14 `chep` / 299 `khuon`.

### 4 cấu hình

So chéo 25 mẫu (`make cross-check`, nhãn của chủ dự án) và 5 seed (`make eval-plag`, bộ sinh lại ở m2.9):

| Cấu hình | `chep` bỏ | `khuon` bỏ | Báo oan trung vị (tc 10) | Mọi trùng trung vị | Recall nguyên văn TB | Recall trộn nguồn TB / thấp nhất | Báo oan câu gốc theo seed (tc 9) |
|---|---|---|---|---|---|---|---|
| không lọc | 0 | 0 | 0,75% | 2,21% | 99,6% | 92,9% / 89,5% | 2,1–4,2% |
| lọc khuôn mẫu | 14 | 299 | 0,10% | 0,32% | 99,2% | 92,4% / 89,5% | 0,0–1,4% |
| **lọc + lấp lỗ "kẹp"** (mặc định) | **11** | 298 | 0,10% | 0,32% | 99,2% | 92,4% / 89,5% | 0,0–1,4% |
| (a) `df câu ≥ 3` | 0 | 5 | 0,75% | 2,13% | 99,6% | 92,9% / 89,5% | 2,1–4,2% |

- Recall sửa vài từ không đổi (TB 99,1%). Bộ lọc làm mất 1 câu nguyên văn (seed 20261209) và 1 câu trộn nguồn (seed 20261210); lấp lỗ không cứu được hai câu này.
- Báo oan trên câu gốc của bộ tổng hợp (tiêu chí 9) giảm mạnh, nhưng vẫn > 1% ở seed 20261207 (1,4%).

### 5. Lấp lỗ chỉ cứu 3/14: **điều kiện dừng kích hoạt** (còn 11 > 5)

11 cặp `chep` còn bị bỏ:

- **3 cặp S09↔S17:** match đứng một mình (một câu bước use-case đánh số, không có câu trùng nào quanh nó). Không luật lấp lỗ nào cứu được.
- **8 cặp S16↔S25:** ở **cuối** (hoặc đầu) một đoạn chép. Có match được tính ở một phía, phía kia không có, hoặc chỉ có match khuôn mẫu khác.

Biến thể đo thêm bằng script eval (cài ở mục 7): **"kề đoạn"**. Match khuôn mẫu được tính khi, đi qua các match khuôn mẫu liền nhau (mỗi bước ≤ 2 câu), gặp một match được tính cùng nguồn ở **một** phía bất kỳ. Kết quả: cứu 10/14 `chep` (còn 4, đều đứng một mình hoặc ở cạnh), nhưng đưa lại 12 cặp `khuon` (luật "kẹp" hiện tại: 1).

## 6. Không đưa vào engine

- **(a) hạ ngưỡng `sentence_df`:** ở kho 25 mẫu gần như vô tác dụng (`≥ 3` bỏ 5 cặp `khuon`, báo oan không đổi). Hạ xuống 2 thì bỏ 48 cặp `chep`.
- **Lọc theo số tài liệu khớp:** cụm S10/S20/S21 chép chung một đoạn, nên `df khớp ≥ 2` bỏ 99 cặp `chep` (mất 34% từ chép). Ở kho thật, nhiều bài chép chung một nguồn là ca cần bắt nhất.

## 7. Lấp lỗ "kề đoạn" (2026-12-07): **không đạt, giữ "kẹp"**

`gap_fill` thành chế độ chọn được (`off` / `sandwich` / `adjacent`; `true` / `false` cũ đọc thành `sandwich` / `off`). `adjacent`: từ match khuôn mẫu, đi xuyên các match khuôn mẫu liền nhau trong chuỗi (bước ≤ 2 câu, cùng nguồn); match **được tính** đầu tiên gặp ở một phía bất kỳ phải nằm trong khối ≥ `gap_fill_min_counted` match được tính liền nhau. `make cross-check` (cột engine) và `make eval-plag` 5 seed, cấu hình đặt qua `PLAGCHECK_BOILERPLATE__GAP_FILL` / `__GAP_FILL_MIN_COUNTED`:

| Cấu hình | `chep` bỏ | `khuon` bỏ | Báo oan so chéo (tc 10) | Trộn nguồn TB / thấp nhất | Nguyên văn TB | Báo oan câu gốc (tc 9) |
|---|---|---|---|---|---|---|
| không lọc | 0 | 0 | 0,75% | 92,9% / 89,5% | 99,6% | 2,1–4,2% |
| lọc, không lấp lỗ (`off`) | 14 | 299 | 0,10% | 92,4% / 89,5% | 99,2% | 0,0–1,4% |
| **lấp lỗ "kẹp" (`sandwich`, mặc định)** | **11** | 298 | **0,10%** | **92,4% / 89,5%** | 99,2% | **0,0–1,4%** |
| "kề đoạn" (`adjacent`, khối ≥ 1) | 4 | 287 | 0,18% | 92,9% / 89,5% | 99,6% | 0,0–**2,0%** |
| "kề đoạn" khối ≥ 2 (`adjacent`, `gap_fill_min_counted=2`) | 4 | 297 | 0,10% | 92,4% / 89,5% | 99,6% | 0,0–**1,6%** |

Điều kiện để đổi mặc định: `chep` bỏ ≤ 5, báo oan so chéo ≤ 0,25%, báo oan câu gốc seed tệ nhất ≤ 1,4%, trộn nguồn không thấp hơn "kẹp".

- **"kề đoạn" khối ≥ 1:** đạt `chep` (4) và so chéo (0,18%), **trượt** câu gốc: seed 20261207 2,0% (10/497; "kẹp" 7/497). Cuối chuỗi khuôn mẫu chỉ cần chạm một match được tính là đủ, nên cả đoạn use-case khuôn mẫu sau một câu trùng lẻ cũng bị tính.
- **Xem 12 cặp `khuon` lọt vào (bước 4):** 11/12 chỉ kề **một** match lẻ được tính (khối dài 1); cả 7 cặp `chep` được cứu đều kề khối ≥ 2. Vì vậy thử điều kiện "khối ≥ 2".
- **"kề đoạn" khối ≥ 2:** so chéo như "kẹp" (0,10%, chỉ thêm 1 cặp `khuon` bị tính), vẫn cứu 7 `chep` (còn 4), nhưng câu gốc seed 20261207 **1,6%** (8/497): thêm **đúng 1** câu `khuon` so với "kẹp". Trượt ngưỡng 1,4%.
- **Kết luận: giữ `sandwich`.** 11 cặp `chep` sót là câu ngắn (bước use-case, tiêu đề) đứng một mình (3 cặp S09↔S17) hoặc ở rìa đoạn chép (8 cặp S16↔S25). Đoạn chép đó vẫn bị phát hiện qua các câu dài: từ `chep` giữ 97,6%, 0 cặp mẫu chép biến mất, nên điểm tổng gần như không đổi.
- Chế độ `adjacent` và `gap_fill_min_counted` (TẠM = 1) ở lại trong config để chỉnh lại khi có kho thật (M7). Mặc định không đổi nên `PIPELINE_VERSION` giữ m2.9; `make eval-plag` với mặc định cho file kết quả giống hệt lần đo m2.9.

## 8. Chủ dự án duyệt (2026-12-07): mặc định `adjacent`, khối ≥ 2

Mục 7 giữ "kẹp" theo luật dừng. Chủ dự án đổi: mặc định `gap_fill = adjacent`, `gap_fill_min_counted = 2`, chấp nhận 1 câu `khuon` báo oan thêm để cứu 7 cặp `chep`. `PIPELINE_VERSION` m2.10. Đo lại với mặc định (`make plag-set`, `make eval-plag`, `make cross-check`), số giống hệt dòng "kề đoạn khối ≥ 2" ở mục 7:

| Mặc định m2.10 | `chep` bỏ | `khuon` bỏ | Báo oan so chéo (tc 10) | Trộn nguồn TB / thấp nhất | Nguyên văn TB | Báo oan câu gốc (tc 9) |
|---|---|---|---|---|---|---|
| `adjacent`, khối ≥ 2 | 4 | 297 | 0,10% | 92,4% / 89,5% | 99,6% | 0,0–1,6% (seed 20261207: 8/497) |

Tiêu chí 9 (≤ 1%, TẠM) trượt ở seed 20261207 (8/497 = 1,6%) và sát ngưỡng ở 20261209 (5/497 = 1,006%); hai seed còn lại ≤ 0,9%. Luật "kẹp" cũng đã trượt ở 20261207 (1,4%). Để chỉnh lại ở M7 khi có PDF thật (PLAN M7).
