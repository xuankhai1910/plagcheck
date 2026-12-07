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

Cài theo quyết định của chủ dự án: `engine/boilerplate.py`, `Settings.boilerplate` (4 nhóm + `gap_fill`, mặc định bật; danh sách cụm từ trong config).

- **Đổi vị trí so với đề xuất:** use-case và cảm ơn **không** bị loại ở bước phân vùng. Nếu loại ở đó, câu không còn được so khớp nên luật lấp lỗ không có match để cứu (12/14 cặp `chep` bị mất là use-case). Thay vào đó mọi câu được **gắn nhãn khi lập chỉ mục** (lưu trong cache, danh sách cụm từ nằm trong khóa cache). Match trên câu khuôn mẫu vẫn được liệt kê nhưng không tính, như câu `common`. Mục lục và tiêu đề xét cả hai phía (bài và nguồn); use-case và cảm ơn chỉ xét câu bài, đúng luật đã đo.
- Lấp lỗ: match khuôn mẫu nằm giữa hai match **được tính** cùng nguồn, trong một chuỗi câu bài cách nhau ≤ 2 chỉ số (`align.merge_max_gap_sentences` = 1, trùng với luật nối đoạn để gắn nhãn).
- Engine cho đúng số của luật eval: cả hai cùng bỏ 14 `chep` / 299 `khuon`.

### 4 cấu hình

So chéo 25 mẫu (`make cross-check`, nhãn của chủ dự án) và 5 seed (`make eval-plag`, bộ sinh lại ở m2.9):

| Cấu hình | `chep` bỏ | `khuon` bỏ | Báo oan trung vị (tc 10) | Mọi trùng trung vị | Recall nguyên văn TB | Recall trộn nguồn TB / thấp nhất | Báo oan câu gốc theo seed (tc 9) |
|---|---|---|---|---|---|---|---|
| không lọc | 0 | 0 | 0,75% | 2,21% | 99,6% | 92,9% / 89,5% | 2,1–4,2% |
| lọc khuôn mẫu | 14 | 299 | 0,10% | 0,32% | 99,2% | 92,4% / 89,5% | 0,0–1,4% |
| **lọc + lấp lỗ** (mặc định) | **11** | 298 | 0,10% | 0,32% | 99,2% | 92,4% / 89,5% | 0,0–1,4% |
| (a) `df câu ≥ 3` | 0 | 5 | 0,75% | 2,13% | 99,6% | 92,9% / 89,5% | 2,1–4,2% |

- Recall sửa vài từ không đổi (TB 99,1%). Bộ lọc làm mất 1 câu nguyên văn (seed 20261209) và 1 câu trộn nguồn (seed 20261210); lấp lỗ không cứu được hai câu này.
- Báo oan trên câu gốc của bộ tổng hợp (tiêu chí 9) giảm mạnh, nhưng vẫn > 1% ở seed 20261207 (1,4%).

### 5. Lấp lỗ chỉ cứu 3/14: **điều kiện dừng kích hoạt** (còn 11 > 5)

11 cặp `chep` còn bị bỏ:

- **3 cặp S09↔S17:** match đứng một mình (một câu bước use-case đánh số, không có câu trùng nào quanh nó). Không luật lấp lỗ nào cứu được.
- **8 cặp S16↔S25:** ở **cuối** (hoặc đầu) một đoạn chép. Có match được tính ở một phía, phía kia không có, hoặc chỉ có match khuôn mẫu khác.

Biến thể đo thêm (chưa cài): **"kề đoạn"**. Match khuôn mẫu được tính khi, đi qua các match khuôn mẫu liền nhau (mỗi bước ≤ 2 câu), gặp một match được tính cùng nguồn ở **một** phía bất kỳ. Kết quả: cứu 10/14 `chep` (còn 4, đều đứng một mình hoặc ở cạnh), nhưng đưa lại 12 cặp `khuon` (luật "kẹp" hiện tại: 1).

## 6. Không đưa vào engine

- **(a) hạ ngưỡng `sentence_df`:** ở kho 25 mẫu gần như vô tác dụng (`≥ 3` bỏ 5 cặp `khuon`, báo oan không đổi). Hạ xuống 2 thì bỏ 48 cặp `chep`.
- **Lọc theo số tài liệu khớp:** cụm S10/S20/S21 chép chung một đoạn, nên `df khớp ≥ 2` bỏ 99 cặp `chep` (mất 34% từ chép). Ở kho thật, nhiều bài chép chung một nguồn là ca cần bắt nhất.
