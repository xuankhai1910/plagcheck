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
