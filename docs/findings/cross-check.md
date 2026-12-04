# So chéo 25 mẫu (`make cross-check`): task 8 của M2

Ngày chạy: 2026-12-04, Docker image (poppler 25.03), `PIPELINE_VERSION` m2.3 (sau khi sửa mục lục, mục 4).
Lệnh: `make cross-check`. Script: `eval/cross_check.py`.

Cách làm:
- Leave-one-out. Retriever giữ cả 25 mẫu qua cổng; mỗi mẫu được check với `exclude = {chính nó}`, tức bỏ nó khỏi ứng viên và khỏi DF, và so với 24 mẫu còn lại.
- 8 mẫu bị cổng từ chối: S01, S04, S19, S22, S23, S29 (`SCANNED_PDF`), S26 (`TOO_LARGE`), S28 (`UNREADABLE_TEXT`).
- Tham số mặc định của `config.py`: k = 5, w = 8, sim 0,70 / 0,90, câu ≥ 8 token, câu phổ biến khi `sentence_df` ≥ 5. Chỉ vùng `body` được so (`include_captions` tắt), nên mọi cặp câu đều thuộc `body`.
- Thời gian: dựng chỉ mục 97,6 s (không cache), 25 lần check 0,45 s.

Output:
- `eval/out/cross_check.md` chỉ có số. Các bảng dưới đây lấy từ file này.
- `eval/out/cross_check_pairs.md` có chữ (git-ignored): 501 cặp câu, mỗi cặp có trang, sim, nhãn, loại, `df câu`, `df khớp` và một ô "nhãn: ____" để chủ dự án điền.
- File này không trích câu nào của tài liệu.

## 1. Kết quả không lọc (engine hiện tại)

- 501 cặp câu: 203 nguyên văn, 298 gần nguyên văn. 6.179 từ trùng trên 25 mẫu.
- Bộ lọc hiện tại (`sentence_df` ≥ 5) **không gỡ câu nào**: với kho 24 tài liệu, không câu nào giống hệt ở ≥ 5 tài liệu. Câu có `df câu` cao nhất có mặt ở 3–4 tài liệu (5 cặp).
- Độ dài câu bài:

  | Token | 8–10 | 11–15 | 16–25 | > 25 |
  |---|---|---|---|---|
  | Cặp câu | 201 | 128 | 53 | 119 |

  Câu 8–10 token chiếm 40% số cặp.

`word_coverage` theo mẫu, không lọc: trung vị 2,12%, trung bình 4,84%. 13 mẫu > 2%, 8 mẫu > 5%.

## 2. Phân loại cặp câu

Loại được gán bằng luật trên chữ của câu, theo thứ tự ưu tiên dưới đây. Các luật này **chỉ nằm trong script đo, chưa vào engine**.

| Loại | Luật | Cặp câu |
|---|---|---|
| mục lục | câu bài hoặc câu nguồn có dấu chấm dẫn | 0 (20 trước khi sửa zones, mục 4) |
| cảm ơn / cam đoan | câu bài chứa "cảm ơn", "cám ơn" hoặc "cam đoan" | 5 |
| bước use-case | câu bài ≤ 25 token, bắt đầu bằng (số thứ tự +) Hệ thống / Admin / Người dùng / Khách hàng / Nhân viên / Tác nhân… + động từ của bước (hiển thị, kiểm tra, chọn, nhập, yêu cầu, lưu…) | 195 (gồm cả trường use-case ở dòng cuối) |
| tiêu đề | câu bài hoặc câu nguồn ≤ 20 token, đánh số / `Chương` / toàn chữ hoa, không có dấu kết câu | 90 |
| trường use-case | câu ≤ 25 token chứa "use case", "luồng sự kiện", "điều kiện trước/sau" (tính chung vào "bước use-case") | |
| câu thường | còn lại | 211 |

**Lưu ý:** các luật trên được chỉnh trên **chính 501 cặp này**. Vì vậy số "khuôn mẫu" ở mục 3 là số lạc quan cho tới khi chủ dự án gắn nhãn `cross_check_pairs.md`.

Người làm đọc trên máy các cặp còn lại sau khi lọc khuôn mẫu (211 cặp "câu thường"). Chúng tập trung ở vài cặp mẫu:

| Cặp mẫu | Cặp câu "câu thường" (hai chiều) | `df khớp` |
|---|---|---|
| S16 ↔ S25 | 46 | 1 |
| S10 ↔ S21 | 49 + 28 | 1 và 2 |
| S10 ↔ S20, S20 ↔ S21 | 26 + 26 | 2 (cùng đoạn có ở cả 3 bài) |
| S12 ↔ S21 | 12 | 1 |
| S02 ↔ S20 | 10 | 1 |
| khác (S03, S12, S13, S17, S18, S25, S27) | 14 | 1–2 |

- S16 ↔ S25 là cặp mới, mốc 1 chưa thấy vì không check S16/S25. Đây là các đoạn nhiều câu liên tiếp.
- Cụm S10 / S20 / S21 có cùng một đoạn giới thiệu công nghệ dài (đã ghi ở `check-local.md`). Chủ dự án cần gắn nhãn đoạn này là "trùng thật" hay "kiến thức phổ biến".

## 3. Số cho M2-Q4: các bộ lọc

- `df câu`: số tài liệu kho khác có câu giống hệt sau chuẩn hóa (đúng như `sentence_df` của engine).
- `df khớp`: số tài liệu kho khác có câu khớp với câu bài (sim ≥ 0,70). Số này không bị lệch khi tiêu đề dính vào đầu câu, hay khi câu khác 1–2 từ.
- Bộ lọc `≥ t` bỏ các câu đó khỏi tử số; mẫu số giữ nguyên, như `common` hiện tại.
- `khuôn mẫu` = bỏ cả 4 loại: mục lục, cảm ơn, use-case, tiêu đề.
- `Cặp mẫu > x%` = số cặp (bài, nguồn) có phần của nguồn đó > x%.

| Bộ lọc | Cặp câu | Từ trùng | Trung vị | Trung bình | Lớn nhất | Mẫu > 2% | Mẫu > 5% | Cặp mẫu > 2% | Cặp mẫu > 5% |
|---|---|---|---|---|---|---|---|---|---|
| không lọc | 501 | 6179 | 2,12% | 4,84% | 34,95% | 13 | 8 | 12 | 7 |
| df câu ≥ 5 (hiện tại) | 501 | 6179 | 2,12% | 4,84% | 34,95% | 13 | 8 | 12 | 7 |
| df câu ≥ 3 | 496 | 6163 | 2,05% | 4,84% | 34,95% | 13 | 8 | 12 | 7 |
| df câu ≥ 2 | 443 | 5437 | 1,98% | 4,22% | 27,23% | 12 | 8 | 11 | 6 |
| df khớp ≥ 5 | 496 | 6168 | 2,12% | 4,83% | 34,95% | 13 | 8 | 12 | 7 |
| df khớp ≥ 3 | 445 | 6028 | 1,72% | 4,75% | 34,95% | 11 | 7 | 12 | 7 |
| df khớp ≥ 2 | 267 | 4288 | 1,11% | 3,36% | 19,54% | 9 | 6 | 9 | 6 |
| mục lục + tiêu đề | 411 | 5670 | 1,27% | 4,48% | 34,69% | 12 | 7 | 11 | 7 |
| bước use-case | 306 | 5029 | 0,44% | 4,15% | 34,36% | 9 | 6 | 12 | 6 |
| cảm ơn / cam đoan | 496 | 6155 | 2,05% | 4,80% | 34,95% | 13 | 8 | 12 | 7 |
| khuôn mẫu (4 loại) | 211 | 4496 | 0,00% | 3,75% | 34,09% | 8 | 6 | 11 | 6 |
| khuôn mẫu + df khớp ≥ 5 | 211 | 4496 | 0,00% | 3,75% | 34,09% | 8 | 6 | 11 | 6 |
| khuôn mẫu + df khớp ≥ 3 | 211 | 4496 | 0,00% | 3,75% | 34,09% | 8 | 6 | 11 | 6 |
| khuôn mẫu + df khớp ≥ 2 | 129 | 3116 | 0,00% | 2,61% | 18,68% | 8 | 5 | 9 | 5 |

Theo từng mẫu:

| Mẫu | Từ hợp lệ | Không lọc | Khuôn mẫu | + df khớp ≥ 3 | + df khớp ≥ 2 | Nguồn > 1% (sau lọc khuôn mẫu) |
|---|---|---|---|---|---|---|
| S02 | 2.813 | 8,82% | 6,04% | 6,04% | 6,04% | S20 6,04% |
| S03 | 941 | 4,36% | 4,36% | 4,36% | 4,36% | S20 4,36% |
| S05 | 8.165 | 0,10% | 0,00% | 0,00% | 0,00% | - |
| S06 | 11.940 | 0,85% | 0,00% | 0,00% | 0,00% | - |
| S07 | 7.496 | 0,19% | 0,00% | 0,00% | 0,00% | - |
| S08 | 1.816 | 0,66% | 0,00% | 0,00% | 0,00% | - |
| S09 | 4.781 | 2,89% | 0,00% | 0,00% | 0,00% | - |
| S10 | 3.030 | 34,95% | 34,09% | 34,09% | 18,68% | S21 24,16%, S20 9,93% |
| S11 | 6.032 | 0,33% | 0,00% | 0,00% | 0,00% | - |
| S12 | 2.879 | 12,43% | 10,66% | 10,66% | 10,46% | S21 8,06%, S17 1,49% |
| S13 | 5.632 | 5,43% | 0,00% | 0,00% | 0,00% | - |
| S14 | 915 | 0,87% | 0,00% | 0,00% | 0,00% | - |
| S15 | 24.625 | 0,35% | 0,00% | 0,00% | 0,00% | - |
| S16 | 7.218 | 7,50% | 4,97% | 4,97% | 4,97% | S25 4,97% |
| S17 | 10.974 | 2,12% | 0,46% | 0,46% | 0,46% | - |
| S18 | 6.161 | 2,21% | 0,26% | 0,26% | 0,26% | - |
| S20 | 7.906 | 8,27% | 8,07% | 8,07% | 2,67% | S10 4,54%, S02 2,15% |
| S21 | 6.426 | 19,70% | 19,34% | 19,34% | 11,87% | S10 15,50%, S12 2,79%, S20 1,06% |
| S24 | 8.487 | 0,00% | 0,00% | 0,00% | 0,00% | - |
| S25 | 11.688 | 6,41% | 5,41% | 5,41% | 5,41% | S16 5,29% |
| S27 | 7.540 | 2,21% | 0,09% | 0,09% | 0,09% | - |
| S30 | 8.294 | 0,33% | 0,00% | 0,00% | 0,00% | - |
| S31 | 23.800 | 0,03% | 0,00% | 0,00% | 0,00% | - |
| S32 | 4.099 | 0,00% | 0,00% | 0,00% | 0,00% | - |
| S33 | 9.065 | 0,00% | 0,00% | 0,00% | 0,00% | - |

Ma trận đầy đủ theo cặp mẫu hầu hết là 0. Cột "Nguồn > 1%" liệt kê mọi cặp có phần > 1%.

### Đọc số

1. **Ngưỡng câu phổ biến theo `df câu` gần như vô tác dụng trên kho này.**
   - Ở ngưỡng 5 và 3, nó không gỡ (hoặc chỉ gỡ 5) cặp câu.
   - Câu khuôn mẫu ít khi giống hệt: khác số thứ tự, khác 1–2 từ, hoặc dính tiêu đề vào đầu câu.
2. **Hạ ngưỡng xuống 2 làm mất trùng thật.**
   - Với cả `df câu ≥ 2` và `df khớp ≥ 2`, một đoạn bị chép ở 3 bài (S10 / S20 / S21) bị coi là phổ biến.
   - Hậu quả: S10 34,95% → 18,68%, S20 8,07% → 2,67%, S21 19,34% → 11,87%.
   - Đây đúng là rủi ro của bộ lọc theo DF trên kho nhỏ: nhóm bài chép lẫn nhau tự che cho nhau.
3. **`df khớp ≥ 3` không gỡ gì thêm sau bộ lọc khuôn mẫu**: 211 cặp còn lại đều có `df khớp` ≤ 2.
4. **Phần lớn báo oan nằm ở bước use-case và tiêu đề.** Bước use-case chiếm 195/501 cặp.
   - Riêng bộ lọc use-case đưa trung vị từ 2,12% xuống 0,44%.
   - Bộ lọc khuôn mẫu đưa trung vị về 0,00%, 8 mẫu > 2%.
   - 8 mẫu > 2% sau lọc đều thuộc các cặp ở bảng mục 2. Trong đó S10 / S20 / S21 / S12 / S02 / S03 là trùng thật đã thấy ở mốc 1; S16 / S25 cần chủ dự án gắn nhãn.
5. **Lời cảm ơn rất ít:** 5 cặp, một câu ngắn giống hệt. Câu cam đoan không xuất hiện. Danh mục viết tắt và code boilerplate không xuất hiện trong `body`: chúng đã nằm ở vùng khác, hoặc không có cặp nào.

### Phương án cho M2-Q4 (để chủ dự án chọn ở task 13, chưa làm)

| | Phương án | Sau lọc trên kho 25 mẫu | Rủi ro |
|---|---|---|---|
| A | Giữ `sentence_df` ≥ 5, không thêm gì | trung vị 2,12%, 13 mẫu > 2% | báo oan use-case/tiêu đề còn nguyên; tiêu chí 10 (< 1%) không đạt |
| B | A + lọc tiêu đề (luật hình dạng như mục 2) | trung vị 1,27% | vẫn còn use-case |
| C | B + lọc bước use-case + cảm ơn (khuôn mẫu đủ 4 loại) | trung vị 0,00%, 8 mẫu > 2%, đều là cặp cần gắn nhãn | luật theo từ khóa tiếng Việt, chỉnh trên chính bộ này; có thể gỡ nhầm câu thật bắt đầu bằng "Hệ thống hiển thị…" |
| D | C + `df khớp` ≥ 3 thay cho `sentence_df` ≥ 5 | không đổi so với C trên kho này | để dành cho kho lớn; ngưỡng 2 làm mất trùng thật (đọc số, ý 2) |

- Với C hoặc D: đặt thêm ngưỡng độ dài cho câu khuôn mẫu, và đưa từ khóa vào `config.py`.
- Recall của các phương án phải được đo lại bằng bộ tổng hợp của task 10 trước khi chọn.

## 4. Mục lục S11 (lỗi phân vùng, đã sửa)

Nguyên nhân, tìm bằng hình dạng dòng (số từ, có số trang ở cuối hay không, có dấu chấm dẫn hay không, lớp ký tự của từ cuối), không in chữ:
1. Trang 3 có một mục bị xuống dòng: dòng đầu 12 từ, bắt đầu bằng tiêu đề tiền văn (`CHƯƠNG …`), chưa có dấu chấm dẫn hay số trang. `_ends_block` coi đó là tiêu đề thật nên đóng khối mục lục.
2. Ngoài khối, luật dự phòng cần cả dấu chấm dẫn lẫn số trang ở cuối. Ở S11, số trang dính liền với dấu chấm dẫn và từ cuối của tiêu đề, thành một "từ" dạng `chữ...........9`, nên `is_entry` sai. Kết quả là cả trang 3–4 rơi vào `body`.

Sửa (`zones.py`, `PIPELINE_VERSION` m2.3):
- `is_entry` nhận thêm số trang dính vào dấu chấm dẫn (`_GLUED_PAGE_NUMBER`).
- Dòng có dấu chấm dẫn ở ngoài khối mà bắt đầu như chú thích (`Hình 1.1 …`) thành `list_of_figures` thay vì `toc`.
- `_ends_block` không đổi. Dòng xuống hàng ở trang 3 của S11 vẫn là `body`: đây là phần dư đã biết, có test ghi lại.

Diff vùng, từ `make zone-ranges` trước và sau:

| Mẫu | Thay đổi |
|---|---|
| S11 | `toc` 10 → 57 dòng (48 → 417 từ); `body` 1.222 → 1.175 dòng (7.267 → 6.898 từ); trang 4 không còn `body` |
| S09 | `list_of_figures` 24 → 57 dòng, `caption` 87 → 56, `toc` 45 → 43: danh mục hình ở trang 6–7 trước bị gắn `caption` (cũng bị loại khỏi so khớp), nay đúng nhãn |
| S12 | `toc` 56 → 65 dòng; `body` 375 → 366 dòng |
| S21 | `toc` 0 → 49 dòng (trang 4–5); `body` 912 → 863 dòng |
| S25 | `toc` 69 → 70 dòng; `body` 1.501 → 1.500 dòng |
| Các mẫu khác, gồm S07, S20, S30, S31, S32, S33 đã duyệt | không đổi |

- Mọi dòng đổi vùng đều thành `toc` / `list_of_figures`, đi từ `body` hoặc `caption`. Không dòng nào ra khỏi `toc`.
- `make gate-check`: thoát 0, không verdict hay tỷ lệ nào đổi (chỉ cột thời gian).
- So chéo trước → sau:
  - cặp câu 519 → 501;
  - cặp "mục lục" 20 → 0;
  - S11 0,75% → 0,33%;
  - S12 11,98% → 12,43% và S21 19,34% → 19,70%: mẫu số nhỏ đi vì dòng mục lục rời `body`;
  - S30 không còn khớp với trang mục lục của S11 (vẫn 0,33%, phần còn lại là tiêu đề).

## 5. Đoạn để gắn nhãn (cập nhật 2026-12-04, m2.4)

- `eval/out/cross_check_passages.md` (không commit): 501 cặp câu của cả hai chiều gộp thành **256 đoạn**. Một đoạn = cùng cặp mẫu, câu cách nhau ≤ 2 ở cả hai bên.
- Theo số câu: > 5 câu: 6 đoạn; 3–5: 9; 2: 12; 1: 229.
- 6 đoạn lớn nhất (7–17 câu) đều thuộc S10 / S20 / S21 và S02 ↔ S08.
- S16 ↔ S25 tách thành 44 đoạn, phần lớn 1 câu. Đây là câu mô tả chức năng thêm/sửa theo cùng một khuôn, viết lại nhẹ, và khớp nhiều-nhiều qua nhiều trang.
- Nhãn: `chep` / `khuon`, theo nguyên tắc ở DECISIONS 2026-12-04. Bộ lọc của task 13 không dựa vào số tài liệu chứa câu.
- Số ở mục 1–3 không đổi sau m2.4 (`ð` → `đ`): vẫn 501 cặp câu, 6.179 từ trùng.
- Chủ dự án đã gắn nhãn đủ 256 đoạn: 38 `chep`, 218 `khuon`. Nhãn được chuyển sang 353 cặp câu không thứ tự (107 `chep`, 246 `khuon`) ở `eval/labels/cross_check_labels.tsv`: chỉ mã mẫu, chỉ số câu, vị trí token.

### 5.1. Cách nối đoạn mới (chỉ xét phía bài kiểm tra)

- Đoạn có hướng: bài kiểm tra → nguồn, nối khi câu của bài kiểm tra cách nhau ≤ 2; câu nguồn ở đâu cũng được (như báo cáo). Hai chiều của một cặp mẫu là hai đoạn.
- 293 đoạn: > 5 câu 14; 3–5: 19; 2: 25; 1: 235.
- Nhãn có sẵn theo cặp câu phủ hết các cặp hiện tại: 286 đoạn có nhãn chung (38 `chep`, 248 `khuon`).
- 7 đoạn có nhãn trái nhau giữa các cặp câu, đều thuộc S16 ↔ S25 (khuôn CRUD xen với câu chép). Không cần gắn lại: nhãn từng cặp câu được giữ. File đoạn ghi số theo nhãn, ô để trống thì giữ nguyên.
- 501 cặp có hướng ứng với 353 cặp không thứ tự: nhiều cặp câu chỉ khớp một chiều, vì mỗi câu kiểm tra chỉ giữ câu nguồn có sim cao nhất trong mỗi tài liệu (DECISIONS, căn câu), quan hệ này không đối xứng.
