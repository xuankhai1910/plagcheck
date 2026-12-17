# Chạy thử service cho bên .NET (M4 T1)

Hướng dẫn gọi thử API thật trên máy dev, thay cho API giả đã bỏ (PLAN M4-Q4). Contract: [`openapi-v0.json`](openapi-v0.json) (`0.2.4`), giải thích ở [`API-v0.md`](API-v0.md).

Đã chạy được ở T1: nộp bài, nhận webhook `check.completed` có chữ ký, tải `report.pdf` / `highlight.pdf`. Chưa có: `GET /v1/checks/{id}` và `/result` (T4), lỗi upload chi tiết (T2), retry webhook (T6), dọn theo TTL (T7). `/v1/documents*` trả `501` tới M3.

## 1. Khởi động

Cần Docker (Docker Desktop trên Windows), GNU make và `uv` (xem DECISIONS 2026-12-03).

```sh
cp .env.example .env      # sửa CORPUS_HOST_DIR nếu cần
# Một lần, nếu đã chạy make up trước T1 (2026-12-09): volume storage cũ thuộc root, user app của
# image không ghi được. Xóa để Docker tạo lại đúng quyền (mất file kết quả cũ, không mất DB):
#   docker compose down && docker volume rm plagcheck_storage
make up                   # build image, postgres + redis, migrate, api + worker + worker-io + beat
curl http://localhost:8000/v1/health
# {"status":"ok","api_version":"0.2.4","pipeline_version":"m2.11"}
```

Kho so sánh (tới M3) là các file PDF trong thư mục `CORPUS_HOST_DIR` (mặc định `./storage/corpus`), mount chỉ đọc vào worker. Worker index kho **một lần khi khởi động** (lần đầu có thể mất vài phút; có cache). Thêm / bớt PDF thì khởi động lại worker: `docker compose restart worker`. Kho rỗng (ví dụ `CORPUS_HOST_DIR` trỏ sai): ở `dev` worker chỉ cảnh báo `corpus_empty` trong log và mọi bài ra ~0 %; với `PLAGCHECK_INFRA__ENVIRONMENT=production` worker dừng ngay khi khởi động.

## 2. Tạo API client

```sh
docker compose exec api python -m plagcheck.cli add-client dotnet \
  --webhook-url http://host.docker.internal:5000/webhooks/plagcheck
# client_id: 1
# api_key: <in một lần, chỉ lưu hash>
# webhook_secret: <in một lần, dùng để kiểm chữ ký>
```

`host.docker.internal` là máy host nhìn từ container (Docker Desktop). Truyền `--api-key` / `--webhook-secret` nếu muốn tự đặt giá trị.

## 3. Nộp bài

```sh
curl -X POST http://localhost:8000/v1/checks \
  -H "X-API-Key: $API_KEY" \
  -F "request_id=dotnet-req-123" \
  -F "title=Xây dựng hệ thống quản lý thư viện" \
  -F "author_name=Nguyễn Văn A" \
  -F "sources=thesis" -F "sources=paper" \
  -F "file=@bai-nop.pdf;type=application/pdf"
# 202 {"check_id":"chk_01J…","request_id":"dotnet-req-123","status":"queued"}
```

- Gửi lại cùng `request_id`, cùng file và cùng tham số → `200` cùng `check_id`. Khác file hoặc khác tham số → `409 REQUEST_ID_CONFLICT` (D1; `file_name` không được so).
- Một `request_id` gắn với **một** check mãi mãi (cả sau `RESULT_TTL`). Check đã `failed` (ví dụ `INTERNAL`): gửi lại cùng `request_id` chỉ nhận `200` với `status: "failed"`, không chạy lại. Muốn thử lại thì dùng `request_id` mới (ví dụ thêm hậu tố `-retry1`). Sau `RESULT_TTL` cũng vậy: muốn có file mới thì nộp với `request_id` mới.
- Thiếu / sai key → `401 UNAUTHORIZED`. Không phải PDF → `415 NOT_PDF`. Mã nguồn lạ trong `sources` → `400 UNKNOWN_SOURCE`.
- Lỗi luôn có dạng `{"error_code", "message", "error_detail"}`.

## 4. Nhận webhook

Bài lỗi (không có lớp chữ, chữ không đọc được, PDF hỏng `CORRUPT_PDF`, lỗi nội bộ / worker chết giữa chừng `INTERNAL`) nhận `check.failed` có `error_code` + `error_detail`, không bao giờ treo ở trạng thái đang xử lý. RAM của worker giới hạn bằng `WORKER_MEM_LIMIT` (mặc định `4g` cho `WORKER_CONCURRENCY=2`). Webhook do service riêng `worker-io` gửi, nên không phải chờ các bài đang kiểm.

Khi xong, worker `POST` tới `webhook_url` body JSON `check.completed` (có `summary`, `files`, `expires_at`), header:

```
X-Timestamp: 1796810400
X-Signature: sha256=<hex HMAC-SHA256(webhook_secret, X-Timestamp + "." + body thô)>
```

Kiểm chữ ký trên **byte thô** của body (không parse rồi serialize lại), từ chối khi lệch giờ > 300 s, khử trùng theo `event_id`. Bộ dữ liệu thử: [`webhook-test-vector.json`](webhook-test-vector.json) (secret, timestamp, body, chữ ký đúng).

Ở T1 webhook chỉ gửi **một lần** (retry: T6). Không nhận được webhook thì hỏi trạng thái (mục 5).

## 5. Trạng thái và kết quả

```sh
curl -H "X-API-Key: $API_KEY" http://localhost:8000/v1/checks/$CHECK_ID
# 200 {"check_id":…,"status":"queued|extracting|matching|rendering|done|failed","summary":…,"files":…,"error_code":…,"error_detail":…}
curl -H "X-API-Key: $API_KEY" http://localhost:8000/v1/checks/$CHECK_ID/result
# 200 {"check_id":…,"summary":…,"excluded_words":…,"sources":[…],"passages":[…]}
curl -H "X-API-Key: $API_KEY" -o report.pdf    http://localhost:8000/v1/checks/$CHECK_ID/report.pdf
curl -H "X-API-Key: $API_KEY" -o highlight.pdf http://localhost:8000/v1/checks/$CHECK_ID/highlight.pdf
```

`GET /v1/checks/{id}`: `summary` chỉ có khi `done` và còn giữ sau hạn; `files` chỉ có khi `done` và chưa quá `expires_at` (gồm `report`, `highlight`, `result`). `/result`, `report.pdf`, `highlight.pdf`: `200`; `409 NOT_READY` (chưa xong) / `CHECK_FAILED`; `404` (id lạ hoặc của client khác); `410 EXPIRED` sau `expires_at` (mặc định 7 ngày). `/result` không có chữ của bài (D3): `passages[].number` là số `[n]` của `report.pdf` và của `highlight.pdf`; nguồn từ thứ 17 trở đi đều mang `number` 17 (dòng "Nguồn khác" của report), `grouped_as_other: true`, màu xám. `highlight.pdf` chứa toàn văn bài nộp: phía .NET cần phân quyền người tải.

## 6. Dừng

```sh
make down
```
