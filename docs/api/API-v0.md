# API v0 (đã duyệt 2026-12-08)

Contract giữa service và app .NET. File máy đọc: [`openapi-v0.json`](openapi-v0.json) (OpenAPI 3.1, `info.version` = `0.1.0`), để phía .NET sinh client. M4 làm theo contract này (PLAN M4). Nguồn: ARCHITECTURE mục 3.1, 7, 8; định dạng `result.json` của demo (`docs/result-schema.md`).

Trạng thái: **đã duyệt** (chủ dự án, 2026-12-08): D1–D13 theo đề xuất ở mục 3. **`0.2.0` (2026-12-09)**: D1 sửa theo M4-Q1, `/v1/documents*` trả `501` tới M3 (changelog mục 4). **D5 (TTL), D7 (retry), D8 (chữ ký webhook) là TẠM, chờ bên .NET xác nhận.** Ở phía service, các giá trị này chỉ nằm trong `config.py` (`Settings.retention`, `Settings.webhook`): đổi giá trị chỉ cần sửa config. Contract vẫn ghi các giá trị này trong mô tả webhook, nên đổi giá trị thì phải tăng số cuối của version và thêm một dòng changelog (mục 4); một unit test ghim mô tả với giá trị mặc định của config để không lệch mà không ai biết.

## 1. Tóm tắt

| Endpoint | Việc | Theo ARCHITECTURE 8? |
|---|---|---|
| `POST /v1/checks` | nộp PDF (multipart) → `202 {check_id}` | có; thêm quy tắc idempotent, mã lỗi đồng bộ (D1, D2) |
| `GET /v1/checks/{check_id}` | trạng thái + `summary` + link file | có; thêm `expires_at`, `error_detail`, `pipeline_version` |
| `GET /v1/checks/{check_id}/result` | nguồn + đoạn trùng có `number` / `color` | **mới** (D3) |
| `GET /v1/checks/{check_id}/report.pdf`, `/highlight.pdf` | tải file | có; thêm `409` chưa xong, `410` hết hạn |
| `POST /v1/documents`, `GET` / `PATCH` / `DELETE /v1/documents/{external_id}` | quản lý kho | có |
| `GET /v1/health` | vận hành, không cần key | có |
| webhook `check.completed`, `check.failed`, `document.indexed`, `document.failed` | báo kết quả, ký HMAC | có; ghi rõ lịch retry (D7) |

Quy ước chung: xác thực `X-API-Key`; tỷ lệ là số thực 0–1 làm tròn 4 chữ số; trang đếm từ 1; thời gian RFC 3339 UTC; mã `chk_<ULID>`, `evt_<ULID>` như ví dụ ở ARCHITECTURE 8. Lỗi trả `{error_code, message, error_detail}`.

## 2. Các phần được yêu cầu soạn

### `error_detail` (trường tùy chọn, chỉ thêm)

Có ở `GET /v1/checks/{id}`, `GET /v1/documents/{id}`, event `*.failed`, và body lỗi đồng bộ. `null` khi không có gì thêm. Ba dạng, theo `error_code`:

| `error_code` | Dạng | Ví dụ |
|---|---|---|
| `SCANNED_PDF` | `{reason: image_pages \| no_text_layer, pages, scan_like_pages, pages_without_text}` | `{"reason": "no_text_layer", "pages": 88, "scan_like_pages": 0, "pages_without_text": 80}` |
| `UNREADABLE_TEXT` | `{reason: low_syllable_ratio \| glued_tokens \| not_vietnamese_or_english, branch: vi \| en (en = nhánh không phải tiếng Việt, không chỉ tiếng Anh), ratios: {valid, accented, function_words, glued}}` | `{"reason": "low_syllable_ratio", "branch": "vi", "ratios": {"valid": 0.41, …}}` |
| `TOO_LARGE` | `{reason: file_too_large \| too_many_pages, limit, actual}` | `{"reason": "too_many_pages", "limit": 400, "actual": 512}` |

Giá trị `reason` lấy đúng tên engine đang dùng (`quality.py`, `plumber.py`, cột `reason` của `result.json` demo). Không có văn bản của bài trong `error_detail`.

### `number` / `color`

Trong `GET /v1/checks/{id}/result` (D3):

- `sources[].number`: số thứ tự dòng trong bảng nguồn của report (1, 2, …; sắp theo số từ giảm dần rồi theo mã).
- `passages[].number`: đúng số `[n]` của report.pdf, annotation, số ở lề và bookmark của highlight.pdf. Sắp theo trang của từ được tô đầu tiên, rồi câu đầu, rồi nguồn. Đây là thứ tự report đang dùng (DECISIONS 2026-12-07), nên UI không phải tự suy như ở demo.
- `color`: `#rrggbb`. Nguồn thứ i (đếm từ 0) dùng `palette[i]` nếu i < 16, từ nguồn thứ 17 trở đi dùng chung `#bdbdbd` và có `grouped_as_other: true`. Đoạn mang màu của nguồn. Bảng màu như `docs/result-schema.md` mục 4.

### `RESULT_TTL`

- `expires_at` = `finished_at` + `RESULT_TTL`, mặc định 7 ngày (`PLAGCHECK_RETENTION__RESULT_TTL`, DECISIONS 2026-12-03 TẠM).
- Sau `expires_at`: `report.pdf`, `highlight.pdf`, `/result` trả `410 EXPIRED`; `files` = `null`. `GET /v1/checks/{id}` vẫn trả `summary` (cột số giữ lâu dài, ARCHITECTURE 8).
- File PDF bài nộp bị xóa ngay khi sinh xong kết quả, không chờ TTL.
- Webhook `check.completed` mang `expires_at`, để .NET biết hạn tải.

## 3. Điểm cần chủ dự án quyết

Mỗi điểm có đề xuất của agent. Điểm có dấu ⚠ là chỗ lệch hoặc thêm so với ARCHITECTURE 8.

Cột "Đề xuất" là quyết định đã duyệt. D5, D7, D8: TẠM, chờ bên .NET xác nhận.

| # | Câu hỏi | Đề xuất (đã duyệt 2026-12-08) |
|---|---|---|
| D1 | Gửi lại cùng `request_id` thì sao? | **Sửa ở `0.2.0` (M4-Q1, 2026-12-09):** `request_id` unique theo từng API client (`(client_id, request_id)`), hai client không đụng nhau. Cùng client, cùng file (sha256) **và** cùng tham số (`title`, `author_name`, `sources`, `exclude_external_ids`; **không** so `file_name`, từ `0.2.1`) → `200` trả lại check cũ, không tạo job mới. Khác file hoặc khác tham số → `409 REQUEST_ID_CONFLICT`. Không có hạn, kể cả sau `RESULT_TTL` (so bằng hash của tham số, không so bản rõ đã bị xóa). Bản `0.1.0`: unique toàn bảng, chỉ so file |
| D2 ⚠ | Lỗi nào trả ngay lúc nộp, lỗi nào trả sau? Thêm mã `NOT_PDF`? | Ngay lúc nộp (ARCHITECTURE 3.1): `413 TOO_LARGE`, `415 NOT_PDF` (**mã mới**, danh sách cũ không có), `422 ENCRYPTED_PDF`. Không tạo check. `SCANNED_PDF`, `UNREADABLE_TEXT`, `INTERNAL` do worker phát hiện → check `failed` + webhook `check.failed` |
| D3 ⚠ | Có thêm `GET /v1/checks/{id}/result` (JSON chi tiết, có `number` / `color`) không? Có chứa văn bản câu không? | Thêm, vì UI Angular cần bảng nguồn / danh sách đoạn mà không phải đọc PDF. **Không** có văn bản câu ở v0 (chỉ trang, chỉ số câu, sim): văn bản nằm trong report.pdf, nguồn `private` không bị lộ qua JSON. Xóa cùng file khi hết TTL |
| D4 | Dạng `error_detail` như mục 2 được không? | Như mục 2. `ratios` chỉ là thông tin chẩn đoán, có thể thêm khóa sau mà không tăng version lớn |
| D5 | `RESULT_TTL` 7 ngày, tính từ `finished_at`, đủ cho .NET tải file? | 7 ngày, `410` sau hạn. Cần phía .NET xác nhận (ARCHITECTURE 11 còn mở) |
| D6 | `sources[]` khi nộp nghĩa là gì? | Mã của bảng `sources` (`thesis`, `paper`, `textbook`); rỗng = so với tất cả. Mã lạ → `400 UNKNOWN_SOURCE`. **Tới M3 chưa lọc** (M4-Q2, 2026-12-09): mã được kiểm theo danh sách trong config, nhưng mọi mã đều so với toàn bộ kho, vì chưa có bảng `sources` |
| D7 | Lịch retry webhook, timeout | Timeout 10 s; retry sau 1 phút, 5 phút, 30 phút, 2 giờ, 6 giờ, 24 giờ rồi bỏ (ARCHITECTURE: "1m/5m/30m/2h…", 2 mốc cuối là đề xuất). Giao ít nhất một lần, .NET khử trùng theo `event_id` |
| D8 | Chữ ký: `X-Timestamp` dạng gì? | Unix giây (số nguyên); chữ ký = `sha256=` + hex HMAC-SHA256(secret, `X-Timestamp` + `.` + body thô). Lệch > 300 s thì .NET từ chối. M6 sẽ kèm bộ dữ liệu thử (secret, timestamp, body, chữ ký đúng) cho phía .NET |
| D9 | API giả có cần `/v1/documents` không? | API giả chỉ phục vụ 3 ca demo cho `/v1/checks*` và webhook; `/v1/documents*` trả `501` kèm `error_code: NOT_IMPLEMENTED` (chỉ ở API giả). **Thay ở `0.2.0`** (M4-Q4, 2026-12-09): bỏ API giả; API thật của M4 trả `501 NOT_IMPLEMENTED` ở `/v1/documents*` tới M3 (có trong contract) |
| D10 | Chính sách phiên bản (mục 4) | Như mục 4 |
| D11 ⚠ | Thêm vào `summary` / `Check`: `verbatim_coverage`, `near_verbatim_coverage`, `pipeline_version`, `file_name` khi nộp | Thêm (report đã tách nguyên văn / gần nguyên văn; `pipeline_version` để đối soát khi engine đổi). Đều là trường thêm, không đổi trường cũ |
| D12 | Nguồn `private` hiện ra sao trong JSON? | `source_ref` = nhãn mờ (`internal-12`), `display_name` = "Tài liệu nội bộ #12" (+ năm, khoa nếu cho phép), không trả `external_id` thật. Nguồn `public` trả `external_id` + tiêu đề. Cách đánh số `#12` chốt ở M5 |
| D13 | Mô tả trong `openapi-v0.json` viết tiếng Anh? | Tiếng Anh (là artifact máy đọc, như code; AGENTS 6), tài liệu này tiếng Việt |

## 4. Phiên bản và changelog

- Đường dẫn `/v1/...` là phiên bản lớn; chỉ đổi khi bỏ hoặc đổi nghĩa trường / endpoint sau khi .NET đã chạy thật.
- `info.version` theo semver, trả lại ở `GET /v1/health` (`api_version`) và trong mọi event (`api_version`).
  - Trước `1.0.0`: thay đổi phá tương thích tăng số giữa (`0.1.x` → `0.2.0`), thêm trường / endpoint tùy chọn tăng số cuối.
  - Từ `1.0.0` (khi .NET chạy production): semver chuẩn.
- **Mọi thay đổi contract** (kể cả mô tả có nghĩa) đều tăng version và thêm một dòng vào changelog dưới đây, cùng commit với file JSON. API giả và M4 kiểm bằng test rằng `openapi.json` sinh từ FastAPI khớp file này.

### Changelog

| Version | Ngày | Thay đổi |
|---|---|---|
| 0.2.4 | 2026-12-15 | Chỉ đổi mô tả (chủ dự án duyệt T5, 2026-12-15): `UnreadableTextDetail.branch` = `en` là nhánh **không phải tiếng Việt** của cổng chất lượng (chấm bằng từ chức năng tiếng Anh), không chỉ tài liệu tiếng Anh. Enum giữ nguyên `vi` / `en` |
| 0.2.3 | 2026-12-10 | Chủ dự án chốt các quyết định TẠM của T2 và chọn mức tăng `0.2.3`. (1) `400` của `POST /v1/checks`: một trường (trừ `sources` / `exclude_external_ids`) gửi hai lần → `400 VALIDATION_ERROR`, `fields` liệt kê mọi trường bị trùng (trước: lấy giá trị cuối); quá **64** part multipart (tính cả file, mỗi phần tử danh sách một part) → `400`, `fields: ["body"]`. (2) `TooLargeDetail.actual` ghi rõ: với `file_too_large` không phải kích thước chính xác (Content-Length của cả request, hoặc số byte đã nhận khi dừng); luôn lớn hơn `limit`. (3) Mã mới `CORRUPT_PDF` trong `ErrorCode`: file có `%PDF-` nhưng không đọc được, vẫn nhận `202`, worker báo qua `check.failed`, `error_detail` null. Lưu ý: (1) thu hẹp hành vi và (3) thêm giá trị enum trả về; client .NET nên chấp nhận mã lạ |
| 0.2.2 | 2026-12-09 | `400` của `POST /v1/checks` ghi thêm `UNKNOWN_SOURCE` (code đã trả từ T1; D6 đã ghi) và trường hợp body không phải multipart. Chỉ đổi mô tả |
| 0.2.1 | 2026-12-09 | Idempotent không so `file_name` (file đã có sha256; tên multipart dễ lệch giữa các client). Chỉ đổi mô tả `200` |
| 0.2.0 | 2026-12-09 | M4-Q1: idempotent theo `(client, request_id)`, cùng file **và** cùng tham số mới trả `200`; khác tham số → `409` (trước chỉ so file: thu hẹp hành vi nên tăng số giữa). `title`, `author_name`, `file_name` không giữ sau `RESULT_TTL`. `/v1/documents*` thêm `501 NOT_IMPLEMENTED` tới M3; `NOT_IMPLEMENTED` vào danh sách mã lỗi. `sources[]` ghi rõ chưa lọc tới M3. Mức tăng `0.2.0` do chủ dự án chọn |
| 0.1.0 | 2026-12-08 | Chủ dự án duyệt D1–D13 theo đề xuất; D5 (`RESULT_TTL` 7 ngày), D7 (timeout 10 s, retry 1m/5m/30m/2h/6h/24h), D8 (`X-Timestamp` unix giây, lệch ≤ 300 s) là TẠM, chờ bên .NET xác nhận. Không đổi schema so với bản nháp |
| 0.1.0-draft | 2026-12-08 | Bản nháp đầu: theo ARCHITECTURE 8, thêm `/result` (D3), `NOT_PDF` (D2), `error_detail` (D4), `number` / `color`, `expires_at` / `410`, `verbatim_coverage`, `near_verbatim_coverage`, `pipeline_version` (D11) |
