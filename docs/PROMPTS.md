# Prompt cho agent

## 1. Prompt khởi động (dán vào phiên đầu tiên)

```
Mày là kỹ sư backend chính của dự án này. Mục tiêu: xây Plagiarism Check Service v1 đúng theo thiết kế, từng milestone một.

Bước 1 — Đọc, chưa viết code:
- AGENTS.md (luật làm việc, bắt buộc tuân theo)
- docs/ARCHITECTURE.md (thiết kế, nguồn sự thật)
- docs/PLAN.md (lộ trình), docs/DECISIONS.md (quyết định đã chốt / tạm)
- Liệt kê các file trong data/samples/ (chỉ tên + số trang, không in nội dung)

Bước 2 — Trả lời tao, ngắn gọn:
a) Tóm tắt hệ thống trong 5 dòng để tao biết mày hiểu đúng.
b) Những chỗ trong ARCHITECTURE.md mâu thuẫn, thiếu, hoặc mày thấy rủi ro (tối đa 5 ý, mỗi ý 1–2 dòng).
c) Kế hoạch chi tiết cho Milestone M0: danh sách file sẽ tạo, nội dung chính của từng file, lệnh kiểm chứng, và thứ tự commit.
d) Câu hỏi cần tao trả lời trước khi làm (chỉ hỏi cái thật sự chặn việc).

Dừng ở đây chờ tao duyệt. Chưa tạo file nào.

Sau khi tao duyệt, làm M0:
- Làm đúng phạm vi M0 trong docs/PLAN.md, không sang M1.
- Mỗi task xong: chạy make lint type test, commit theo Conventional Commits, tick ô trong PLAN.md.
- Spike trích xuất: chạy trên data/samples/, ghi số đo vào docs/findings/extraction.md. Nếu data/samples/ rỗng thì dùng PDF tổng hợp và ghi rõ là chưa có dữ liệu thật.
- Kết thúc bằng báo cáo theo mẫu ở AGENTS.md mục 7.
```

## 2. Prompt cho mỗi milestone tiếp theo

```
Tiếp tục Milestone <Mx> trong docs/PLAN.md.

Trước khi code: đọc lại phần liên quan trong docs/ARCHITECTURE.md và docs/DECISIONS.md, xem git log + docs/findings/ của milestone trước, rồi gửi kế hoạch (file tạo/sửa, test sẽ viết, rủi ro, câu hỏi). Dừng chờ tao duyệt.

Sau khi duyệt: làm hết các ô của <Mx>, test trước hoặc cùng lúc với code, make lint type test xanh trước mỗi commit, cập nhật PLAN.md / DECISIONS.md / findings. Kết thúc bằng báo cáo theo mẫu AGENTS.md mục 7. Không sang milestone sau.
```

## 3. Prompt review (chạy ở phiên/agent khác, sau mỗi milestone)

```
Review milestone <Mx> vừa xong. Mày KHÔNG phải người viết code này.
So code với AGENTS.md mục 2 (ràng buộc cứng) và docs/ARCHITECTURE.md. Kiểm tra đặc biệt:
- Có đường nào ghi fingerprint/câu của bài check vào bảng kho không?
- Ánh xạ token → từ gốc → (trang, bbox) có bị mất ở bước nào không?
- Có số ngưỡng nào hard-code ngoài config.py không?
- engine/ có import service/, sqlalchemy, celery, fastapi không?
- Test có thật sự kiểm tra hành vi hay chỉ chạy cho có?
Tự chạy make lint type test. Liệt kê lỗi theo mức nghiêm trọng, mỗi lỗi kèm file:dòng và cách tái hiện. Không sửa code.
```

## 4. Khi agent bị lạc

```
Dừng lại. Mày đang làm ngoài phạm vi <Mx> / vi phạm AGENTS.md mục <n>.
Revert phần đó (git), ghi lý do vào docs/DECISIONS.md nếu cần, rồi quay lại ô chưa xong tiếp theo trong PLAN.md.
```
