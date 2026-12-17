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

## T5 (2026-12-10): tìm nguyên nhân trước, rồi mới giới hạn

### 1. Cách đo

`make worker-mem ARGS=…` (`eval/worker_mem.py`, image dev): tiến trình cha nạp kho 33 mẫu (25 qua cổng) như `worker_init`, rồi fork **một** tiến trình con (concurrency 1). Con chạy đúng đường của `run_check`: trích xuất → so khớp → `build` → `report.pdf` (WeasyPrint) → `highlight.pdf` (PyMuPDF), không có DB. Sau mỗi task con tự đọc RSS / PSS / phần riêng (`smaps_rollup`) và đỉnh RSS (`VmHWM`, chính là `ru_maxrss` mà Celery so). Đỉnh của từng pha đo bằng cách đặt lại `VmHWM` (`/proc/self/clear_refs`). Kết quả chỉ ghi mã mẫu, không có tên file: `eval/out/worker_mem_*.tsv`.

**Vì sao lần đo trước lên 1,6 GiB.** 19 mẫu nộp qua API đều **đã nằm trong kho**, nên mỗi bài khớp chính nó ~100 % và report rất dài. Chế độ `--self-match` tái hiện đúng tình huống này. Chế độ mặc định loại chính bài đó ra khỏi kho (bài thường).

| Chạy (MiB, con) | RSS đầu | RSS sau task (min–max) | Đỉnh RSS cả lượt |
|---|---|---|---|
| 33 mẫu khác nhau, bài thường | 177 | 178–279 | **278** |
| 20 mẫu khác nhau, tự khớp | 177 | 178–1 551 | **1 551** (S15: 237 trang, 177 đoạn) |
| S15 tự khớp × 6 | 164 | 1 527, 1 486, 1 569, 1 569, 1 569, 1 570 | 1 570 |

Đỉnh theo pha, S15 tự khớp, task 1: extract 190 → match 221 → build 221 → **report 1 519** → highlight 1 527. Gần như toàn bộ đỉnh nằm ở pha WeasyPrint dựng `report.pdf`.

**RAM tăng bậc thang, không tăng theo từng bài.** Lặp cùng một bài thì đứng ở ~1,57 GiB từ task 3 trở đi. Bài khác nhau thì RSS nhảy theo bài có report lớn nhất, sau đó giảm dần nhưng không về lại mức đầu (1 551 → 1 185 → 874 → 753 → 648).

### 2. Ba khả năng

- **(i) Cache theo tiến trình: không.** Xóa hết store của MuPDF (`TOOLS.store_shrink(100)`) giảm 0 MiB ở mọi task. Đo bằng bản nháp của script có gọi PyMuPDF, các bảng `*_trim.tsv` / `worker_mem_same_S15*.tsv` có thêm cột `rss_store_emptied`. Bản commit bỏ lệnh gọi đó: PyMuPDF chỉ được dùng trong `report/highlight_pdf.py` (AGENTS 2.7). PyMuPDF 1.28 không báo cỡ store (`store_size()` trả `None`). Cache trong thư viện C của WeasyPrint (pango / harfbuzz / fontconfig) không đo được từ Python; số ở (iii) cho thấy phần giữ lại không phải object Python.
- **(ii) Phân mảnh của glibc malloc: một phần.**
  - `MALLOC_ARENA_MAX=2` cho số **y hệt** mặc định: S15 × 4 ra 1 527 / 1 488 / 1 569 / 1 569, so với 1 527 / 1 486 / 1 569 / 1 569. Tiến trình con chạy check là đơn luồng, chỉ dùng arena chính, nên giới hạn số arena không có tác dụng. **Không đặt biến này.**
  - `malloc_trim(0)` sau task trả lại 116–318 MiB khi RSS cao (S15: 1 527 → 1 411; task sau S15: 1 185 → 867), tức 7–27 %. Phần còn lại allocator vẫn giữ.
- **(iii) Object không được giải phóng: không.** tracemalloc sau 3 lần S15: object Python còn sống **20 MiB**. Top 10 nơi cấp phát tăng giữa task 1 và task 3 cộng lại < 0,4 MiB; nơi tăng nhiều nhất là chính `tracemalloc.py`. Lúc đó RSS 3,4 GiB, nhưng do tracemalloc tự phình (mỗi cấp phát kèm traceback), không dùng số này.

**Kết luận.** Mỗi tiến trình con giữ lại đỉnh của bài có report lớn nhất mà nó đã chạy. Đỉnh sinh ra khi WeasyPrint dựng report nhiều đoạn, rồi được giữ vì bộ nhớ đã giải phóng không được trả về hệ điều hành. Không có rò rỉ theo từng bài, nên công cụ đúng là thay tiến trình con sau task có đỉnh vượt ngưỡng. `max_tasks_per_child` chỉ là chốt chặn phụ.

### 3. Giới hạn đặt (config, TẠM)

- `worker.max_memory_per_child_kib` = 1 048 576 (1 GiB đỉnh RSS). Con mới fork có đỉnh ~255 MiB (gồm kho dùng chung), bài thường < 300 MiB, report 237 trang tự khớp 1,5 GiB. Ngưỡng 1 GiB giữ con sau bài thường và thay con sau bài lớn. Celery chỉ so **sau** task.
- `worker.max_tasks_per_child` = 100. Không đo thấy RAM tăng theo từng bài; con số này chỉ giới hạn việc phần dùng chung copy-on-write mất dần (PSS của tiến trình chính 128 → 219 MiB sau 20 bài). Thay con tốn một lần fork, không nạp lại kho.
- `worker.check_time_limit_s` = 900. S15 tự khớp mất ~60 s.
- Compose: `mem_limit` = `memswap_limit` = `${WORKER_MEM_LIMIT:-4g}` cho concurrency 2. Cỡ ≈ 0,5 GiB + concurrency × 1,75 GiB: hai con cùng dựng report cỡ S15 là ~0,25 + 2 × 1,55 ≈ 3,4 GiB. Report 400 trang (giới hạn) tự khớp chưa đo, có thể vượt mức này; khi đó bị OOM-kill (mục 5).

### 4. Đo lại trên worker thật (20 check, concurrency 2, cùng kho, sau T5)

`make up` với `CORPUS_HOST_DIR=./data/samples`, kho nạp nguội 100 s. 20 check: S02–S20 + bài tổng hợp 3 trang, đều tự khớp như lần trước. Kết quả 18 `done`, 2 `failed SCANNED_PDF`, xong cả lô trong 140 s. Celery báo `max-tasks-per-child` 100, đúng như config.

| Tiến trình | Khởi động RSS / PSS | Sau 20 check RSS / PSS (đỉnh) | Rảnh thêm 60 s RSS / PSS |
|---|---|---|---|
| chính | 282 / 128 | 282 / 219 | 282 / 218 |
| con A (pid 55) | 258 / 151 | **đã bị thay** (vượt 1 GiB sau một task) | – |
| con A' (pid 303, con thay A) | – | 473 / 410 (480) | 473 / 410 |
| con B (pid 56) | 249 / 115 | 705 / 647 (851) | 705 / 646 |
| **container** (`docker stats`) | **393 MiB** | **1,25 GiB** | **1,23 GiB** |
| *lần đo 2026-12-09, chưa giới hạn* | *≈ 0,37 GiB* | *≈ 2,36 GiB* | *không đổi* |

- Mỗi con chạy ~25 task (check, webhook, sweep), dưới 100, nên con A bị thay là do giới hạn bộ nhớ. Con B có đỉnh 851 MiB < 1 GiB nên được giữ.
- **Sau 60 s rảnh không con nào được thay.** Celery chỉ xét `max_memory_per_child` khi một task kết thúc. Con B giữ 705 MiB tới task kế tiếp của nó; sweep chạy mỗi phút cũng là một task, nhưng đỉnh của B dưới ngưỡng.

### 5. OOM-kill giữa task

- **Bẫy swap.** Với `WORKER_MEM_LIMIT=1g` mà chưa đặt `memswap_limit`, Docker mặc định cho swap gấp đôi. S15 vẫn xong (`done`) nhưng mất **188 s** thay vì ~60 s, vì bị swap chứ không bị giết. Vì vậy compose đặt `memswap_limit` = `mem_limit`.
- **Sau khi tắt swap (thử tay, 1g).** Kernel giết tiến trình con bằng SIGKILL sau 18 s; Docker báo `OOMKilled=true` và một event `oom`. Tiến trình chính nhận `WorkerLostError ... signal 9`, log `check_aborted reason=worker_lost`, và check sang **`failed INTERNAL`** + `check.failed` ngay. Container vẫn chạy (0 lần restart), pool tạo con mới.
- **Test tự động.** `test_child_killed_mid_check_fails_internal_at_once` gửi `kill -9` vào con đang chạy check dài (~200 trang tổng hợp), cùng tín hiệu với OOM killer. Kiểm: `failed INTERNAL` trong < 30 s, upload bị xóa, worker vẫn chạy check tiếp theo.
- **Nếu kernel giết tiến trình chính** (cả container chết rồi restart): check đang chạy chỉ được sweeper đánh `failed` sau 900 + 300 s.

Không đo: report 400 trang tự khớp; concurrency > 2; kho lớn hơn 25 tài liệu (đo ở M7). Phương án giảm đỉnh tận gốc (report ít trang hơn khi rất nhiều đoạn, hoặc dựng report ngoài tiến trình con) là việc của M5 / M7, không làm ở T5.

### 6. Hard time limit thật (2026-12-15, chủ dự án yêu cầu)

Trước đây chỉ có unit test bắn `TimeLimitExceeded` giả. Thử tay trên stack `make test-int` (concurrency 2, kho tổng hợp), bài `storage/int/check/long.pdf` (~200 trang tổng hợp):

| Lần chạy | Kết quả |
|---|---|
| Bình thường (900 s) | `extracting` 2,6 s → `rendering` 8,5 s → `done` 78,2 s (tính từ lúc nộp) |
| `PLAGCHECK_WORKER__CHECK_TIME_LIMIT_S=5` (override compose riêng, chỉ `worker`) | `extracting` 2,2 s → **`failed INTERNAL`** 5,4 s; `finished_at − started_at` = 5,0 s; receiver nhận `check.failed` (chữ ký đúng) ở 5,8 s; upload đã xóa; không có thư mục kết quả; **1** sự kiện outbox |

- Log tiến trình chính: `check_aborted reason=time_limit` rồi `Hard time limit (5s) exceeded`; pool báo con `exited with 'signal 9 (SIGKILL)'` đúng một lần. Không có `WorkerLostError` thứ hai, và nếu có thì `abort_check` cũng không ghi lần hai (chuyển trạng thái có điều kiện).
- Celery bản đang khóa (5.7.0) bắn `task_failure` cho hard timeout ở tiến trình chính (`Request.on_timeout`), nên handler `_check_lost` chạy được. Chưa kiểm các bản khác: đổi bản Celery thì chạy lại test bên dưới.
- Bài ngắn nộp ngay sau đó: `done` sau 2,1 s. Pool đã thay con bị giết.

**Test tự động:** `test_check_over_the_hard_time_limit_fails_internal` (`tests/integration/test_failure_flow.py`). Gửi job với `time_limit=3` trong message (header `timelimit` của Celery thắng `time_limit` của task), nên không đổi cấu hình stack, không ảnh hưởng test khác. Kiểm: `failed INTERNAL` trong < 30 s (không phải sweeper, ngưỡng 20 phút), đúng một `check.failed`, upload và thư mục kết quả bị xóa, log `reason=time_limit`, check tiếp theo vẫn xong. Đột biến: handler bỏ qua `TimeLimitExceeded` → test đỏ (`check.failed: not within 30 s`).

### 7. `worker-io` (T6b, 2026-12-17)

Đo trong một lượt `make test-int` (75 test, ~10 phút; beat 3 s, poll outbox 1 s, concurrency 4, giới hạn con mặc định 1 GiB / 100 task). Lấy mẫu vài giây một lần bằng `docker stats` và cgroup (`memory.current`, `memory.peak`); kết nối đọc từ `pg_stat_activity`.

| | `worker-io` |
|---|---|
| Rảnh / ổn định (`memory.current`) | 445–475 MiB |
| Cao nhất theo `docker stats` | 525 MiB |
| Đỉnh cgroup (`memory.peak`) | **534 MiB** |
| PSS mỗi tiến trình (chính + 4 con) | 84–106 MiB |
| Kết nối Postgres cùng lúc | nhiều nhất 3 |

- Không nạp kho (log `corpus_not_needed`, không có `corpus_loaded`). Phần lớn RAM là code: mỗi tiến trình import cả service, gồm WeasyPrint và PyMuPDF qua `service/checks.py`.
- Sau ~10 phút RAM không tăng dần. Chưa đo chạy nhiều giờ, cũng chưa đo `delete_orphans` trên thư mục kết quả lớn.
- Healthcheck chạy thêm một tiến trình `celery inspect` mỗi 10 s trong cùng container, góp vào phần đỉnh.
- Giới hạn đặt: `1g`, gần gấp đôi đỉnh.
