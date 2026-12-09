# RAM của worker khi kho nằm trong RAM (M4-Q2, T1)

Đo 2026-12-09 trên máy dev (Windows 11 + Docker Desktop, WSL2), image runtime, `make up` với `CORPUS_HOST_DIR=./data/samples`, `WORKER_CONCURRENCY=2` (prefork). Số đọc từ `/proc/<pid>/status` (RSS) và `/proc/<pid>/smaps_rollup` (PSS: phần bộ nhớ dùng chung chia đều cho các tiến trình), cùng `docker stats`.

Kho: 33 PDF, 25 nạp được, 8 bị cổng chất lượng loại. Nạp nguội (chưa có cache chỉ mục) 96 s, một lần, trong tiến trình chính trước khi fork (`worker_init`).

| Thời điểm | Tiến trình | RSS (MiB) | PSS (MiB) |
|---|---|---|---|
| Sau khi nạp kho | chính | 282 | 123 |
| | con 1 | 255 | 140 |
| | con 2 | 255 | 113 |
| | **tổng container** (`docker stats`) | | **≈ 372** |
| Sau 1 check (bài tổng hợp 3 trang) | chính | 282 | 130 |
| | con đã chạy check | 289 | 187 |
| | con còn lại | 255 | 122 |

Đọc số:

- Hai tiến trình con dùng chung chỉ mục với tiến trình chính (copy-on-write): RSS mỗi con ~255 MiB nhưng PSS chỉ ~110–140 MiB. Cộng RSS (~800 MiB) sẽ đếm trùng; số đúng là tổng PSS, ~370 MiB cho kho 25 tài liệu với 2 tiến trình con.
- Phần riêng của mỗi con tăng khi chạy check (đọc PDF, căn câu, render): +~60 MiB PSS sau một bài nhỏ. Bài thật 80–100 trang sẽ cao hơn; đo lại ở benchmark M7.
- Copy-on-write của Python không bền: bộ đếm tham chiếu ghi vào các object dùng chung, nên phần chia sẻ giảm dần theo thời gian chạy. `max_tasks_per_child` (T8) thay tiến trình con định kỳ, lấy lại phần chia sẻ; vì kho nạp ở tiến trình chính, tiến trình con mới **không** nạp lại kho.
- Ước lượng thô theo số liệu này: RAM ≈ tiến trình chính (~cỡ chỉ mục) + concurrency × (~120 MiB + phần riêng của một check). Chưa đủ để ngoại suy tới kho 1k / 10k: chỉ mục trong RAM chỉ là cách tạm tới M3 (Postgres).

## Đo lại: cache nóng và sau ~20 check

Cùng máy, cùng kho, khởi động lại stack (`make up`), cache chỉ mục đã có.

- **Nạp kho khi cache nóng: 1,85 s** (`corpus_loaded documents=25 rejected=8 seconds=1.848`), so với 96 s khi nguội.
- Sau đó gửi 20 check liên tiếp: 19 PDF mẫu thật (luận văn dài, không ghi tên) + bài tổng hợp 3 trang. Kết quả 18 `done`, 2 `failed SCANNED_PDF`, xong cả lô trong 133 s.

| Thời điểm | Tiến trình | RSS (MiB) | PSS (MiB) |
|---|---|---|---|
| Ngay sau khởi động (cache nóng) | chính | 254 | 110 |
| | con 1 | 221 | 124 |
| | con 2 | 221 | 98 |
| Sau 20 check | chính | 254 | 195 |
| | con 1 | 745 | 683 |
| | con 2 | 1609 | 1548 |
| | **tổng container** (`docker stats`) | | **≈ 2,36 GiB** |
| Rảnh thêm 60 s | (không đổi, ±1 MiB) | | |

Đọc số:

- Mỗi tiến trình con **giữ lại** bộ nhớ sau check và không trả cho hệ điều hành khi rảnh: ~0,6 và ~1,4 GiB phần riêng sau ~10 bài dài mỗi con. Đây là đỉnh của bài lớn nhất cộng phân mảnh heap (Python/glibc ít trả bộ nhớ lại), chưa tách được rò rỉ thật hay chỉ là đỉnh giữ lại; cần đo thêm (cùng một bài lặp N lần) ở M7.
- PSS của tiến trình chính tăng 110 → 195 MiB: phần chia sẻ copy-on-write giảm khi con ghi vào trang dùng chung, đúng như dự đoán ở trên.
- Hệ quả vận hành: với concurrency 2, RAM container lên ~2,4 GiB sau 20 bài, gấp ~6 lần lúc khởi động. Cần giới hạn vòng đời tiến trình con: `worker_max_tasks_per_child` và/hoặc `worker_max_memory_per_child` của Celery (thay con khi vượt ngưỡng, con mới không nạp lại kho). Đề xuất đưa vào cùng sweeper (T5) thay vì đợi T8; ngưỡng đặt trong `config.py`.

Không đo: kho lớn hơn, nhiều check song song hơn 2, lặp cùng một bài để tách rò rỉ.
