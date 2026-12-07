# Tốc độ vòng làm việc (2026-12-07)

Máy dev Windows 11, 12 luồng CPU, Docker Desktop. Đo bằng thời gian tường của cả lệnh `make` (gồm `uv run`, `docker compose run`).
Một lần đo mỗi lệnh, cache ruff / mypy / chỉ mục mẫu nóng. Lệnh eval chạy trên 25 mẫu + fixture (+ 5 bộ tổng hợp).

## Trước / sau

| Lệnh | Trước (s) | Sau (s) | Ghi chú |
|---|---|---|---|
| `make lint` | 0,2 | 0,2 | cache ruff nóng |
| `make type` | 0,5 | 0,5 | cache mypy nóng |
| `make test` | 46,0 | **9,5** | bỏ `--cov`, `-n auto`. Tuần tự không coverage: 19,2 s, nên coverage tốn ~27 s, xdist tiết kiệm ~10 s |
| `make cov` (mới) | | 44,8 | = `make test` cũ, chỉ chạy cuối milestone |
| `make quick` (mới, cả `tests/unit`) | | 10,5 | lint + type + test `-x -q -n auto` |
| `make quick T=tests/unit/test_zones.py` | | **3,1** | 1 file: chạy tuần tự (xem dưới) |
| `make test-docker` | 33,7 | **15,5** | bỏ `--build` + `-n auto` |
| `make gate-check` | 84,3 | 84,9 | tính toán chiếm gần hết; không đổi |
| `make code-diff` | 87,7 | 84,6 | như trên |
| `make page-gate` | 107,4 | 103,6 | như trên |
| `make cross-check` | 8,0 | 4,1 | bỏ `--build` |
| `make eval-plag` (5 seed) | 30,6 | 28,3 | |
| `make eval-plag SEED=20261204` (mới) | | 9,0 | 1 seed |
| `make image` (build khi layer đã cache) | | 6,6 | chi phí mà `--build` trả **mỗi** lần chạy Docker |
| build lại image khi `uv.lock` đổi | | ~500 | một lần (lần này: thêm pytest-xdist); nằm trong lần `make test-docker` đầu tiên sau đổi |

## Nhận xét

- Chậm nhất là ba eval trên mẫu (`gate-check`, `code-diff`, `page-gate`: 85–107 s), do trích xuất lại toàn bộ PDF; bỏ `--build` không giúp gì đáng kể. Đây là lý do luật "chỉ chạy eval bị ảnh hưởng".
- Coverage tốn ~27 s trên 46 s của `make test` cũ.
- **pytest-xdist với 1 file chậm hơn:** `test_zones.py` tuần tự 2,4 s, `-n auto` 4,6 s (khởi động 12 worker, mỗi worker dựng lại fixture `synthetic_pdfs` của phiên). Vì vậy `make quick` chỉ bật `-n auto` khi `T` là thư mục; ép bằng `N=<số worker>`.
- Image dev chỉ build lại khi `Dockerfile` / `pyproject.toml` / `uv.lock` mới hơn stamp `storage/.dev-image.stamp` (git-ignored). Source đã mount sẵn (`.:/app`, cài editable), nên đổi code không cần build. Xóa image bằng tay thì chạy `make image`.
