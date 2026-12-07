# Nhận diện code theo nội dung (M2 task 11)

Ngày chạy: 2026-12-04, Docker image, `PIPELINE_VERSION` m2.6. Lệnh: `make test-docker`, `make code-diff` (`eval/code_diff.py`), `make zone-ranges`, `make gate-check`.

## 1. Luật

Chi tiết ở docstring của `engine/zones.py`, quy tắc 5. Tham số ở `Settings.zones` (TẠM).

- Chạy trên cả hai đường (M2-Q5). Trên pdfplumber, một dòng là `code` khi luật font **hoặc** luật nội dung bắt được.
- Một dòng là `code` theo nội dung khi có ≥ 3 tín hiệu:
  1. kết thúc bằng `;` `{` `}`;
  2. ≥ 8% ký tự thuộc `{}()[];=<>`;
  3. từ đầu dòng là từ khóa code (danh sách trong `zones.CODE_KEYWORDS`, phân biệt hoa thường; SQL viết hoa);
  4. từ thứ hai cũng là từ khóa (`public class`, `private readonly`);
  5. có định danh kiểu code: `readerId`, `_context`, `b.Title`, `Find(`, `$x`, `@p`. PascalCase như `JavaScript` không tính;
  6. không có từ tiếng Việt nào (từ có dấu hoặc `đ`);
  7. thụt lề so với mép trái thường gặp của trang, ≥ 3% bề rộng trang.
- **Chặn:** dòng có hơn 20% số từ là tiếng Việt không bao giờ thành `code`, kể cả qua bước làm mượt.
- **Làm mượt:** dòng kẹp giữa hai dòng `code` (bỏ qua header/footer) là `code`.
- Luật chỉ gắn nhãn cho dòng chưa có nhãn. Mục lục, danh mục hình, tài liệu tham khảo, phụ lục và header/footer giữ nguyên; trên 25 mẫu, không dòng nào đổi từ các vùng đó.
- `code_detection`:
  - `font` cho pdfplumber (luật font và luật nội dung);
  - `content` cho pdftotext (chỉ luật nội dung);
  - `off` khi tắt `code_content_rule`.

## 2. Fixture (so với nguyên truth, tiêu chí của PLAN)

| Fixture | pdfplumber | pdftotext (trước → sau) |
|---|---|---|
| `code_heavy` | 100% (45/45) | **46,7% → 100%** (45/45) |
| 8 fixture có chữ còn lại | 100% mỗi fixture | 100% mỗi fixture (`word_style` trước đó 95,5%) |

- Dòng mục lục không thành `body` hay `code`: đạt (test fixture và test đơn vị).
- `english` (85% tiếng Anh): 100% trên cả hai đường. Văn xuôi tiếng Anh chỉ có tín hiệu "không có từ tiếng Việt".

## 3. Mẫu thật: dòng đổi vùng khi bật luật (`make code-diff`)

- So với vùng đã duyệt (cùng bản trích xuất, luật nội dung tắt), chỉ có chuyển `body` → `code`.
- Không dòng nào chuyển sang `code` từ vùng khác.

| ID | Dòng body trước | body → code | % body | Trang | Điều kiện dừng |
|---|---|---|---|---|---|
| S02 | 347 | 23 | 6,63% | 7, 9, 20–24 | **vượt 5%** |
| S16 | 1.019 | 48 | 4,71% | 46–47 | - |
| S20 | 3.603 | 1.565 | 43,44% | 12–13, 16–18, 21–52, 54–118 | **vượt 5%** |
| S30 (pdftotext) | 1.596 | 80 | 5,01% | 18, 24–29, 45 | **vượt 5%** |
| S31 | 1.882 | 35 | 1,86% | 41, 70–71, 73–75, 86 | - |
| S32 | 587 | 242 | 41,23% | 11, 25–39, 41–46 | **vượt 5%** |
| S33 | 719 | 2 | 0,28% | 32, 35 | - |
| 18 mẫu còn lại | | 0–26 mỗi mẫu | ≤ 3,3% | | - |

Bảng đầy đủ: `eval/out/code_diff.md` (chỉ số đếm).

### 3.1. Dòng bị đổi là gì

Người làm đọc mẫu ngẫu nhiên 12 dòng mỗi mẫu, chỉ trên máy, không chép chữ vào đây:

| Nhóm | Mẫu | Nhận xét |
|---|---|---|
| Code thật | S20 (PHP / HTML / SQL), S32 (số dòng của listing LaTeX, dấu ngoặc) | Đúng mục đích. S32: luật font đã bắt 499 dòng; luật nội dung thêm số dòng và dòng chỉ có ngoặc |
| Bảng mô tả CSDL | S02, S09, S10, S30 (cột `Nvarchar(50)`, `int (11) Not Null`), S16 (lược đồ quan hệ `TÊN(KHÓA, …)`) | Không phải code, nhưng cũng không phải văn xuôi. Sẽ không được so trùng |
| Công thức, chữ vỡ trong hình | S31 (`cos(a, b) =`), S21 | Không ảnh hưởng so trùng |

- Lần chạy đầu, bước làm mượt kéo cả tiêu đề tiếng Việt (S16) và ô bảng tiếng Việt (S30) vào `code`. Đã sửa bằng điều kiện chặn tiếng Việt ở bước làm mượt. Sau sửa: S16 67 → 48 dòng (dưới 5%), S30 90 → 80 dòng.

### 3.2. S30 (pdftotext, chủ dự án xem bằng mắt)

- 80 dòng đổi `body` → `code`, trang 18, 24–29, 45.
- Theo mẫu đã đọc, đây là các bảng mô tả CSDL (`varchar(255)`, `tinyint(1)`, tên cột `snake_case`).

## 4. Ảnh hưởng tới so trùng

- So chéo m2.6: 592 cặp câu (m2.5: 589).
- S20 (so chéo, m2.4 → m2.6): số từ được so giảm từ 7.906 xuống 5.278, vì code không được so; `word_coverage` 8,27% → 14,78%. Phần trùng của S20 nằm ở văn xuôi, mẫu số nhỏ đi.
- Nhãn so chéo: cả 353 dòng vẫn tìm lại được câu. Header của file nhãn đổi sang m2.6.
- Bộ tổng hợp sinh lại ở m2.6:
  - 1 câu gốc 1 token (`(Presentation);`) thành `code`, nên round-trip chỉ còn kiểm câu ≥ 8 token (DECISIONS).
  - Số đo:

    | Kiểu | Recall | Precision |
    |---|---|---|
    | chép nguyên đoạn | 100% | 82,0% |
    | sửa vài từ | 100% | 100% |
    | trộn nguồn | 89,5% | 100% |
    | viết lại ý | 48,9% | |

  - Báo oan câu gốc: 18/462 = 3,9%, đều là `khuon`.
- Recall trộn nguồn dao động 89,5–95,7% giữa các lần sinh bộ (m2.4, m2.5, m2.6), vì mỗi câu sót ≈ 2 điểm. Câu sót chủ yếu là câu đã sửa 11–22% trong đoạn đã đảo thứ tự: không fingerprint, không neo.

## 5. Gate-check, zone-ranges

- `make gate-check`: exit 0.
- `make zone-ranges`: chạy xong. Số câu (mọi vùng): S20 659 → 1.290, S32 1.073 → 870. Câu tăng ở S20 vì mỗi lần đổi vùng giữa `body` và `code` là một lần ngắt câu. Câu vùng `code` không được so trùng.

## 6. Sau khi chủ dự án duyệt (2026-12-07)

Lệnh: `make code-diff`, `make cross-check`, `make test-docker`. `PIPELINE_VERSION` vẫn m2.6.

### 6.1. Chặn văn xuôi tiếng Việt

- Luật: dòng ≥ 8 token chữ mà cổng bước 5 cho qua ở nhánh `vi` (ngưỡng của cổng) không bao giờ là `code`. Áp cho luật font, luật nội dung và bước làm mượt.
- Test: dòng văn xuôi trong bảng đặt font monospace → `body`; ô văn xuôi ít dấu (2/15 từ có dấu, lọt chặn 20% từ tiếng Việt) kẹp giữa hai dòng code → `body` (tắt chặn thì thành `code`); dòng cột CSDL (`book_id int(11) Not Null`) vẫn `code`.
- 25 mẫu: **không dòng nào đổi vùng** so với m2.6. Cột "Văn xuôi → code" của `eval/out/code_diff.md` bằng 0 ở mọi mẫu. S32 vẫn 499 dòng `code` theo font.
- 9 fixture: vẫn 100% so với nguyên truth ở cả hai đường (`code_heavy` 45/45).

### 6.2. `make code-diff`

- Exit 0. Mẫu có `body` → `code` > 5% đều nằm trong danh sách đã duyệt: S02 (6,63%), S20 (43,44%), S30 (5,01%), S32 (41,23%).
- Mẫu ngoài danh sách cao nhất: S16 4,71%.

### 6.3. `excluded_ratio`

Token của vùng không được so / mọi token của tài liệu (bảng đầy đủ: `eval/out/cross_check.md`). Cờ `high_exclusion` khi tổng > 40% (TẠM).

| Mẫu | Tổng | Vùng lớn nhất | Cờ |
|---|---|---|---|
| S30 | 40,28% | `appendix` 32,23% | `high_exclusion` |
| S32 | 40,13% | `code` 29,66% | `high_exclusion` |
| S20 | 30,61% | `code` 26,23% | - |
| S03 | 30,30% | `cover` 14,18% | - |
| S13 | 29,01% | `header_footer` 12,57% | - |
| 20 mẫu còn lại | 2,51–27,54% | | - |

- Hai mẫu bị cờ đều sát ngưỡng (40,1–40,3%). Ngưỡng 40% phân tách kém trên bộ này: đổi thành 45% thì không mẫu nào bị cờ.
- Câu ngắn (< 8 token) và câu `common` không tính vào tỷ lệ này; chúng vẫn ở `excluded`.
