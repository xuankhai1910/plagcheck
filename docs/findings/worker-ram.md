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

Không đo: kho lớn hơn, bài dài, nhiều check song song.
