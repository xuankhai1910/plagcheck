# Demo 2026-12-09: hướng dẫn nhanh

## Chạy

```
make demo
```

Cần Docker, `data/samples/` (25 mẫu) và bộ tổng hợp seed 20261204 (`make plag-set SEED=20261204` nếu chưa có). Chạy khoảng 20 giây, ra 3 thư mục trong `storage/demo/`, mỗi thư mục có:

- `report.pdf`: báo cáo (thông tin tài liệu, % trùng, bảng nguồn có màu, chi tiết từng đoạn trùng đặt cạnh câu nguồn);
- `highlight.pdf`: PDF gốc có tô màu theo nguồn, số `[n]` ở lề, bấm vào vùng tô để xem nguồn / trang / độ giống, bookmark "Đoạn trùng n";
- `result.json`: kết quả dạng máy đọc.

Kho của demo: 22 tài liệu (mẫu qua cổng chất lượng, trừ 3 mẫu để ngoài kho S15, S17, S25).

## Kiểm một file bất kỳ: `make check`

```
make check FILE=data/check/bai.pdf
make check FILE=S17          # mẫu có mã (eval/out/sample_ids.tsv): tên file không lên dòng lệnh
```

- So với **cùng kho 22 tài liệu** của `make demo`; file đem kiểm tra không vào kho.
- Ra 3 file (`report.pdf`, `highlight.pdf`, `result.json`) trong `storage/demo/live/<tên file không đuôi>/` (`FILE=S17` → `storage/demo/live/S17/`). Chạy lại thì ghi đè; lần chạy lỗi xóa kết quả cũ của thư mục đó.
- Thành công: in % trùng, mức, số đoạn, số tài liệu được so và đường dẫn 3 file.
- Lỗi (không thấy file, không phải PDF, PDF scan, chữ rác, có mật khẩu…): một dòng `LỖI <MÃ>: <thông báo>` trên stderr, mã thoát khác 0, không traceback. Bảng mã: `docs/result-schema.md` mục 3.
- Engine cần Docker (poppler, font Noto, WeasyPrint): `make check` tự chạy trong image `tools`, lần đầu tự build image.
- File phải nằm **trong repo** (container chỉ thấy thư mục repo), đường dẫn tương đối, tên file chỉ ký tự ASCII (make trên Windows làm hỏng tên có dấu). Nên đặt dưới `data/check/` (git-ignored như mọi PDF).
- Lệnh cũ in toàn văn từng cặp câu, so với mọi mẫu của một thư mục: `make check-local FILE=S20 CORPUS=data/samples`.

**Trên Windows** (PowerShell, trong thư mục repo, Docker Desktop đang chạy):

```
make check FILE=data/check/bai.pdf
```

Không có `make` thì gọi thẳng Docker (cũng là cách lấy mã thoát thật, vì make luôn trả 2 khi lỗi):

```
docker compose run --rm tools python -m eval.check_live data/check/bai.pdf
```

Dùng dấu `/` trong đường dẫn. Định dạng `result.json`, thư mục output, mã thoát, bảng màu: `docs/result-schema.md`.

## 3 ca

| Ca | Tài liệu | % trùng | Mức | Đoạn | Giải thích |
|---|---|---|---|---|---|
| (a) | P07: bài tổng hợp **trộn nguồn** | 32,6% | cao | 21 | Câu gốc của S15 xen với câu chép từ nhiều mẫu (2–3 mẫu mỗi đoạn, đảo thứ tự). Tìm ra 11 nguồn; vì câu bị đảo nên gần như mỗi câu chép là một đoạn |
| (b) | P01: bài tổng hợp **chép nguyên đoạn** | 29,6% | cao | 4 | 4 đoạn chép nguyên văn từ 4 mẫu, mỗi đoạn 3–8 câu liền nhau; mỗi đoạn ra đúng một đoạn trùng |
| (c) | S25: đồ án thật **ngoài kho** | 8,2% | trung bình | 39 | 86% phần trùng là chép thật từ S16, phần còn lại là khuôn mẫu lọt lưới, đang tiếp tục lọc. (Chép thật: đặc tả use case, chủ dự án đã gắn nhãn `chep`; khuôn mẫu: 1,1 điểm trong 8,2%. Chi tiết: `docs/findings/demo.md`) |

## Khôi phục bản demo

Bản demo đóng băng ngày 2026-12-08, các thành phần:

| Thành phần | Ở đâu |
|---|---|
| Code | tag `demo-2026-12-09` (commit `c5c7fe7`, đã push). Mục này nằm trên nhánh `post-demo`, không nằm trong tag |
| Docker image | `plagcheck:demo-2026-12-09` (ID `69d64371aced`, bản sao của `plagcheck:dev` lúc đóng băng). Không xóa, không build lại |
| Kết quả đã chạy | `demo-2026-12-09.zip`, **ngoài repo**: thư mục cha của repo (`C:\Users\xuank\Downloads\plagcheck-starter\demo-2026-12-09.zip`). Bên trong: `demo/` = `storage/demo/` lúc đóng băng (3 ca, ca live `S17`, 4 ảnh chụp) |
| Đầu vào git-ignored | `demo-2026-12-09-inputs.zip`, cạnh zip kết quả (`C:\Users\xuank\Downloads\plagcheck-starter\demo-2026-12-09-inputs.zip`, 235 628 571 byte), **sha256 `fb5391ddf9262e6557f6aba66f3217ca23e22957e2456c5845f6b2f840c54c95`**. Gồm `data/samples/` (33 PDF), `eval/datasets/plag/20261204/` (bộ tổng hợp, 16 file), `eval/out/sample_ids.tsv`; đường dẫn tương đối theo gốc repo. Có tên file thật của sinh viên: không gửi đi, không commit. Bộ `20261204` không bị ghi đè sau demo (bộ tổng hợp mới vào thư mục seed mới) |

**1. Lấy code của tag** (thư mục cạnh repo):

```
git worktree add ../plagcheck-demo demo-2026-12-09
```

**2. Đặt đầu vào vào worktree.** Dùng bản copy riêng, không symlink hay mount về repo chính, để sửa repo chính không ảnh hưởng bản demo. Kiểm sha256 của zip trước, rồi giải nén vào gốc worktree (PowerShell, từ thư mục cha của repo):

```
(Get-FileHash .\demo-2026-12-09-inputs.zip -Algorithm SHA256).Hash   # phải khớp sha256 ở bảng trên
Expand-Archive .\demo-2026-12-09-inputs.zip -DestinationPath .\plagcheck-demo
```

Dùng `Expand-Archive`, không dùng `tar -xf` của Windows: `tar` bỏ qua các file có tên tiếng Việt (đã thử 2026-12-08).

`../plagcheck-demo` đã được tạo và giải nén sẵn (2026-12-08); nếu còn thì bỏ qua bước 1–2.

**3. Chạy bằng image đã tag** (PowerShell, trong `../plagcheck-demo`; chỉ mount chính worktree):

```
docker run --rm -v "${PWD}:/app" -w /app plagcheck:demo-2026-12-09 python -m eval.demo
```

Phải ra đúng 3 số của bảng "3 ca": 32,6% / 21 đoạn, 29,6% / 4 đoạn, 8,2% / 39 đoạn. Kết quả ở `../plagcheck-demo/storage/demo/`. Không dùng `make demo` trong worktree mới: thiếu file stamp nên `make` sẽ build lại image `plagcheck:dev` từ source thay vì dùng image đã tag.

**4. Không chạy được gì cả:** giải nén `demo-2026-12-09.zip`, mở thẳng `report.pdf` / `highlight.pdf` của từng ca.

Kiểm tra ngày 2026-12-08: worktree sạch từ tag + đầu vào giải nén từ zip + image đã tag (lệnh ở bước 3, không mount gì từ repo chính) cho đúng 3 số trên. Nhánh `post-demo` có test hồi quy `tests/regression/test_demo_snapshot.py` (chạy bằng `make test-docker`) so 3 ca với `tests/regression/demo_snapshot.json`.

## Giới hạn hiện tại

- **Chữ bị tách "c ần" trong bài (a), (b)**: lỗi trích xuất có sẵn ở mẫu gốc S15, bộ sinh chép lại y nguyên; không phải lỗi highlight. Sửa sau demo (findings/demo.md mục 2).
- **Bài trộn nguồn dài**: câu bị đảo nên mỗi câu một đoạn (ca a: 21 đoạn).
- **Khuôn mẫu vẫn lọt một phần** (ca c: 1,1 điểm trong 8,2%); báo oan câu gốc của bộ tổng hợp 1,6% ở seed tệ nhất, chỉnh ở M7 với PDF thật.
- **Report chưa có**: phần từ bị loại (bìa, mục lục, câu ngắn…), danh sách câu phổ biến / khuôn mẫu đã bỏ qua, ẩn danh nguồn nội bộ, logo và mẫu của trường. Các mục đánh số 1–4 là tạm.
- **Cột nguồn** chỉ có câu trùng, chưa có ngữ cảnh xung quanh; từ trùng phía nguồn được tô gần đúng.
- **Trang xoay / lệch khung** chưa xử lý (chưa gặp ở 25 mẫu).
- **Màu**: 16 màu; nguồn thứ 17 trở đi gộp thành "Nguồn khác" (xám). In đen trắng thì các màu khó phân biệt, dựa vào số `[n]`.
- **Chỉ CLI**: chưa có API, kho Postgres, webhook; kho nằm trong RAM, dựng lại mỗi lần chạy (vài giây nhờ cache).
- Report và highlight có tên file của mẫu: chỉ là file kết quả trong `storage/` (không commit).
