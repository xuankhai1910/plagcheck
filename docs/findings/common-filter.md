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
