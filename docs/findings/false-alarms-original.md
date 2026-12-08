# Báo oan trên câu gốc (tiêu chí 9), seed tệ nhất của m2.11

Đo ngày 2026-12-08, `PIPELINE_VERSION` m2.11, bộ `eval/datasets/plag-m2.11/20261208`, kho 22 mẫu, nhãn so chéo **sau** khi nhập 47 ô (mục 1). Chỉ phân tích, **chưa sửa** gì. Danh sách đầy đủ có chữ ở `eval/out/false_alarms_20261208.json` (git-ignored); script tạm, không commit.

## 1. Nhập nhãn so chéo (PLAN "Sau demo" 1)

- 47 ô trống của `eval/out/cross_check_passages.md` (chủ dự án điền: 6 `chep`, 41 `khuon`), nhập bằng `make cross-check-labels ARGS=--keep-existing` (mới): chỉ ghi cặp câu **chưa có** nhãn, nhãn đã có giữ nguyên.
- 324 ô điền sẵn: 0 ô bị sửa. File nhãn: **+48 dòng, 0 dòng đổi** (598 → 646).
- Cặp câu khớp của so chéo chưa có nhãn: 48 → **0** (khớp con số 48 đã báo; nay 234 `chep` / 377 `khuon`).
- 6 ô `chep` chỉ cho thêm 2 cặp `chep`: 5/6 ô `chep` là đoạn có cặp trái nhãn (dưới), các cặp còn lại của đoạn đã có nhãn từ trước nên giữ nguyên.
- **4 cặp câu trái nhãn**, đều S16 ↔ S25: cặp đã có `khuon` (nhãn cũ), ô mới điền `chep` ở D014, D024, D036 + D061 (cùng một cặp), D041; cặp của D014 còn nằm trong D319 (điền sẵn `khuon`). Đang giữ `khuon`; chờ chủ dự án chọn (log `labels_disagree_kept_existing` của lệnh trên in đủ mã đoạn).

Tiêu chí 10 (dòng mặc định "khuôn mẫu + lấp lỗ kề đoạn ≥ 2"):

| | Trước nhập | Sau nhập (giữ `khuon` ở 4 cặp) | Nếu 4 cặp là `chep` |
|---|---|---|---|
| Cặp `chep` / `khuon` / chưa nhãn | 232 / 331 / 48 | 234 / 377 / 0 | 240 / 371 / 0 |
| Báo oan trung vị (< 1%) | 0,21% | **0,21%** (ĐẠT) | 0,21% |
| Báo oan lớn nhất | 1,52% | 1,52% | 1,50% |
| Mẫu báo oan > 1% | 4 | 4 | 2 |
| Cặp mẫu oan > 5% (cần 0) | 0 | 0 | 0 |

(Lật 4 cặp đổi 6 dòng nhãn vì một cặp câu có thể ứng với vài dòng chồng vị trí.) Hai cách chọn đều không đổi kết luận tiêu chí 10. Trung vị không đổi vì trước khi nhập, cặp chưa nhãn đã bị tính là báo oan. 46/48 cặp nay là `khuon`, tức vẫn là báo oan; 31/48 đã bị bộ lọc bỏ.

`make eval-plag` (5 seed, chỉ nhãn đổi): recall không đổi; seed 20261204 hết câu chưa nhãn (0,7% giữ nguyên, 3 `khuon`); seed tệ nhất vẫn **20261208: 8/460 = 1,7%** (4 `khuon`, 4 chưa nhãn). Lật 4 cặp trái nhãn sang `chep` rồi chạy lại seed này: vẫn 8/460, nên lựa chọn cho 4 cặp không đổi tiêu chí 9.

## 2. 8 câu báo oan của seed 20261208

Câu kiểm tra ≥ `min_sentence_tokens`; "nguồn" = câu kho của match chiếm nhiều token nhất; "gốc" = câu của mẫu giữ ngoài (S15 / S17 / S25) mà câu kiểm tra lấy từ đó.

| # | Bài, câu | Gốc → nguồn | Token câu bài | sim | Nhãn | Thẻ khuôn mẫu (bài / gốc / nguồn) | Lấp lỗ cứu | Mất khi kho tắt nối |
|---|---|---|---|---|---|---|---|---|
| 1 | P03 56 | S25 → S12 | 102 (câu bị gộp) | 0,70 | chưa | – / use_case / – | | |
| 2 | P03 57 | S25 → S16 | 19 | 0,77 | `khuon` | – / – / – | | |
| 3 | P03 63 | S25 → S16 | 21 | 0,74 | `khuon` | – / – / – | | |
| 4 | P03 64 | S25 → S16 | 10 | 1,00 | `khuon` | use_case / use_case / use_case | **có** | |
| 5 | P03 81 | S25 → S16 | 43 | 0,71 | chưa | – / – / – | | |
| 6 | P05 41 | S17 → S13 | 13 | 0,70 | `khuon` | – / – / use_case | | |
| 7 | P07 23 | S15 → S06 | 21 | 0,82 | chưa | – / – / use_case | | **có** |
| 8 | P07 29 | S15 → S06 | 21 | 0,78 | chưa | – / – / use_case | | **có** |

Cả 8 câu đều là văn mô tả use case (luồng sự kiện, kiểm tra hợp lệ, thông báo lỗi), không câu nào là đoạn văn thường của luận văn.

## 3. Chia nhóm

Một câu chỉ vào một nhóm, xét theo thứ tự:

1. **Trùng mới do nối âm tiết.** Định nghĩa: chạy lại cùng PDF bài với kho trích xuất có `split_join` tắt (không dùng cache) thì câu không còn bị báo.
2. **Văn khuôn mẫu lọt bộ lọc.** Định nghĩa: có thẻ khuôn mẫu ở bài, câu gốc hoặc câu nguồn, hoặc chủ dự án gắn `khuon`.
3. **Câu ngắn.** Định nghĩa: câu bài < 12 token (`SHORT` của eval: đoạn chung ≥ 12 token luôn chung fingerprint với k = 5, w = 8).
4. **Khác.**

| Nhóm | Số câu | Câu | Ví dụ (trích ngắn) |
|---|---|---|---|
| Văn khuôn mẫu lọt bộ lọc | **5** | 1, 2, 3, 4, 6 | "Hệ thống kiểm tra tính hợp lệ của thông tin." (giống hệt, 10 token); "Bao gồm các thao tác: Thêm mới, chỉnh sửa… xóa nhân viên khỏi hệ thống"; "…Hệ thống yêu cầu nhập lại…" |
| Trùng mới do nối âm tiết | 2 | 7, 8 | Câu nguồn S06 "5. Hệ thống Kiểm tra tính hợp lệ các trường thông tin." có 2 âm tiết được nối. Trước m2.11 câu này không khớp; nay khớp hai câu S15 "…hệ thống (sẽ) kiểm tra tính hợp lệ của thông tin tài khoản mới" |
| Câu ngắn | 0 | (câu 4 có 10 token, đã vào nhóm khuôn mẫu) | – |
| Khác | 1 | 5 | Luồng thay thế "Thông tin … không đầy đủ: Nếu các thông tin … nhập vào trong luồng Thêm mới … thì hệ thống sẽ hiển thị thông báo lỗi" (43 token, chưa nhãn). Cũng là văn use case nhưng không luật nào gắn thẻ |

Vì sao 5 câu khuôn mẫu lọt:

- **Thẻ `use_case` chỉ được xét ở câu bài** (luật hiện tại, `boilerplate.py`): câu 6 có thẻ ở nguồn. Câu 7, 8 cũng chỉ có thẻ ở nguồn.
- **Câu bài bị gộp quá dài:** câu 1 dài 102 token, vượt `use_case_max_tokens` = 25, nên không có thẻ dù câu gốc có.
- **Lấp lỗ "kề đoạn ≥ 2" cứu lại:** câu 4 có thẻ ở cả ba phía và giống hệt nguồn. Nó được tính vì nằm cạnh câu 2, 3 cùng nguồn S16, mà câu 2, 3 lại là câu `khuon` không có thẻ.
- **Văn use case viết thành câu đầy đủ, không có thẻ:** câu 2, 3 dài 19–21 token, không bắt đầu bằng "tác nhân + động từ bước", không chứa tên trường use case.

Nếu 4 câu chưa nhãn (1, 5, 7, 8) là `chep` thì tỷ lệ còn 4/460 = 0,9%. Nếu là `khuon` thì giữ 1,7%. Nhãn của 4 câu này quyết định seed này đạt hay trượt tiêu chí 9.

## 4. Đề xuất (chưa làm): nhắm nhóm khuôn mẫu

Nhóm khuôn mẫu lớn nhất (5/8), nhưng một phần do định nghĩa: mọi câu báo oan đã có nhãn đều là `khuon`, nên câu 2, 3 tự vào nhóm. Chia theo **cơ chế** thì nguyên nhân hay gặp nhất là **thẻ `use_case` chỉ có ở câu nguồn**: 3/8 (câu 6, 7, 8; câu 7, 8 xếp vào nhóm nối âm tiết theo thứ tự ưu tiên). Phần còn lại của nhóm khuôn mẫu: văn use case không thẻ 2 (câu 2, 3), câu bị gộp dài 1 (câu 1), lấp lỗ cứu lại 1 (câu 4).

**Phương án A (đề xuất đo trước): xét thẻ `use_case` ở cả hai phía** như `toc` / `heading`, thêm công tắc trong `Settings.boilerplate` (vd. `use_case_either_side`, mặc định tắt khi đo).

- Seed 20261208: nhắm câu 6, 7, 8. Tốt nhất 8 → 5/460 = **1,09%, vẫn trên 1%**: riêng A không đủ đạt tiêu chí 9 ở seed này (lấp lỗ có thể cứu lại một phần, số chính xác cần chạy `eval-plag` khi đã cài).
- Nhãn của 4 câu chưa nhãn (1, 5, 7, 8; `eval/out/eval_plag_unlabelled.md`) quyết định đạt / trượt ngang với mọi thay đổi code: nếu cả 4 là `chep` thì 0,9% mà không cần sửa.
- So chéo, ước lượng trước lấp lỗ: 22 cặp đang được tính có thẻ `use_case` chỉ ở câu nguồn, gồm **17 `khuon`** và **5 `chep`**. Phải đo xem lấp lỗ cứu lại được bao nhiêu `chep` trong 5 cặp đó.
- Điều kiện giữ, theo tiền lệ findings/common-filter.md mục 7: `chep` bị bỏ không tăng quá 5 so với hiện tại (4), báo oan so chéo không tăng, trộn nguồn không giảm, báo oan câu gốc seed tệ nhất giảm.

**Phương án B (sau A nếu còn trượt): thẻ cho câu bị gộp.** Chưa xem vì sao câu 1 bị gộp (cắt câu ở PDF tổng hợp). Có thể gắn thẻ theo từng đoạn ≤ `use_case_max_tokens` token, hoặc theo câu gốc. Đụng cắt câu nên phải đo 5 seed.

**Không đề xuất:** thêm cụm từ use case dạng câu đầy đủ (câu 2, 3, 5) vào danh sách phrase. Cách này dễ khớp quá sát vào 25 mẫu và cũng bắt cả câu `chep`.

Cả A và B đều là thuật toán lõi: làm commit riêng, đo trước / sau, ngưỡng nằm trong `config.py` (AGENTS 5.7). Chờ chủ dự án chọn.
