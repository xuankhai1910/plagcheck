# Spike trích xuất: pdfplumber vs pdftotext (M0 và bổ sung sau M0)

Ngày đo: 2026-12-03, cả lần M0 (30 mẫu) lẫn lần bổ sung (33 mẫu). Script: `eval/extract_spike.py` và `eval/ascii_garbage.py`,
chạy bằng `make spike` (trong Docker image, xem DECISIONS).
Số trong file này lấy từ output của script trong `eval/out/`: `extraction_tables.md` (phụ lục cuối file) và
`extraction_spike.json` (tổng trang/dung lượng, số ký tự PUA), cùng log của lần chạy (số cảnh báo pdfminer).
Chỗ nào ghi *thử tay* là số đo bằng script tạm, **không** nằm trong `eval/extract_spike.py`, nên chưa tái lập được bằng `make spike`.

Mục 1–7 là kết quả M0 trên 30 mẫu S01–S30 (bản in từ trình xem web). Mục 8–9 bổ sung sau khi duyệt M0:
3 PDF gốc S31–S33 và mô phỏng cổng chất lượng ARCHITECTURE 5.2. Mục 9.8 là mô phỏng lại sau khi chủ dự án trả lời Q1/Q6
(2026-12-03); mục 9.9 đo cổng của engine trên fixture của M1; mục 9.10 là lỗi mảnh từ của pdftotext `-bbox-layout`. Mục 10 là cổng của engine trên 33 mẫu (`make gate-check`): từ M1, đó là số chuẩn. Phụ lục là bảng của lần chạy mới nhất (luật Q1/Q6); bảng có cột luật (a) cũ nằm trong file này ở commit `f7084cd`.
Trong đó dòng từng mẫu S01–S30 giống hệt lần M0 trừ cột thời gian; số tổng hợp (trung vị, tốc độ) tính trên 26 mẫu có chữ
nên khác mục 4. Bảng của lần M0 nằm trong file này ở commit `eefbefd`.

## 1. Tóm tắt

- **Dữ liệu thật chưa đại diện cho đồ án nộp thật.** 30/30 mẫu là bản "in ra PDF" từ trình xem tài liệu trên web
  (Producer `Skia/PDF m158`, tức Chrome). Không có PDF xuất trực tiếp từ Word hay LaTeX.
- **Với ngưỡng hiện tại, 17/30 mẫu qua cổng chất lượng.** Có 23/30 mẫu có lớp chữ. Trong 23 mẫu đó, 22 mẫu có chữ đọc được;
  riêng S28 dùng font mã cũ nên chữ trích ra là rác. Như vậy **5 mẫu đọc được bị loại oan**:
  - 3 mẫu bị loại vì luật "> 30% trang gần trống" tính cả trang hình (S03, S18) và trang trắng (S14);
  - 1 mẫu bị loại vì nhiều chữ tiếng Anh/code: S20 có 53% token là ASCII không phải âm tiết;
  - 1 mẫu bị loại vì pdfplumber cắt vụn từ: S30 có 61% token ≤ 2 chữ cái. Với cùng file, pdftotext cho 83,8% âm tiết hợp lệ.
- **Từ dính không phải vấn đề trên mẫu thật.** Tỷ lệ từ dính có trung vị 0,0% ở cả hai extractor, cao nhất 1,2% trên mẫu đọc được.
  Ngưỡng 2% không kích hoạt trên mẫu đọc được nào. Lỗi ngược lại thì có: pdfplumber **tách vụn** từ trên một số file.
- **`use_text_flow=True` của pdfplumber là đòn bẩy lớn nhất**, còn `x_tolerance` thì không.
  - Tham số này nâng trung vị độ trùng khớp với pdftotext từ 97,9% lên 99,6%.
  - Nó sửa hẳn S18 (78,2% → 100%) và S16 (88,6% → 98,1%).
  - Nó không cứu được S30. File này cần dự phòng bằng pdftotext.
- **Trên PDF tổng hợp, cả hai extractor đều tốt.** Mọi fixture cho đúng verdict mong đợi.
  Fixture kiểu LaTeX (không có ký tự dấu cách) cho 0% từ dính và recall 99,9%.

**Bổ sung sau M0 (mục 8–9, 33 mẫu):**

- **3 PDF gốc S31–S33 sạch hơn mẫu viewer.** Gồm 2 file LaTeX và 1 file Word qua ilovepdf.
  - Từ dính 0%, tỷ lệ hợp lệ không tính ASCII 99,3–100%, không có trang giống scan.
  - **Luật gốc (strict < 80%) loại oan S32** (75,5%). Lý do duy nhất là 23,9% token là code C và tên hàm.
- **Số của chủ dự án khớp trên S31 và S33**, lệch ≤ 0,4 điểm.
  - **S32 lệch 11 điểm ở tỷ lệ raw** (spike 75,5%, chủ dự án 64,5%), còn tỷ lệ không tính ASCII thì khớp.
  - Đã đóng (Q3): chủ dự án đo nhanh bằng script khác, cách tách token khác; số của spike là chuẩn.
- **Luật (a) của ARCHITECTURE 5.2 không dùng được.**
  - Mô phỏng cho 18/33 mẫu ra UNREADABLE_TEXT, trong đó có S20, S30, S31, S32 là các mẫu mà bộ kiểm D-c bắt buộc phải OK.
  - Không có ngưỡng nào trên tỷ lệ "ASCII giống từ" tách được S28 khỏi nhóm phải OK.
- **Phần SCANNED_PDF của 5.2 chạy đúng ý**: S03, S14, S18 không còn bị loại oan.
- **Mục 9.4 đề xuất một phương án thay thế** cho bước kiểm "đọc được".
  - Kết quả: 25 OK, 6 SCANNED_PDF, 1 TOO_LARGE, 1 UNREADABLE_TEXT. Đạt bộ D-c trên mẫu thật.
  - Chủ dự án chọn phương án này (P1, TẠM) kèm luật chọn extractor mới (Q6).
- **Mô phỏng lại với luật đã duyệt (mục 9.8)**: vẫn 25 OK, 6 SCANNED_PDF, 1 TOO_LARGE, 1 UNREADABLE_TEXT (S28).
  - Đạt bộ D-c: S30 dùng pdftotext, S20 và S32 giữ pdfplumber.
  - Mọi mẫu thật có chữ đi nhánh tiếng Việt; nhánh "khác" chưa kích hoạt trên mẫu thật nào.
  - Với `use_text_flow=True`, tỷ lệ dính của S06 (1,9%) và S24 (1,8%) sát ngưỡng 2%.
- **Hạn chế của P1 (mục 9.8):** rác ASCII trộn với một phần chữ tiếng Việt đúng có thể lọt nhánh `vi`
  (mô phỏng: rác "mỗi glyph → một chữ ASCII ngẫu nhiên" khi giữ nguyên 30% token đầu thì OK). Chưa gặp trên mẫu thật; chờ chủ dự án quyết.
  Xử lý bằng cổng theo trang ở M2 task 12 (m2.8): findings/page-gate.md.

## 2. Môi trường và dữ liệu

| Mục | Giá trị |
|---|---|
| Image | `plagcheck:dev` (Debian 13 trixie, Python 3.12.16), Docker Desktop trên Windows, 12 vCPU |
| pdfplumber / pdfminer.six | 0.11.11 / 20260107, `extract_words(x_tolerance=1.5)`. Bảng chính đo với `use_text_flow=False` như M0; mô phỏng 5.2 dùng `use_text_flow=True` như `config.py` |
| poppler | `pdftotext` 25.03.0, `-enc UTF-8`, không `-layout` |
| Mẫu thật | M0: 30 file, 2.000 trang, 259,8 MB. Bổ sung: 33 file, 2.189 trang, 278,5 MB. `data/samples/` (không commit) |
| Mẫu tổng hợp | 7 file từ `tests/fixtures/make_pdfs.py`, sinh **trong image** bằng Noto Serif / Noto Mono (ReportLab 5.1.3) |

Mẫu thật được đánh mã ẩn danh: S01–S30 theo thứ tự tên file ở M0, S31–S33 theo thứ tự chủ dự án giao.
Mã giữ nguyên giữa các lần chạy (script đọc lại bảng mã), còn file mới nhận số kế tiếp.
Bảng mã ↔ tên file nằm ở `eval/out/sample_ids.tsv` (git-ignored), không đưa vào tài liệu.
Script chỉ ghi số đếm và tỷ lệ, không ghi nội dung văn bản.

## 3. Cách đo

- **Token**: pdfplumber dùng `extract_words`; pdftotext dùng `split()` trên toàn văn. Mỗi token được bỏ dấu câu ở hai đầu,
  chuẩn hóa NFC rồi phân loại bằng `eval/vn_syllable.py` (từ M1: `engine/extract/quality.py`, cùng code):
  - `valid`: âm tiết tiếng Việt hợp lệ, gồm phụ âm đầu + vần theo chính tả và tối đa 1 dấu thanh.
    Token có `-` hoặc `/` (ví dụ `và/hoặc`) hợp lệ khi từng phần hợp lệ.
  - `ascii_other`: chữ ASCII nhưng không phải âm tiết (tiếng Anh, tên biến, `ASP.NET`).
  - `glued` (từ dính): không phải âm tiết, có chữ tiếng Việt, và tách được thành ≥ 2 âm tiết hợp lệ.
  - `invalid`: các trường hợp còn lại có chữ cái (rác do font mã cũ, chữ vỡ).
  - Token không có chữ cái hoặc có chữ số bị bỏ qua, không tính vào tỷ lệ.
- **Tỷ lệ hợp lệ strict** = valid / mọi token có chữ. **Lenient** = valid / (token có chữ − `ascii_other`).
- **Trang gần trống**: < 50 ký tự khác khoảng trắng (`quality.near_empty_page_chars`).
- **Trang giống scan**: trang gần trống có ảnh phủ ≥ 80% diện tích trang. Đây là hằng số riêng của spike, chưa phải ngưỡng engine.
- **Độ trùng khớp (agreement)**: hệ số Dice giữa hai túi token (NFC, chữ thường). Con số này đo hai extractor giống nhau
  đến đâu, **không** đo ai đúng. Ai đúng thì xem thêm tỷ lệ hợp lệ và tỷ lệ token ≤ 2 chữ cái.
- **Dòng lặp**: dòng (đã che chữ số) xuất hiện trên ≥ 3 trang và ≥ 50% số trang có chữ, đo trên output pdftotext.
  Đây là ứng viên header/footer/watermark.
- **Verdict**: mô phỏng cổng chất lượng của M1 với ngưỡng hiện tại, theo thứ tự
  TOO_LARGE → ENCRYPTED_PDF → SCANNED_PDF (> 30% trang gần trống) → UNREADABLE_TEXT (< 80% hợp lệ) → GLUED (> 2% dính) → OK.

## 4. Kết quả trên mẫu thật

### 4.1 Verdict

| Verdict (pdfplumber, strict) | Số mẫu | Mẫu |
|---|---|---|
| OK | 17 | S02, S05–S13, S15–S17, S21, S24, S25, S27 |
| SCANNED_PDF | 9 | S01, S03, S04, S14, S18, S19, S22, S23, S29 |
| UNREADABLE_TEXT | 3 | S20, S28, S30 |
| TOO_LARGE | 1 | S26 (92,4 MB > 50 MiB; cũng là PDF toàn ảnh) |

**SCANNED_PDF gộp ba trường hợp khác nhau:**

| Trường hợp | Mẫu | Dấu hiệu |
|---|---|---|
| Ảnh chụp trang, không có lớp chữ | S01, S26 | 100% trang giống scan |
| Không có lớp chữ: trang trắng hoặc chỉ có ảnh nhỏ (nhiều khả năng là bản xem trước chưa tải hết) | S04, S19, S23 (0 token); S22 (16/35 trang giống scan; 19 trang còn lại chỉ có ảnh < 20% trang, *thử tay*); S29 (15/62 giống scan; 47 trang ảnh < 20%, *thử tay*) | Không trích được chữ |
| **Có chữ đọc được, bị loại oan** | S03 (16/41 trang gần trống, ảnh < 20% trang, *thử tay*), S18 (29/77 gần trống, ảnh 20–60% trang: trang hình, *thử tay*), S14 (9/17 trang trắng không có ảnh, 8 trang chữ) | 0 trang giống scan |

Luật "> 30% trang gần trống" trong ARCHITECTURE mục 5 không phân biệt được trang hình hay trang trắng với trang scan.
Mỗi luật dưới đây dựa trên số trang giống scan. Phương án 3 cho đúng kết quả mong muốn trên cả 30 mẫu:

1. Chỉ đếm trang giống scan: S29 chỉ có 24% trang giống scan nên lọt, dù không có chữ.
2. Chỉ xét trang gần trống như hiện nay: S03, S18 và S14 bị loại oan.
3. Kết hợp: SCANNED_PDF khi trang giống scan > 30%, **hoặc** khi tài liệu hầu như không có chữ
   (ví dụ > 70% trang gần trống). Ngưỡng 70% chỉ là ví dụ, chưa được đo.

Mẫu không có lớp chữ mà cũng không có ảnh (S04, S19, S23) hiện vẫn nhận mã SCANNED_PDF vì danh sách mã lỗi không có mã "rỗng".

**UNREADABLE_TEXT**:

| Mẫu | Strict pdfplumber / pdftotext | Lenient | Nguyên nhân |
|---|---|---|---|
| S28 | 15,6% / 15,6% | 21,3% | Font mã cũ: 52% token `invalid`, hai extractor trùng 99,5% (lỗi nằm ở chính PDF). **Loại đúng.** |
| S20 | 45,2% / 45,4% | 97,2% | 53,5% token là ASCII không phải âm tiết (tiếng Anh/code), phần tiếng Việt sạch, hai extractor trùng 99,4%. **Loại oan.** |
| S30 | 61,8% / **83,8%** | 92,9% | pdfplumber cắt vụn: 61% token ≤ 2 chữ cái (pdftotext 28,8%), trùng chỉ 62,9%. **Loại oan nếu không dự phòng.** |

- **Luật strict** loại oan S20 và S30.
- **Luật lenient** cho S30 qua cổng nhưng giữ nguyên bản trích xuất hỏng của pdfplumber, nên lỗi chỉ bị che đi.
- Muốn đúng cả ba mẫu thì cần hai việc:
  1. Chạy lại bằng pdftotext khi tỷ lệ strict < 80% (không chỉ khi có từ dính), rồi giữ bản có tỷ lệ strict cao hơn.
  2. Xét UNREADABLE_TEXT bằng tỷ lệ lenient trên bản được giữ.
- Kết quả theo cách này: S20 OK, S30 OK (dùng pdftotext), S28 UNREADABLE_TEXT.
- **Rủi ro của lenient**: nếu font hỏng sinh ra rác toàn ASCII, rác đó bị bỏ khỏi mẫu số và tài liệu lọt qua.
  Chưa có mẫu nào như vậy; M1 cần một fixture cho trường hợp này.

### 4.2 Hai extractor có khớp nhau không?

Trên 23 mẫu có lớp chữ: tỷ lệ hợp lệ strict có trung vị 86,0% (pdfplumber) và 89,0% (pdftotext).
Độ trùng khớp có trung vị 97,9%, thấp nhất 62,9% (S30).

| Cấu hình pdfplumber (luôn `x_tolerance=1.5`) | Agreement thấp nhất / trung vị / cao nhất |
|---|---|
| mặc định (`y_tolerance=3`), như spike | 62,9% / 97,9% / 99,9% |
| `use_text_flow=True` | 62,6% / **99,6%** / 100% |
| `y_tolerance=6` | 78,2% / 95,4% / 99,9% |
| `use_text_flow=True` + `y_tolerance=6` | 63,9% / 99,6% / 100% |

- **`use_text_flow=True`** (giữ thứ tự ký tự trong PDF thay vì sắp lại theo tọa độ):
  - tốt hơn rõ trên S18 (78,2% → 100%; tỷ lệ hợp lệ 80,4% → 93,6%), S16, S10, S09;
  - kém hơn chút trên S06 (90,7% → 88,3%) và S24 (91,1% → 89,2%).
  Chrome ghi ký tự theo thứ tự đọc, nên chưa thể suy ra kết quả cho PDF Word/LaTeX.
- **`y_tolerance=6`** cứu được phần nào S30 (62,9% → 83,0%) nhưng làm hỏng S07 (99,7% → 91,6%). Không nên đặt làm mặc định.
- **S30** dùng tới 17 font trong tài liệu (*đếm thử tay*). Không cấu hình nào ở trên sửa được: đây là ca cần dự phòng bằng pdftotext.
- *Thử tay, không nằm trong script*: `x_tolerance=3` không đổi kết quả trên S30, S16, S24, S02.
  Trên S18 nó giảm token vụn nhưng làm `invalid` tăng từ 1,0% lên 13,3% vì ghép nhầm hai từ. Vậy `x_tolerance` không phải đòn bẩy.

### 4.3 Từ dính, ký tự lạ, chuẩn hóa

- **Từ dính**:
  - Trên 22 mẫu đọc được, pdfplumber cao nhất 1,2% (S11; pdftotext cũng 1,2%, nhiều khả năng do chính văn bản gốc).
    Có thêm S06 1,0%, S30 1,0% và S24 0,8%, trong khi pdftotext cho ~0% trên ba mẫu này.
  - S28 có 5,6% và fixture TCVN3 có 6,6%: đây là rác của font mã cũ tình cờ tách được thành âm tiết, không phải từ dính thật.
    Vì vậy kiểm tra từ dính phải chạy **sau** kiểm tra UNREADABLE_TEXT, như thứ tự verdict hiện tại.
- **Ligature**: mẫu thật không có. Trên fixture, pdfplumber mặc định tự tách `ﬁ` thành `fi`, còn pdftotext **giữ nguyên U+FB01**.
  `normalize.py` phải ánh xạ U+FB00–U+FB06, ít nhất cho nhánh pdftotext.
- **Ký tự vùng riêng (PUA, U+E000–U+F8FF)**: xuất hiện trong 17/23 mẫu có chữ, 3–374 ký tự mỗi file, hai extractor đếm giống nhau.
  Đây có thể là bullet hoặc icon font, nên bỏ đi khi chuẩn hóa. Không có U+FFFD.
- **NFC**: mẫu thật (Chrome) không có token nào ở dạng NFD. Đoạn NFD trong fixture vẫn còn nguyên NFD sau cả hai extractor
  (30 token), nên bước NFC là bắt buộc.

### 4.4 Header/footer/watermark

- 10/30 mẫu có ít nhất một dòng lặp.
- S06, S13, S16, S25 và S30 có dòng lặp trên 100% số trang có chữ.
- Riêng S25 có 5 dòng lặp chứa URL, email hoặc chữ "download" (watermark của trang web nguồn).
- `zones.py` (M1) cần bắt được loại dòng này, kể cả khi dòng không nằm sát mép trang.

### 4.5 Tốc độ và giới hạn

- Trên 1.647 trang của 23 mẫu có chữ, chạy một tiến trình:
  - pdfplumber mất 61 s (27,2 trang/s), chỉ gồm `extract_words` và đếm ký tự;
  - pdftotext mất 27 s (60,0 trang/s).
  Đồ án 100 trang tốn khoảng 4 s cho riêng bước trích xuất bằng pdfplumber.
- Giới hạn file: chỉ S26 vượt 50 MiB. Mẫu dài nhất có 237 trang, dưới giới hạn 400.
- pdfminer in cảnh báo `Could not get FontBBox from font descriptor` (92 dòng trong một lần chạy spike, chỉ trên mẫu thật).
  Cảnh báo này vô hại, nhưng M1 cần hạ mức log của pdfminer hoặc chuyển nó qua structlog cho log gọn.

## 5. Kết quả trên PDF tổng hợp

Cả 7 fixture (8 lần chạy: file mã hóa chạy thêm một lần có mật khẩu) đều cho verdict đúng như mong đợi:

- **Fixture kiểu Word và kiểu LaTeX** (LaTeX không có ký tự dấu cách nào): recall 99,9% ở cả hai extractor, 0% từ dính.
- **TCVN3**: UNREADABLE_TEXT.
- **Ảnh chụp và trang trắng**: SCANNED_PDF.
- **File mã hóa**: không mật khẩu thì ENCRYPTED_PDF; có mật khẩu thì OK với recall 99,6%.

Giới hạn: ReportLab đặt các từ cách đều nhau. LaTeX thật căn đều hai bên, khoảng cách giữa từ thay đổi theo dòng
và có kerning. Fixture LaTeX vì thế là **ca dễ**.

## 6. Giới hạn của spike

- Không có mẫu Word gốc hay LaTeX gốc, nên **ngưỡng từ dính 2% và `x_tolerance=1.5` chưa được kiểm trên dữ liệu thật**
  của đúng loại file sẽ nộp. Kết luận về `use_text_flow` mới chỉ đúng cho PDF in từ Chrome.
- "Agreement" so hai extractor với nhau. Spike không có văn bản chuẩn cho mẫu thật.
- Bộ phân loại âm tiết cố ý dễ dãi: không kiểm luật k/gh/ngh, và từ tiếng Anh trùng dạng âm tiết ("do", "the") vẫn tính là hợp lệ.
- Chưa có fixture PDF chỉ có owner password (mở được nhưng cấm copy), loại rất hay gặp ở đồ án. Việc này để M1/M4.

## 7. Hệ quả cho M1

Mục này là kết luận lúc M0. Phần lớn đã thành ARCHITECTURE 5.2 và kế hoạch M1 trong `docs/PLAN.md`.
Riêng luật "đọc được" thì xem mục 9.

1. **Cổng SCANNED_PDF** (cần chủ dự án quyết, vì khác chữ trong ARCHITECTURE mục 5): đổi sang luật kết hợp ở mục 4.1.
2. **Cổng UNREADABLE_TEXT và dự phòng pdftotext** (TẠM, xem DECISIONS):
   - tỷ lệ strict < 80% hoặc từ dính > 2% thì chạy lại bằng pdftotext và giữ bản tốt hơn;
   - sau đó xét UNREADABLE_TEXT bằng tỷ lệ lenient.
3. **pdfplumber**: đo `use_text_flow=True` trên mẫu Word/LaTeX gốc trước khi đặt làm mặc định.
   Giữ `x_tolerance=1.5` cho tới khi có mẫu LaTeX thật.
4. **normalize.py**: NFC; ánh xạ ligature U+FB00–FB06; bỏ ký tự PUA.
5. **zones.py**: bắt dòng lặp có URL/email (watermark) ngoài header/footer thông thường.
6. **Spike**: thêm phân bố độ phủ ảnh của trang gần trống vào `eval/extract_spike.py`, để các số *thử tay* ở mục 4.1
   tái lập được và chọn được ngưỡng "trang giống scan".
7. **Xin chủ dự án 3–5 PDF đồ án xuất trực tiếp từ Word và từ LaTeX** để chạy lại `make spike`.

## 8. Ba PDF gốc S31–S33 (bổ sung sau M0)

Theo chủ dự án, kho thật gồm PDF gốc: bài nộp chính thức qua app chính và file gốc từ thư viện số.
30 mẫu viewer chỉ dùng để kiểm độ bền, không dùng để chốt ngưỡng. S31–S33 là ba PDF gốc đầu tiên.

### 8.1 Số đo

| Mẫu | Nguồn (theo chủ dự án, khớp Producer) | Trang | MB | Gần trống / chỉ ảnh / giống scan | Token | Hợp lệ raw | Không tính ASCII | ASCII khác âm tiết | Dính | Trùng khớp với pdftotext |
|---|---|---|---|---|---|---|---|---|---|---|
| S31 | LaTeX, MiKTeX dvipdfmx, ký số 2 lần bằng iText | 90 | 3,8 | 3 / 1 / 0 | 29.767 | 90,1% | 99,9% | 9,9% | 0,0% | 99,5% |
| S32 | LaTeX, xdvipdfmx, nhiều code C (font LMMono) | 48 | 11,6 | 3 / 0 / 0 | 8.389 | 75,5% | 99,3% | 23,9% | 0,0% | 89,4% |
| S33 | Word 2016 rồi qua ilovepdf, Times New Roman không nhúng | 51 | 3,3 | 0 / 0 / 0 | 11.817 | 91,9% | 100,0% | 8,0% | 0,0% | 99,9% |

Số trên là của pdfplumber, trừ cột cuối. pdftotext cho tỷ lệ hợp lệ raw 90,2% / 72,6% / 91,9%.

### 8.2 Đối chiếu với số của chủ dự án

| Mẫu | Chủ dự án: raw / không tính ASCII / trang gần trống | Spike | Đánh giá |
|---|---|---|---|
| S31 | 89,8% / 100% / 3 | 90,1% / 99,9% / 3 | Khớp |
| S32 | 64,5% / 99,4% / 3 | 75,5% / 99,3% / 3 | **Raw lệch 11 điểm** |
| S33 | 91,5% / 100% / 0 | 91,9% / 100,0% / 0 | Khớp |

Với S32, spike đã thử mọi cách tính tỷ lệ raw mà nó có:

| Cách tính | Kết quả |
|---|---|
| valid / token có chữ, pdfplumber (4.199 / 5.560) | 75,5% |
| valid / token có chữ, pdftotext (4.210 / 5.799) | 72,6% |
| valid / mọi token, kể cả số và dấu câu | 50,1% |
| pdfplumber với `use_text_flow=True` | 75,5% |

- Không cách nào ra 64,5%. Tỷ lệ không tính ASCII thì khớp (99,3% so với 99,4%).
  Vậy chênh lệch nằm ở cách đếm token ASCII, nhiều khả năng do cách tách token trong khối code C.
- **Đã đóng (Q3, 2026-12-03):** chủ dự án đo nhanh bằng một script khác, tokenizer không giống spike. Số của spike là chuẩn.
- Độ lệch này không đổi kết luận:
  - cả 75,5% lẫn 64,5% đều dưới 80%, nên luật gốc loại S32 theo số nào cũng vậy;
  - luật 5.2 và phương án ở mục 9 không dùng tỷ lệ raw để quyết.

### 8.3 So với 30 mẫu viewer

| Chỉ số | 30 mẫu viewer (23 có chữ, 22 đọc được) | 3 PDF gốc |
|---|---|---|
| Producer | Skia/PDF m158 (Chrome), 30 file | MiKTeX-dvipdfmx (+ iText), xdvipdfmx, ilovepdf |
| Không có lớp chữ hoặc toàn ảnh | 7/30 | 0/3 |
| Từ dính (pdfplumber), cao nhất trên mẫu đọc được | 1,2% | 0,0% |
| Hợp lệ không tính ASCII, trên mẫu đọc được | 92,9–100% | 99,3–100% |
| Trùng khớp pdfplumber/pdftotext | trung vị 97,9%, thấp nhất 62,9% | 99,5%, 89,4%, 99,9% |
| Tác dụng của `use_text_flow=True` lên độ trùng khớp | trung vị 97,9% → 99,6% | không đổi (≤ 0,1 điểm) |
| Mẫu có dòng lặp (ứng viên header/footer) | 10/30 | 0/3 |
| Token `(cid:N)` (glyph không có mã Unicode) | S07: 44 | S31: 2 |

**Kết luận từ 3 mẫu gốc:**

- **Không cắt vụn, không dính.** LaTeX thật căn đều hai bên và có kerning, vậy mà vẫn 0% từ dính với `x_tolerance=1.5`.
  Kết luận này mới dựa trên 2 file.
- **`use_text_flow` không đổi gì trên 3 file gốc**: lợi ích của nó chỉ thấy trên bản in từ Chrome.
  Tham số vẫn để TẠM như E1 và vẫn cần đo trên Word xuất thẳng (bảng, text box, 2 cột).
- **S32 bị luật gốc loại oan.** Phần tiếng Việt sạch (99,3% hợp lệ khi không tính ASCII).
  Tỷ lệ raw thấp chỉ vì 23,9% token là ASCII (code C, tên hàm), giống hệt kiểu lỗi của S20 trên mẫu viewer.
- **S32 có độ trùng khớp thấp nhất trong 3 file (89,4%).** pdftotext cho nhiều hơn 8,5% token (9.106 so với 8.389),
  nhiều khả năng ở khối code. Cần xem lại khi làm vùng `code` ở M1.
- **Heuristic dòng lặp không thấy dòng nào trên 3 mẫu gốc.** Chưa rõ là mẫu không có header/footer
  hay heuristic bỏ sót, ví dụ footer chỉ có số trang. M1 kiểm lại trên S31/S33 khi viết `zones.py`.
- **S33 không phải Word xuất thẳng** (đi qua ilovepdf), nên chưa đại diện cho Word gốc. Mọi ngưỡng vẫn TẠM.

## 9. Mô phỏng cổng chất lượng ARCHITECTURE 5.2 trên 33 mẫu

Mục 9.1–9.7 là lần mô phỏng 5.2 như đã duyệt sau M0, kèm các cách hiểu ghi trong DECISIONS:
cổng scan → dự phòng pdftotext → luật (a)/(b)/(c). Pdfplumber chạy với `use_text_flow=True`.
Bảng chi tiết của lần đó nằm ở phụ lục của commit `f7084cd`. Sau khi chủ dự án trả lời Q1/Q6, script mô phỏng luật mới;
kết quả ở mục 9.8 và phụ lục hiện tại.

### 9.1 Kết quả

| Verdict | Luật gốc (pdfplumber strict) | ARCHITECTURE 5.2 trước Q1 | Phương án thay thế (9.4) | Luật đã duyệt Q1/Q6 (9.8) |
|---|---|---|---|---|
| OK | 19 | **8** | 25 | 25 |
| SCANNED_PDF | 9 | 6 | 6 | 6 |
| TOO_LARGE | 1 | 1 | 1 | 1 |
| UNREADABLE_TEXT | 4 | **18** | 1 | 1 |

### 9.2 Cổng SCANNED_PDF chạy đúng ý

- S03, S14, S18 (bị loại oan ở M0) qua cổng scan.
- Lý do `image_pages`: S01, S22. Lý do `no_text_layer`: S04, S19, S23, S29.
  S26 dừng ở TOO_LARGE trước khi tới cổng scan.
- Fixture `blank_pages` có 80% trang trắng nên ra SCANNED_PDF (`no_text_layer`), đúng với ngưỡng 70%.
- Fixture "~40% trang trắng → OK" và "nhiều trang hình → OK" theo C4 chưa có; M1 sẽ thêm.

### 9.3 Luật (a) loại oan 17 mẫu đọc được

Bộ kiểm D-c:

| Mẫu | Yêu cầu | ASCII giống từ / ASCII khác âm tiết | Verdict 5.2 |
|---|---|---|---|
| S20 | OK | 45,1% | UNREADABLE_TEXT (a) |
| S30 | OK | 50,0% (bản pdftotext) | UNREADABLE_TEXT (a) |
| S31 | OK | 79,8% | UNREADABLE_TEXT (a) |
| S32 | OK | 61,6% | UNREADABLE_TEXT (a) |
| S33 | OK | 89,8% | OK |
| S28 | UNREADABLE_TEXT | 63,7% | UNREADABLE_TEXT (a) |
| fixture TCVN3 | UNREADABLE_TEXT | 22,5% | UNREADABLE_TEXT (a) |
| fixture Word / LaTeX | OK | 81,1% | OK, sát ngưỡng |

Ngoài bộ D-c, luật (a) còn loại 13 mẫu viewer đọc được: S06, S07, S08, S10, S11, S14, S15, S16, S17, S18, S21, S24, S27.

**Nguyên nhân.** Phụ lục, mục "ASCII non-syllable tokens" (cột "word-like" và "not word-like"), tách token ASCII "không giống từ" theo lý do:

- **`no_vowel`** (chỉ có chữ cái nhưng không có nguyên âm, dạng viết tắt kiểu CSDL, HTTP, hoặc một chữ cái đơn):
  nhóm lớn nhất trên đa số mẫu, ví dụ S18 64,8%, S17 55,3%, S11 48,7% số token ASCII khác âm tiết.
- **`inner_punct`** (có `.` `-` `_` `/` `:` ở giữa, dạng `ASP.NET`, đường dẫn, URL): S32 20,6%, S10 11,8%.
- **`symbol`** (ngoặc, toán tử: code): S20 33,3%, S16 21,6%.

Viết tắt không có nguyên âm là chuyện thường trong đồ án tiếng Việt, nên ngưỡng 80% "giống từ" quá chặt.

**Không ngưỡng nào trên thành phần ASCII tách được nhóm phải loại khỏi nhóm phải OK:**

| Chỉ số | Phải UNREADABLE: S28 / TCVN3 | Phải OK: S20 / S30 / S31 / S32 / S33 |
|---|---|---|
| ASCII giống từ / ASCII khác âm tiết (luật a) | 63,7% / 22,5% | 45,1% / 50,0% / 79,8% / 61,6% / 89,8% |
| ASCII không giống từ / token có chữ | 9,6% / 5,7% | 29,2% / 7,9% / 2,0% / 9,2% / 0,8% |
| Hợp lệ / (token có chữ − **mọi** ASCII khác âm tiết) | 21,2% / 31,6% | 97,2% / 99,5% / 100% / 99,3% / 100% |

- **Hai dòng đầu không tách được.** Ngưỡng nào loại S28 (63,7%) cũng loại luôn S32 (61,6%), S30 và S20.
  Ngưỡng nào loại S28 (9,6%) theo dòng 2 cũng loại luôn S20 (29,2%).
- **Chỉ dòng 3 tách rõ** (≤ 31,6% so với ≥ 97,2%). Đây chính là tỷ lệ "lenient / không tính ASCII" của M0.

**Bỏ riêng (a) hoặc hạ ngưỡng của nó vẫn chưa đủ.**
- Với mẫu số của 5.2(b), tức chỉ bỏ token ASCII giống từ, S20 chỉ đạt 59,8% ở bước (c) và vẫn bị loại.
  Đây là mẫu phải-OK duy nhất dưới 80% ở bước (c).
- Vì vậy việc đổi mẫu số thành "bỏ **mọi** token ASCII khác âm tiết" (bước 1 của mục 9.4) là bắt buộc,
  ở cả P1 lẫn P2.

### 9.4 Phương án thay thế (đã duyệt thành P1, TẠM; luật cuối cùng ở mục 9.8)

1. Mẫu số bỏ **mọi** token ASCII khác âm tiết, không chỉ token giống từ.
2. Nếu mẫu số ≥ 30% token có chữ và hợp lệ / mẫu số < 80%: UNREADABLE_TEXT (`low_syllable_ratio`).
   Đây là 5.2(c); các font mã cũ dừng ở bước này.
3. Tài liệu bị coi là "không phải tiếng Việt viết bằng font đúng" nếu thỏa một trong hai điều kiện:
   - mẫu số < 30% token có chữ, như 5.2(b);
   - **âm tiết có dấu** chiếm < 10% token có chữ. Âm tiết có dấu là token hợp lệ chứa chữ ngoài ASCII: dấu thanh, â ă ê ô ơ ư, đ.

   Tài liệu như vậy chỉ OK nếu ≥ 10% token chữ ASCII là hư từ tiếng Anh (`mostly_english`).
   Danh sách hư từ gồm khoảng 50 từ: the, of, and, to, is…
   Nếu không đạt, ra UNREADABLE_TEXT (`ascii_garbage`).
4. Còn lại: OK.

Kết quả trên mẫu thật là 25 OK, 6 SCANNED_PDF, 1 TOO_LARGE, 1 UNREADABLE_TEXT (S28, `low_syllable_ratio`).

Luật chủ dự án duyệt (P1) khác bản này ở ba điểm: chọn nhánh trước rồi mới xét tỷ lệ hợp lệ; tỷ lệ hư từ tính trên mọi
token chữ thay vì token ASCII; nhánh tiếng Việt thêm điều kiện dính ≤ 2%. Kết quả trên mẫu thật không đổi (mục 9.8).

- Các mẫu phải OK trong bộ D-c (S20, S30, S31, S32, S33) đều OK. Fixture TCVN3 ra UNREADABLE_TEXT; fixture Word và LaTeX ra OK.
- **Cần nói thẳng: trên 33 mẫu thật, bước 3 chưa bao giờ được kích hoạt.**
  - Mẫu số thấp nhất là 46,7% (S20). Tỷ lệ âm tiết có dấu thấp nhất là 14,6% (S28); trong các mẫu đọc được, thấp nhất là 33,5% (S20).
  - Vậy mọi verdict thật đều đến từ bước 2, tức tỷ lệ "không tính ASCII" của M0 với ngưỡng 80%.
- Hư từ tiếng Anh, ngưỡng 10% và chặn "âm tiết có dấu" mới chỉ được kiểm trên chữ tổng hợp (mục 9.5 và unit test).
- **Chưa có mẫu thật chủ yếu tiếng Anh.** Vì vậy yêu cầu "tài liệu chủ yếu tiếng Anh → OK" của D-c
  chưa kiểm được trên dữ liệu thật, với cả 5.2 lẫn phương án thay thế.

### 9.5 Chữ rác ASCII do font hỏng (mô phỏng)

`eval/ascii_garbage.py` lấy 1.529 token của fixture `word_style` và biến đổi theo 4 kiểu font hỏng (có seed, tái lập được).
Sau đó chạy cả hai luật trên kết quả:

| Kiểu biến đổi | 5.2: ASCII giống từ → verdict | Phương án thay thế: mẫu số / âm tiết có dấu → verdict |
|---|---|---|
| Dịch Caesar +3, mất dấu | 23,5% → UNREADABLE | 0,0% / 0,0% → UNREADABLE |
| Hoán vị chữ cái, mất dấu | 60,3% → UNREADABLE | 2,0% / 0,0% → UNREADABLE |
| Mỗi glyph → một chữ ASCII ngẫu nhiên | 59,3% → UNREADABLE | **34,4%** / 0,1% → UNREADABLE |
| Mỗi glyph → một ký tự ASCII in được ngẫu nhiên | 6,1% → UNREADABLE | 4,8% / 0,4% → UNREADABLE |

- **Kiểu thứ ba là lý do có chặn "âm tiết có dấu".**
  - Ở kiểu này, 34% token ngẫu nhiên tình cờ trùng một âm tiết không dấu hợp lệ, nên mẫu số vượt 30%.
  - Không có chặn này thì phương án thay thế cho qua. Biến thể "giữ luật (a) nhưng chỉ xét khi mẫu số < 30%" cũng cho qua.
- **Đây vẫn là danh sách token, chưa phải PDF.** M1 cần fixture PDF thật cho ca này:
  chữ tiếng Việt đi qua ánh xạ glyph → chữ ASCII, in ra bằng ReportLab.

### 9.6 Các phương án cho chủ dự án

Cả ba đều là thay đổi thuật toán lõi (AGENTS 5.7), nên chờ chủ dự án quyết. **Chủ dự án chọn P1 (TẠM), 2026-12-03.**
Ngưỡng mới (10% hư từ, 10% âm tiết có dấu, danh sách hư từ) sẽ vào `config.py` với nhãn TẠM.

| Phương án | Nội dung | 33 mẫu thật | Chữ rác mô phỏng | Rủi ro |
|---|---|---|---|---|
| **P1 (đề xuất)** | Như mục 9.4 | 25 OK, chỉ S28 UNREADABLE; đạt D-c | Loại cả 4 kiểu | Danh sách hư từ chỉ cho tiếng Anh; tài liệu ngôn ngữ khác (Pháp, Nhật…) bị loại |
| **P2 (lệch ít nhất so với 5.2)** | Như P1, nhưng trong nhánh của bước 3 giữ luật (a) "≥ 80% ASCII giống từ" thay cho hư từ | Giống hệt P1 vì nhánh không kích hoạt | Loại cả 4 kiểu (giống từ 6–60%) | Chưa đo trên tài liệu tiếng Anh thật. Tài liệu nhiều code (ở S20, 33% token ASCII khác âm tiết là ký hiệu) có thể dưới 80% và bị loại oan |
| P3 | Giữ 5.2 nguyên văn | 8 OK, 17 mẫu đọc được bị loại; **không đạt D-c** | Loại cả 4 kiểu | Không dùng được |

- **Lý do đề xuất P1:** hư từ đo trực tiếp "đọc như tiếng Anh", và chữ rác chỉ đạt ≤ 0,4%.
  Hư từ chiếm một phần đáng kể token của văn bản tiếng Anh thông thường, dù không phải đa số.
  Đây là ước lượng chung, chưa đo ở dự án này.
- **Lý do không chọn tỷ lệ "giống từ" của P2:** ở tài liệu tiếng Việt, tỷ lệ này dao động 18,8–95,6%,
  trong khi chữ rác đạt khoảng 60%. Khoảng an toàn hẹp hơn.

### 9.7 Chọn extractor sát nút (bước 4)

Theo cách hiểu TẠM trong DECISIONS, "bản tốt hơn" so bằng tỷ lệ hợp lệ thô. Trên 33 mẫu, các mẫu phải chạy lại bằng pdftotext là:

| Mẫu | pdfplumber (`use_text_flow`): thô / không tính ASCII | pdftotext: thô / không tính ASCII | Bản được giữ |
|---|---|---|---|
| S20 | 45,33% / 97,219% | 45,41% / 97,222% | pdftotext, **hơn 0,09 điểm** |
| S30 | 61,5% / 90,6% | 83,8% / 99,5% | pdftotext, hơn 22 điểm |
| S32 | 75,52% / 99,2906% | 72,60% / 99,2925% | pdfplumber |
| S28 | 15,6% / 21,2% | 15,6% / 21,2% | pdfplumber (hòa) |

- **S20 chuyển sang pdftotext chỉ vì hơn 0,09 điểm.** Bản pdftotext không có tên font, nên luật vùng `code` bị tắt
  đúng trên mẫu nhiều code nhất. Code không bị bắt sẽ đi vào so khớp ở M2 dưới dạng `body`.
- **So bằng tỷ lệ không tính ASCII còn tệ hơn**: S32, mẫu dùng để kiểm vùng `code`, cũng sẽ chuyển sang pdftotext
  vì hơn 0,002 điểm.
- **Đề xuất:** chỉ giữ pdftotext khi tỷ lệ thô của nó cao hơn ít nhất 2 điểm (TẠM, đưa vào `config.py`).
  Kết quả: S20 và S32 giữ pdfplumber, S30 vẫn dùng pdftotext.
- Việc này sửa luật "bản tốt hơn" đã duyệt (D-e), nên cần chủ dự án xác nhận (`docs/PLAN.md`, M1, Q6).
- **Đã duyệt (Q6, TẠM), có sửa:** bản duy nhất qua bước 5 được giữ; chỉ khi cả hai cùng qua hoặc cùng trượt mới so lề 2 điểm
  tỷ lệ thô. Kết quả ở mục 9.8.

### 9.8 Mô phỏng lại với luật đã duyệt (Q1 = P1, Q6), 2026-12-03

Script mô phỏng đúng ARCHITECTURE 5.2 sau khi chủ dự án trả lời Q1/Q6:
- bước 4: pdftotext chạy khi hợp lệ thô < 80% hoặc dính > 2%; bản duy nhất qua bước 5 được giữ;
  cùng qua/cùng trượt thì pdftotext cần hơn ≥ 2 điểm tỷ lệ thô;
- bước 5: nhánh `vi` (âm tiết có dấu / `L` ≥ 10% và `D` / `L` ≥ 30%) cần hợp lệ / `D` ≥ 80% và dính / `L` ≤ 2%;
  nhánh `other` cần hư từ / `L` ≥ 10%.

Pdfplumber chạy với `use_text_flow=True`. Bảng đầy đủ (mọi tỷ lệ, cả fixture) ở phụ lục, mục "Quality gates of ARCHITECTURE 5.2 (Q1/Q6)".

**Kết quả: 25 OK, 6 SCANNED_PDF, 1 TOO_LARGE, 1 UNREADABLE_TEXT** (giống phương án 9.4). Bộ D-c trên mẫu thật đạt:

- S20, S30, S31, S32, S33 → OK; S28 → UNREADABLE_TEXT (nhánh `vi`, hợp lệ / `D` 21,2%).
- S30 dùng pdftotext (thô 83,8% so với 61,5%). S20 (45,4% so với 45,3%) và S32 (72,6% so với 75,5%) giữ pdfplumber.
- Các mẫu scan và S26 không đổi so với 9.2.

| Mẫu | Verdict | Extractor | Nhánh | Hợp lệ / `D` | Dính / `L` | Bắt buộc ở gate-check |
|---|---|---|---|---|---|---|
| S01 | SCANNED_PDF (`image_pages`) | - | - | - | - | có |
| S02 | OK | pdfplumber | vi | 99,8% | 0,0% |  |
| S03 | OK | pdfplumber | vi | 99,3% | 0,0% |  |
| S04 | SCANNED_PDF (`no_text_layer`) | - | - | - | - | có |
| S05 | OK | pdfplumber | vi | 99,8% | 0,0% |  |
| S06 | OK | pdfplumber | vi | 96,2% | 1,9% |  |
| S07 | OK | pdfplumber | vi | 99,9% | 0,1% |  |
| S08 | OK | pdfplumber | vi | 99,4% | 0,0% |  |
| S09 | OK | pdfplumber | vi | 100,0% | 0,0% |  |
| S10 | OK | pdfplumber | vi | 99,8% | 0,0% |  |
| S11 | OK | pdfplumber | vi | 95,8% | 1,2% |  |
| S12 | OK | pdfplumber | vi | 99,3% | 0,1% |  |
| S13 | OK | pdfplumber | vi | 99,9% | 0,0% |  |
| S14 | OK | pdfplumber | vi | 100,0% | 0,0% |  |
| S15 | OK | pdfplumber | vi | 99,6% | 0,0% |  |
| S16 | OK | pdfplumber | vi | 98,3% | 0,0% |  |
| S17 | OK | pdfplumber | vi | 99,3% | 0,1% |  |
| S18 | OK | pdfplumber | vi | 99,6% | 0,0% |  |
| S19 | SCANNED_PDF (`no_text_layer`) | - | - | - | - | có |
| S20 | OK | pdfplumber | vi | 97,2% | 0,0% | có |
| S21 | OK | pdfplumber | vi | 96,0% | 0,0% |  |
| S22 | SCANNED_PDF (`image_pages`) | - | - | - | - | có |
| S23 | SCANNED_PDF (`no_text_layer`) | - | - | - | - | có |
| S24 | OK | pdfplumber | vi | 95,5% | 1,8% |  |
| S25 | OK | pdfplumber | vi | 99,4% | 0,0% |  |
| S26 | TOO_LARGE | - | - | - | - | có |
| S27 | OK | pdfplumber | vi | 100,0% | 0,0% |  |
| S28 | UNREADABLE_TEXT (`low_syllable_ratio`) | pdfplumber | vi | 21,2% | 5,6% | có |
| S29 | SCANNED_PDF (`no_text_layer`) | - | - | - | - | có |
| S30 | OK | pdftotext | vi | 99,5% | 0,1% | có |
| S31 | OK | pdfplumber | vi | 100,0% | 0,0% | có |
| S32 | OK | pdfplumber | vi | 99,3% | 0,0% | có |
| S33 | OK | pdfplumber | vi | 100,0% | 0,0% | có |

Nhận xét:

- **Mọi mẫu thật có chữ đi nhánh `vi`**, kể cả S20 (âm tiết có dấu 33,4%, `D` / `L` 46,6%) và S28 (14,6%, 73,5%).
  Nhánh `other` và ngưỡng hư từ 10% chưa được kiểm trên mẫu thật nào (chờ Q4).
- **Chỉ 4 mẫu chạy pdftotext**: S20, S28, S30, S32 (hợp lệ thô < 80%). Không mẫu nào chạy vì dính.
- **Tỷ lệ dính với `use_text_flow=True` cao hơn lần đo M0** (`use_text_flow=False`): S06 1,9% (trước 1,0%), S24 1,8% (trước 0,8%).
  - Hai mẫu này sát ngưỡng 2%. Nếu vượt, pdftotext sẽ chạy (bản pdftotext của cả hai có 0,0% dính), qua bước 5 và được giữ.
    Verdict không đổi, chỉ đổi extractor.
  - Điều kiện "dính ≤ 2%" của nhánh `vi` (DECISIONS, diễn giải Q1) không đổi verdict mẫu nào: S28 đã trượt vì tỷ lệ hợp lệ.
- **Hạn chế của P1: rác ASCII trộn với chữ tiếng Việt đọc được.** Spike lấy chữ của fixture `word_style`,
  giữ nguyên một phần token đầu (bìa, mục lục, chương 1, như phần đầu dùng font đúng), biến phần còn lại thành rác:

  | Kiểu rác | Giữ nguyên 0% | 20% | 30% | 50% |
  |---|---|---|---|---|
  | Dịch Caesar +3, mất dấu | UNREADABLE | UNREADABLE | UNREADABLE | UNREADABLE |
  | Hoán vị chữ cái, mất dấu | UNREADABLE | UNREADABLE | UNREADABLE | UNREADABLE |
  | Mỗi glyph → một chữ ASCII ngẫu nhiên | UNREADABLE | UNREADABLE | **OK** (nhánh `vi`, hợp lệ / `D` 93,8%) | UNREADABLE |
  | Mỗi glyph → một ký tự ASCII in được ngẫu nhiên | UNREADABLE | UNREADABLE | UNREADABLE | **OK** (nhánh `vi`, 96,6%) |

  - Lý do: ở nhánh `vi`, token rác ASCII ra khỏi mẫu số `D`; token rác tình cờ trùng âm tiết không dấu lại là âm tiết hợp lệ.
    Khi phần chữ đúng đủ 10% âm tiết có dấu và `D` / `L` ≥ 30%, tài liệu qua cổng dù phần lớn thân bài là rác.
  - Kết quả không đơn điệu theo phần giữ nguyên (30% OK nhưng 50% trượt với chữ ngẫu nhiên) vì phần nào bị biến thành rác thay đổi
    `D` / `L` (ví dụ dấu chấm dẫn của mục lục thành chữ). Bảng đầy đủ ở phụ lục, mục cuối.
  - Số trang có tỷ lệ hợp lệ < 80% (stats của Q1, điểm 7) cũng không thấy trang rác ASCII, cùng lý do.
  - Đây là ca "một phần font hỏng", chưa gặp trên 33 mẫu thật. Sửa nó là thay đổi thuật toán lõi: chờ chủ dự án quyết (báo cáo M1).
  - **Đã quyết 2026-12-04:** không sửa trong M1 (rác lọt cổng chỉ gây bỏ sót, không gây báo trùng oan). M2 làm cổng theo trang:
    trang trượt ngưỡng bị loại khỏi so trùng và được đếm vào kết quả; thêm fixture trộn trang rác với trang tốt.

### 9.9 Fixture của cổng chất lượng (M1 task 6), đo bằng cổng của engine

Ngày đo: 2026-12-03. Cổng thật `extract_checked` (`engine/extract/quality.py`, có pdftotext `-bbox-layout`) chạy trong Docker
trên 14 fixture của `tests/fixtures/make_pdfs.py`. Số đo *thử tay* (script tạm); `make gate-check` (task 10) sẽ in lại.
Các tính chất chính có test: `tests/unit/test_make_pdfs.py` (thành phần) và `tests/unit/test_quality_gate.py` (verdict, lý do, nhánh).
Tỷ lệ theo bảng ARCHITECTURE 5.2; "thành phần" là tỷ lệ token của truth thuộc dòng rác / tiếng Anh / code.

| fixture | trang | verdict | lý do | nhánh | extractor (bản kia: tỷ lệ thô) | thô | D/L | có dấu/L | hợp lệ/D | hư từ/L | trang không chữ | thành phần |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| word_style | 9 | OK | - | vi | pdfplumber | 96,3% | 96,3% | 87,1% | 100,0% | 0,5% | 0 | - |
| latex_style | 9 | OK | - | vi | pdfplumber | 96,3% | 96,3% | 87,1% | 100,0% | 0,5% | 0 | - |
| figure_heavy | 10 | OK | - | vi | pdfplumber | 98,1% | 98,1% | 88,4% | 100,0% | 0,4% | 4 | - |
| blank_40 | 10 | OK | - | vi | pdfplumber | 98,3% | 98,3% | 88,8% | 100,0% | 0,2% | 4 | - |
| blank_pages | 10 | SCANNED_PDF | no_text_layer | - | - | - | - | - | - | - | 8 | - |
| scanned | 3 | SCANNED_PDF | image_pages | - | - | - | - | - | - | - | 3 | - |
| vector_text | 3 | SCANNED_PDF | no_text_layer | - | - | - | - | - | - | - | 3 | - |
| legacy_tcvn3 | 2 | UNREADABLE_TEXT | low_syllable_ratio | vi | pdfplumber (pdftotext: 29,3%) | 29,3% | 92,6% | 17,1% | 31,6% | 0,4% | 0 | - |
| ascii_garbage | 2 | UNREADABLE_TEXT | not_vietnamese_or_english | other | pdfplumber (pdftotext: 3,9%) | 3,9% | 3,9% | 0,0% | 100,0% | 0,5% | 0 | rác 100% |
| garbage_english | 4 | UNREADABLE_TEXT | not_vietnamese_or_english | other | pdfplumber (pdftotext: 6,4%) | 6,4% | 6,4% | 0,0% | 100,0% | **6,1%** | 0 | rác 81,9%, tiếng Anh 18,1% |
| english | 2 | OK | - | **vi** | pdfplumber (pdftotext: 37,7%) | 37,7% | 37,7% | 11,9% | 100,0% | 40,3% | 0 | tiếng Anh 86,7% |
| code_heavy | 2 | OK | - | vi | pdfplumber (pdftotext: 77,2%) | 77,2% | 77,2% | 69,1% | 100,0% | 2,7% | 0 | code 28,5% |
| encrypted | 1 | ENCRYPTED_PDF | password_required | - | - | - | - | - | - | - | - | - |
| owner_password | 1 | OK | - | vi | pdfplumber | 95,3% | 95,3% | 86,8% | 100,0% | 0,4% | 0 | - |

- Mọi fixture ra đúng verdict, lý do và số trang không chữ ghi trong truth.
- **`garbage_english`: tỷ lệ hư từ 6,1%, ngưỡng 10%, lề 3,9 điểm.** Thân bài rác chiếm 81,9% token (yêu cầu ≥ 80%).
  Fixture không được chỉnh để nới lề (PLAN M1). Khoảng một phần ba token của phần tiếng Anh thật (abstract + 4 tài liệu tham khảo) là hư từ;
  nếu phần tiếng Anh chiếm khoảng 30% token thay vì 18%, tài liệu sẽ qua cổng dù 70% là rác.
- **`english` rơi vào nhánh `vi`, không phải `other`.** Tóm tắt tiếng Việt chiếm 13% token, đủ để âm tiết có dấu đạt 11,9% `L` (ngưỡng 10%).
  Từ tiếng Anh trùng dạng âm tiết (`the`, `a`, `to`, `in`, `be`…) nằm trong `D`, nên `D` / `L` = 37,7% (ngưỡng 30%).
  Tài liệu vẫn qua vì token ASCII không bao giờ là "không hợp lệ" (hợp lệ / `D` = 100%).
  Nhánh `other` với tài liệu đạt chỉ có unit test; cần PDF tiếng Anh thật (Q4) để đo.
- `code_heavy`: tỷ lệ thô 77,2% < 80% làm pdftotext chạy; hai bản cùng qua, pdftotext không hơn 2 điểm, nên giữ pdfplumber (có font cho vùng `code`).
- `legacy_tcvn3`: chữ hoa có dấu không có trong bảng mã TCVN3 của fixture nên vẫn là Unicode, đủ 17,1% âm tiết có dấu: nhánh `vi`, trượt vì tỷ lệ hợp lệ.
- `owner_password`: pdfplumber và pdftotext (poppler 25.03) đều đọc được file chỉ có owner password (cấm copy); poppler bỏ qua quyền copy.

### 9.10 pdftotext `-bbox-layout` tách mảnh từ (M1, sửa ở `poppler.py`)

Ngày đo: 2026-12-03, poppler 25.03 trong Docker. Script tạm, không commit.

**Vấn đề.** Spike ở 9.8 đọc pdftotext ở chế độ chữ thường (không có bbox). Engine dùng `pdftotext -bbox-layout`.
Ở chế độ này, poppler có thể ghi một từ thành nhiều `<word>` sát nhau (khoảng cách ≈ 0 hoặc âm).
Chế độ chữ thường thì nối các mảnh đó lại. Khi không gộp mảnh, cổng của engine trên S30 có:
pdftotext 56,5% tỷ lệ thô, pdfplumber 61,5%. Kết quả là engine giữ pdfplumber, trái với 9.8 và yêu cầu của PLAN.

**Đo khoảng cách giữa hai từ liền kề trên một dòng**, tính bằng (x0 từ sau − x1 từ trước) / chiều cao từ trước:

- S30: 9.637 trên 22.848 cặp (42%) có khoảng cách ≤ 0,05. Khoảng trắng thật tập trung từ 0,18 trở lên.
- S06: hình dạng tương tự, khoảng trắng thật ở 0,20–0,23.
- S31: chỉ có khoảng trắng thật.

**Tỷ lệ thô của bản pdftotext khi gộp hai từ có khoảng cách ≤ ngưỡng:**

| Mẫu | chữ thường (spike 9.8) | không gộp | ≤ 0 | ≤ 0,02 | ≤ 0,05 | ≤ 0,1 | ≤ 0,15 |
|---|---|---|---|---|---|---|---|
| S30 | 83,8% | 56,5% | 71,4% | 81,0% | 86,1% | 87,9% | 88,0% |
| S06 | 86,6% | - | - | 85,4% | 88,4% | 89,5% | 90,9% |
| S31 | 90,2% | 90,1% | không đổi | không đổi | không đổi | không đổi | không đổi |

**Sửa.** `poppler.parse_bbox_layout` gộp hai từ liền kề trên một dòng khi:

- khoảng cách ≤ `extraction.pdftotext_join_gap` × chiều cao từ trước (mặc định 0,1, TẠM);
- chồng lấn không quá một lần chiều cao.

Bbox của từ gộp là hợp của các bbox, nên highlight vẫn phủ đủ từ. 0,1 nằm giữa hai cụm (mảnh ≤ 0,05, khoảng trắng ≥ 0,18).

**Cổng của engine sau khi sửa** (bộ D-c):

| Mẫu | Verdict | Extractor giữ | thô (giữ) | thô (bản kia) |
|---|---|---|---|---|
| S30 | OK | pdftotext | 87,9% | pdfplumber 61,5% |
| S20 | OK | pdfplumber | 45,3% | pdftotext 45,3% |
| S32 | OK | pdfplumber | 75,5% | pdftotext 72,8% |
| S28 | UNREADABLE_TEXT (`low_syllable_ratio`) | pdfplumber | 15,6% | pdftotext 15,6% |
| S31 | OK | pdfplumber | 90,1% | (không chạy; nếu chạy: 90,1%) |

- **S06 và S24 (sát ngưỡng dính 2%, mục 9.8)**: bản pdftotext gộp mảnh đạt 89,5% và 92,0% tỷ lệ thô,
  so với 82,9% và 82,6% của pdfplumber. Nếu tỷ lệ dính vượt 2%, pdftotext sẽ chạy và được giữ.
  Verdict không đổi, chỉ đổi extractor (bản pdftotext không có font: luật vùng `code` tắt).
- Fixture tổng hợp (ReportLab) không có mảnh từ: các test Docker của cổng không đổi kết quả.

## 10. Cổng của engine trên 33 mẫu (`make gate-check`, M1 task 10)

Ngày chạy: 2026-12-03, Docker image (poppler 25.03), sau khi gộp mảnh từ của pdftotext (9.10).
Script: `eval/gate_check.py`; mong đợi: `eval/expected_gates.tsv` (commit, chỉ có mã mẫu); bảng dưới lấy từ `eval/out/gate_check.md`.

2026-12-04: spike bỏ đường pdftotext khỏi phần mô phỏng cổng (chủ dự án); verdict và extractor chuẩn là số của mục này (`make gate-check`), mục 9.8 và phụ lục là số lịch sử.

**Từ M1, số của mục này là số của engine và là số chuẩn.** Mục 9.8 là mô phỏng bằng spike. Spike đọc pdftotext ở chế độ chữ thường,
không phải `-bbox-layout` như engine. Hai nguồn khác nhau ở mẫu giữ pdftotext: S30 có thô 83,8% trong spike, 87,9% trong engine.

**Kết quả: exit 0.** 13 mẫu bắt buộc khớp hết (verdict, lý do, extractor ở S20/S30/S32). 20 mẫu không bắt buộc ra OK như mô phỏng 9.8.
15 lần chạy fixture (14 fixture, thêm `encrypted` mở bằng mật khẩu) khớp truth.

- Verdict 33 mẫu giống mô phỏng 9.8: 25 OK, 6 SCANNED_PDF, 1 TOO_LARGE (`file_too_large`), 1 UNREADABLE_TEXT.
- Chỉ S30 giữ pdftotext. S20 (cả hai bản 45,3%), S28 (cả hai 15,6%) và S32 (75,5% so với 72,8%) giữ pdfplumber.
- S06 và S24 vẫn sát ngưỡng dính (1,9% và 1,8%; xem 9.10 nếu vượt).
- S11 có 4 trang tỷ lệ hợp lệ < 80% và S20 có 12. Cả hai vẫn qua cổng; số này chỉ là stats.
- Thời gian ở cột `s` là trích xuất + cổng (gồm pdftotext khi chạy), đo trong Docker trên ổ mount từ Windows.

#### Mẫu thật

| ID | Bắt buộc | Mong đợi | Verdict | Lý do | Nhánh | Extractor (bản kia: thô) | Thô | D/L | Có dấu/L | Hợp lệ/D | Dính/L | Hư từ/L | Trang | Trang không chữ | Trang hợp lệ < 80% | s | Kết quả |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S01 | có | SCANNED_PDF (image_pages) | SCANNED_PDF | image_pages | - | - | - | - | - | - | - | - | 32 | 32 | - | 0,2 | ok |
| S02 |  | OK | OK | - | vi | pdfplumber | 92,0% | 92,1% | 82,5% | 99,8% | 0,0% | 0,1% | 37 | 6 | 0 | 1,1 | ok |
| S03 |  | OK | OK | - | vi | pdfplumber | 88,0% | 88,6% | 80,1% | 99,3% | 0,0% | 0,3% | 41 | 16 | 0 | 0,6 | ok |
| S04 | có | SCANNED_PDF (no_text_layer) | SCANNED_PDF | no_text_layer | - | - | - | - | - | - | - | - | 22 | 22 | - | 0,1 | ok |
| S05 |  | OK | OK | - | vi | pdfplumber | 82,9% | 83,0% | 73,0% | 99,8% | 0,0% | 0,7% | 40 | 0 | 0 | 2,7 | ok |
| S06 |  | OK | OK | - | vi | pdfplumber | 82,9% | 86,1% | 73,1% | 96,2% | 1,9% | 0,9% | 94 | 3 | 0 | 5,0 | ok |
| S07 |  | OK | OK | - | vi | pdfplumber | 94,2% | 94,4% | 84,6% | 99,9% | 0,1% | 0,3% | 99 | 19 | 0 | 5,6 | ok |
| S08 |  | OK | OK | - | vi | pdfplumber | 97,3% | 97,9% | 85,5% | 99,4% | 0,0% | 0,5% | 28 | 2 | 0 | 0,7 | ok |
| S09 |  | OK | OK | - | vi | pdfplumber | 88,6% | 88,6% | 80,0% | 100,0% | 0,0% | 2,9% | 59 | 4 | 0 | 2,2 | ok |
| S10 |  | OK | OK | - | vi | pdfplumber | 88,3% | 88,5% | 79,7% | 99,8% | 0,0% | 0,0% | 33 | 3 | 0 | 1,3 | ok |
| S11 |  | OK | OK | - | vi | pdfplumber | 88,9% | 92,9% | 75,5% | 95,8% | 1,2% | 0,2% | 49 | 3 | 4 | 2,0 | ok |
| S12 |  | OK | OK | - | vi | pdfplumber | 93,8% | 94,5% | 83,6% | 99,3% | 0,1% | 0,8% | 37 | 0 | 0 | 1,0 | ok |
| S13 |  | OK | OK | - | vi | pdfplumber | 95,3% | 95,4% | 87,2% | 99,9% | 0,0% | 1,6% | 77 | 3 | 0 | 2,1 | ok |
| S14 |  | OK | OK | - | vi | pdfplumber | 98,7% | 98,7% | 86,6% | 100,0% | 0,0% | 0,2% | 17 | 9 | 0 | 0,3 | ok |
| S15 |  | OK | OK | - | vi | pdfplumber | 88,3% | 88,6% | 77,1% | 99,6% | 0,0% | 1,6% | 237 | 4 | 0 | 6,6 | ok |
| S16 |  | OK | OK | - | vi | pdfplumber | 94,8% | 96,4% | 84,3% | 98,3% | 0,0% | 0,2% | 49 | 0 | 0 | 2,1 | ok |
| S17 |  | OK | OK | - | vi | pdfplumber | 83,2% | 83,8% | 73,7% | 99,3% | 0,1% | 0,9% | 76 | 6 | 0 | 3,2 | ok |
| S18 |  | OK | OK | - | vi | pdfplumber | 93,6% | 94,0% | 85,8% | 99,6% | 0,0% | 0,0% | 77 | 29 | 0 | 2,7 | ok |
| S19 | có | SCANNED_PDF (no_text_layer) | SCANNED_PDF | no_text_layer | - | - | - | - | - | - | - | - | 30 | 30 | - | 0,1 | ok |
| S20 | có | OK pdfplumber | OK | - | vi | pdfplumber (45,3%) | 45,3% | 46,6% | 33,4% | 97,2% | 0,0% | 5,6% | 118 | 2 | 12 | 5,2 | ok |
| S21 |  | OK | OK | - | vi | pdfplumber | 86,7% | 90,4% | 76,7% | 96,0% | 0,0% | 0,3% | 48 | 4 | 0 | 2,4 | ok |
| S22 | có | SCANNED_PDF (image_pages) | SCANNED_PDF | image_pages | - | - | - | - | - | - | - | - | 35 | 35 | - | 0,1 | ok |
| S23 | có | SCANNED_PDF (no_text_layer) | SCANNED_PDF | no_text_layer | - | - | - | - | - | - | - | - | 83 | 83 | - | 0,2 | ok |
| S24 |  | OK | OK | - | vi | pdfplumber | 82,6% | 86,4% | 71,0% | 95,5% | 1,8% | 0,5% | 59 | 5 | 0 | 2,5 | ok |
| S25 |  | OK | OK | - | vi | pdfplumber | 84,0% | 84,5% | 70,5% | 99,4% | 0,0% | 2,6% | 88 | 0 | 0 | 3,5 | ok |
| S26 | có | TOO_LARGE | TOO_LARGE | file_too_large | - | - | - | - | - | - | - | - | - | - | - | 0,0 | ok |
| S27 |  | OK | OK | - | vi | pdfplumber | 93,9% | 93,9% | 82,6% | 100,0% | 0,0% | 0,6% | 53 | 5 | 0 | 1,6 | ok |
| S28 | có | UNREADABLE_TEXT (low_syllable_ratio) | UNREADABLE_TEXT | low_syllable_ratio | vi | pdfplumber (15,6%) | 15,6% | 73,5% | 14,6% | 21,2% | 5,6% | 0,0% | 150 | 0 | 150 | 10,0 | ok |
| S29 | có | SCANNED_PDF (no_text_layer) | SCANNED_PDF | no_text_layer | - | - | - | - | - | - | - | - | 62 | 62 | - | 0,2 | ok |
| S30 | có | OK pdftotext | OK | - | vi | pdftotext (61,5%) | 87,9% | 88,2% | 77,8% | 99,7% | 0,0% | 0,5% | 81 | 0 | 0 | 7,4 | ok |
| S31 | có | OK | OK | - | vi | pdfplumber | 90,1% | 90,1% | 80,7% | 100,0% | 0,0% | 0,6% | 90 | 3 | 0 | 3,2 | ok |
| S32 | có | OK pdfplumber | OK | - | vi | pdfplumber (72,8%) | 75,5% | 76,1% | 65,6% | 99,3% | 0,0% | 0,5% | 48 | 3 | 0 | 1,7 | ok |
| S33 | có | OK | OK | - | vi | pdfplumber | 91,9% | 92,0% | 82,5% | 100,0% | 0,0% | 0,1% | 51 | 0 | 0 | 3,9 | ok |

#### Fixture tổng hợp

| ID | Bắt buộc | Mong đợi | Verdict | Lý do | Nhánh | Extractor (bản kia: thô) | Thô | D/L | Có dấu/L | Hợp lệ/D | Dính/L | Hư từ/L | Trang | Trang không chữ | Trang hợp lệ < 80% | s | Kết quả |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ascii_garbage | có | UNREADABLE_TEXT (not_vietnamese_or_english) | UNREADABLE_TEXT | not_vietnamese_or_english | other | pdfplumber (3,9%) | 3,9% | 3,9% | 0,0% | 100,0% | 0,0% | 0,5% | 2 | 0 | 0 | 0,1 | ok |
| blank_40 | có | OK | OK | - | vi | pdfplumber | 98,3% | 98,3% | 88,8% | 100,0% | 0,0% | 0,2% | 10 | 4 | 0 | 0,1 | ok |
| blank_pages | có | SCANNED_PDF (no_text_layer) | SCANNED_PDF | no_text_layer | - | - | - | - | - | - | - | - | 10 | 8 | - | 0,1 | ok |
| code_heavy | có | OK | OK | - | vi | pdfplumber (77,2%) | 77,2% | 77,2% | 69,1% | 100,0% | 0,0% | 2,7% | 2 | 0 | 0 | 0,1 | ok |
| encrypted | có | ENCRYPTED_PDF (password_required) | ENCRYPTED_PDF | password_required | - | - | - | - | - | - | - | - | - | - | - | 0,0 | ok |
| encrypted+pw | có | OK | OK | - | vi | pdfplumber | 95,3% | 95,3% | 86,8% | 100,0% | 0,0% | 0,4% | 1 | 0 | 0 | 0,0 | ok |
| english | có | OK | OK | - | vi | pdfplumber (37,7%) | 37,7% | 37,7% | 11,9% | 100,0% | 0,0% | 40,3% | 2 | 0 | 0 | 0,1 | ok |
| figure_heavy | có | OK | OK | - | vi | pdfplumber | 98,1% | 98,1% | 88,4% | 100,0% | 0,0% | 0,4% | 10 | 4 | 0 | 0,1 | ok |
| garbage_english | có | UNREADABLE_TEXT (not_vietnamese_or_english) | UNREADABLE_TEXT | not_vietnamese_or_english | other | pdfplumber (6,4%) | 6,4% | 6,4% | 0,0% | 100,0% | 0,0% | 6,1% | 4 | 0 | 0 | 0,1 | ok |
| latex_style | có | OK | OK | - | vi | pdfplumber | 96,3% | 96,3% | 87,1% | 100,0% | 0,0% | 0,5% | 9 | 0 | 0 | 0,2 | ok |
| legacy_tcvn3 | có | UNREADABLE_TEXT (low_syllable_ratio) | UNREADABLE_TEXT | low_syllable_ratio | vi | pdfplumber (29,3%) | 29,3% | 92,6% | 17,1% | 31,6% | 6,6% | 0,4% | 2 | 0 | 2 | 0,1 | ok |
| owner_password | có | OK | OK | - | vi | pdfplumber | 95,3% | 95,3% | 86,8% | 100,0% | 0,0% | 0,4% | 1 | 0 | 0 | 0,0 | ok |
| scanned | có | SCANNED_PDF (image_pages) | SCANNED_PDF | image_pages | - | - | - | - | - | - | - | - | 3 | 3 | - | 0,0 | ok |
| vector_text | có | SCANNED_PDF (no_text_layer) | SCANNED_PDF | no_text_layer | - | - | - | - | - | - | - | - | 3 | 3 | - | 0,7 | ok |
| word_style | có | OK | OK | - | vi | pdfplumber | 96,3% | 96,3% | 87,1% | 100,0% | 0,0% | 0,5% | 9 | 0 | 0 | 0,1 | ok |

## 11. Ký tự thay thế của font cũ (M2, sau mốc 1)

Ngày chạy: 2026-12-04, Docker image. Chủ dự án duyệt: `ƣ` (U+01A3) → `ư`, `Ƣ` (U+01A2) → `Ư` ở chuẩn hóa và ở cổng, một bảng chung
(`quality.LEGACY_CHARS`). `make check` trên S20, S12 cho thấy S21 viết `ư` bằng `ƣ` (findings/check-local.md mục 2.6).

### 11.1 gate-check trước và sau

`make gate-check`: exit 0, 48 tài liệu, **verdict của mọi mẫu không đổi**. Chỉ 3 mẫu đổi tỷ lệ:

| Mẫu | Thô | Có dấu / L | Hợp lệ / D | Verdict |
|---|---|---|---|---|
| S21 trước | 86,7% | 76,7% | 96,0% | OK |
| S21 sau | 89,9% | 79,9% | 99,5% | OK |
| S11 trước → sau | 88,9% → 89,1% | 75,5% → 75,7% | 95,8% → 96,0% | OK |
| S28 trước → sau | 15,6% → 15,9% | 14,6% → 14,9% | 21,2% → 21,6% | UNREADABLE_TEXT |

### 11.2 Quét ký tự (`make char-scan`, `eval/char_scan.py`)

Trên 25 mẫu qua cổng, đếm trên chữ của bản trích xuất được giữ (trước chuẩn hóa, trước khi thay ký tự), mọi ký tự không phải ASCII in được,
khoảng trắng, chữ tiếng Việt dựng sẵn (12 nguyên âm × 6 thanh, `đ`, cả hoa/thường) hay dấu câu thông dụng (`“ ” ‘ ’ – — … • · « » ° × → ≤ ≥`).
Script chỉ in mã Unicode, tên, loại và số lần.

| Mã | Tên Unicode | Loại | Số lần | Số mẫu | Nhận xét |
|---|---|---|---|---|---|
| U+E000, U+E001, U+E002, U+E003 | (vùng riêng, PUA) | Co | 475, 174, 274, 2 | 16, 10, 5, 1 | Glyph bullet/ký hiệu của font Symbol/Wingdings. `normalize.py` đã bỏ ký tự PUA |
| U+F0B7 | (PUA) | Co | 62 | 1 (S33) | Bullet của font Symbol trong Word. Đã bỏ như trên |
| **U+01A3** | LATIN SMALL LETTER OI | Ll | 256 | 3 (S21 241, S11 14, S05 1) | **Đã có trong bảng** (`ư`) |
| **U+01A2** | LATIN CAPITAL LETTER OI | Lu | 8 | 1 (S21) | **Đã có trong bảng** (`Ư`) |
| **U+00D0** | LATIN CAPITAL LETTER ETH | Lu | 1 | 1 (S21) | **Đề xuất thêm vào bảng: `Ð` → `Đ` (U+0110).** Cùng mẫu S21, cùng kiểu chuyển mã cũ: `Ð` trông giống `Đ` nhưng là chữ khác |
| U+2212 | MINUS SIGN | Sm | 48 | 5 | Dấu trừ toán học; bị bỏ như dấu câu ở hai đầu token |
| U+25AA, U+25CF, U+27A2, U+2B25, U+1F660, U+1F56E, U+1F662 | ký hiệu bullet/mũi tên | So | 61, 40, 19, 16, 1, 1, 1 | 1 mỗi ký tự | Bullet. Không ảnh hưởng token chữ |
| U+2012 | FIGURE DASH | Pd | 21 | 1 (S24) | Gạch ngang. Không phải chữ |
| U+2225, U+2208, U+2229, U+2206, U+2194, U+00B1 | ký hiệu toán | Sm | 16, 2, 1, 1, 1, 4 | 1–2 | Công thức (S31, S32, S21) |
| U+FF1A | FULLWIDTH COLON | Po | 5 | 1 (S14) | Dấu hai chấm toàn khổ. Không phải chữ |
| U+0300 | COMBINING GRAVE ACCENT | Mn | 3 | 1 (S30, pdftotext) | Dấu huyền tổ hợp không ghép được với ký tự trước sau NFC. 3 lần, chưa xử lý |
| U+00FC | LATIN SMALL LETTER U WITH DIAERESIS | Ll | 1 | 1 (S31) | `ü` thật (tên riêng tiếng nước ngoài), không phải ký tự thay thế |

- Ngoài U+01A3 / U+01A2, **chỉ có một ứng viên ký tự thay thế: U+00D0 (`Ð`) → `Đ`**, 1 lần ở S21. Chưa thêm, chờ chủ dự án duyệt.
- **Cập nhật 2026-12-04:** chủ dự án duyệt `Ð` (U+00D0) → `Đ` và `ð` (U+00F0) → `đ`; đã thêm vào `LEGACY_CHARS` (`PIPELINE_VERSION` m2.4). `make gate-check` thoát 0, mọi cột trừ thời gian giống hệt lần trước (1 ký tự ở S21 không đổi tỷ lệ ở độ phân giải 0,1%).
- **U+0300 ở S30:** chuẩn hóa áp NFC ngay bước đầu (`clean_word` → `fix_legacy_chars` thay ký tự rồi NFC; cổng cũng NFC trong `clean`). 3 lần còn lại là 3 "từ" dài 1 ký tự chỉ gồm dấu huyền (trang 12–13, pdftotext), không có ký tự gốc trước nó nên NFC không ghép được. Bỏ qua, theo chủ dự án.
- Các kiểu thay thế khác của VNI/TCVN (ví dụ chữ có dấu thành ký tự Latin-1 như `ð`, `õ`, `ã` sai vị trí) không xuất hiện trên 25 mẫu:
  chữ Latin-1 tiếng Việt hợp lệ được tính là chữ chuẩn, nên ca "dùng nhầm một chữ Việt hợp lệ" không thấy được bằng cách quét này.

## Phụ lục: bảng số do script sinh ra (lần chạy sau Q1/Q6, 33 mẫu)

Dán nguyên văn từ `eval/out/extraction_tables.md`. Bảng của lần chạy M0 (30 mẫu) nằm trong file này ở commit `eefbefd`;
bảng có luật (a) cũ và phương án 9.4 ở commit `f7084cd`.

First rules: near-empty page < 50 chars; SCANNED_PDF > 30% near-empty pages; UNREADABLE_TEXT < 80% valid; GLUED > 2%; pdfplumber x_tolerance=1.5 without text flow; pdftotext version 25.03.0.
ARCHITECTURE 5.2 (Q1/Q6): scan-like page = near-empty with images >= 80%; SCANNED_PDF if scan-like > 30% or near-empty > 70%; pdfplumber use_text_flow=True; pdftotext runs when raw valid / L < 80% or glued / L > 2%; Vietnamese branch if accented / L >= 10% and D / L >= 30%, OK if valid / D >= 80% and glued / L <= 2%; other branch OK if function words / L >= 10%; the extraction that passes is kept, if both or neither pass pdftotext needs raw valid +2 points. L = letter tokens (a letter, no digit); D = L - ASCII tokens that are not syllables.
Producers of the real samples: Skia/PDF m158 x30, MiKTeX-dvipdfmx (20260404); modified usi x1, xdvipdfmx (20250410) x1, www.ilovepdf.com x1

### Real samples: one row per document

| ID | pages | MB | near-empty | image-only | scan-like | tokens (plumber) | valid | valid excl. ASCII | ASCII other | glued | invalid | tokens (poppler) | valid (poppler) | glued (poppler) | agreement | repeated lines | verdict plumber strict / lenient / poppler | s plumber / poppler |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S01 | 32 | 8.9 | 32 | 32 | 32 | 2 | - | - | - | - | - | 2 | - | - | 100.0% | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.1 / 0.1 |
| S02 | 37 | 3.5 | 6 | 5 | 1 | 4,024 | 91.2% | 99.8% | 8.6% | 0.0% | 0.2% | 3,989 | 92.0% | 0.0% | 98.7% | 0 | OK / OK / OK | 1.0 / 0.4 |
| S03 | 41 | 0.9 | 16 | 7 | 0 | 1,477 | 86.0% | 99.3% | 13.4% | 0.0% | 0.6% | 1,446 | 87.7% | 0.0% | 95.4% | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.6 / 0.3 |
| S04 | 22 | 0.2 | 22 | 1 | 0 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.0 / 0.0 |
| S05 | 40 | 2.9 | 0 | 0 | 0 | 9,503 | 82.6% | 99.8% | 17.2% | 0.0% | 0.2% | 9,457 | 82.9% | 0.0% | 99.2% | 0 | OK / OK / OK | 2.8 / 0.6 |
| S06 | 94 | 9.6 | 3 | 3 | 0 | 15,508 | 84.7% | 97.3% | 12.9% | 1.0% | 1.4% | 15,705 | 86.6% | 0.0% | 90.7% | 2 | OK / OK / OK | 4.7 / 1.7 |
| S07 | 99 | 12.4 | 19 | 19 | 19 | 10,013 | 94.2% | 99.9% | 5.7% | 0.1% | 0.1% | 9,970 | 94.2% | 0.1% | 99.7% | 0 | OK / OK / OK | 5.2 / 7.9 |
| S08 | 28 | 3.9 | 2 | 2 | 0 | 2,375 | 97.0% | 99.4% | 2.4% | 0.0% | 0.6% | 2,393 | 97.2% | 0.0% | 97.9% | 0 | OK / OK / OK | 0.6 / 0.2 |
| S09 | 59 | 3.7 | 4 | 2 | 0 | 7,129 | 85.7% | 99.9% | 14.2% | 0.0% | 0.1% | 6,813 | 88.6% | 0.0% | 93.2% | 0 | OK / OK / OK | 2.1 / 0.6 |
| S10 | 33 | 3.5 | 3 | 2 | 0 | 4,212 | 83.7% | 99.4% | 15.8% | 0.0% | 0.5% | 4,002 | 88.3% | 0.0% | 92.0% | 1 | OK / OK / OK | 1.1 / 0.3 |
| S11 | 49 | 4.6 | 3 | 3 | 1 | 8,226 | 86.7% | 95.6% | 9.4% | 1.2% | 2.7% | 7,983 | 89.0% | 1.2% | 95.6% | 0 | OK / OK / OK | 1.8 / 0.6 |
| S12 | 37 | 3.6 | 0 | 0 | 0 | 4,510 | 93.8% | 99.3% | 5.5% | 0.1% | 0.6% | 4,524 | 93.9% | 0.1% | 98.1% | 0 | OK / OK / OK | 1.0 / 0.4 |
| S13 | 77 | 10.2 | 3 | 2 | 0 | 8,691 | 95.2% | 99.9% | 4.7% | 0.0% | 0.1% | 8,680 | 95.4% | 0.0% | 99.6% | 1 | OK / OK / OK | 1.8 / 0.8 |
| S14 | 17 | 0.2 | 9 | 0 | 0 | 1,305 | 98.7% | 100.0% | 1.3% | 0.0% | 0.0% | 1,306 | 98.7% | 0.0% | 99.9% | 1 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.3 / 0.1 |
| S15 | 237 | 12.5 | 4 | 4 | 0 | 31,295 | 88.0% | 99.6% | 11.6% | 0.0% | 0.3% | 29,749 | 91.8% | 0.1% | 91.5% | 0 | OK / OK / OK | 6.2 / 3.3 |
| S16 | 49 | 4.5 | 0 | 0 | 0 | 8,848 | 87.1% | 95.3% | 8.6% | 0.0% | 4.3% | 8,382 | 94.7% | 0.0% | 88.6% | 3 | OK / OK / OK | 1.9 / 0.5 |
| S17 | 76 | 7.3 | 6 | 1 | 0 | 13,428 | 82.5% | 98.9% | 16.7% | 0.1% | 0.7% | 12,692 | 87.0% | 0.2% | 93.5% | 0 | OK / OK / OK | 3.0 / 0.8 |
| S18 | 77 | 7.8 | 29 | 27 | 0 | 9,125 | 80.4% | 98.5% | 18.4% | 0.2% | 1.0% | 7,878 | 93.6% | 0.0% | 78.2% | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 2.3 / 0.6 |
| S19 | 30 | 0.1 | 30 | 1 | 1 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.1 / 0.0 |
| S20 | 118 | 4.4 | 2 | 1 | 0 | 10,201 | 45.2% | 97.2% | 53.5% | 0.0% | 1.3% | 10,172 | 45.4% | 0.0% | 99.4% | 2 | UNREADABLE_TEXT / OK / UNREADABLE_TEXT | 3.0 / 1.1 |
| S21 | 48 | 3.4 | 4 | 4 | 0 | 8,434 | 86.6% | 95.9% | 9.7% | 0.0% | 3.7% | 8,412 | 86.7% | 0.0% | 99.3% | 0 | OK / OK / OK | 2.0 / 0.7 |
| S22 | 35 | 12.3 | 35 | 35 | 16 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.1 / 0.0 |
| S23 | 83 | 0.1 | 83 | 1 | 0 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.1 / 0.1 |
| S24 | 59 | 6.7 | 5 | 5 | 2 | 9,407 | 83.9% | 96.6% | 13.1% | 0.8% | 2.1% | 8,842 | 91.7% | 0.0% | 91.1% | 1 | OK / OK / OK | 2.1 / 1.1 |
| S25 | 88 | 3.0 | 0 | 0 | 0 | 14,260 | 83.9% | 99.4% | 15.6% | 0.0% | 0.5% | 14,221 | 84.0% | 0.0% | 99.6% | 5 (url/email) | OK / OK / OK | 3.0 / 1.2 |
| S26 | 89 | 92.4 | 89 | 89 | 89 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | TOO_LARGE / TOO_LARGE / TOO_LARGE | 0.5 / 0.1 |
| S27 | 53 | 3.9 | 5 | 3 | 0 | 8,758 | 93.9% | 100.0% | 6.1% | 0.0% | 0.0% | 8,727 | 93.9% | 0.0% | 99.4% | 0 | OK / OK / OK | 1.4 / 0.7 |
| S28 | 150 | 13.8 | 0 | 0 | 0 | 21,618 | 15.6% | 21.3% | 26.7% | 5.6% | 52.1% | 21,542 | 15.6% | 5.6% | 99.5% | 3 | UNREADABLE_TEXT / UNREADABLE_TEXT / UNREADABLE_TEXT | 7.4 / 1.9 |
| S29 | 62 | 9.1 | 62 | 62 | 15 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.2 / 0.1 |
| S30 | 81 | 10.4 | 0 | 0 | 0 | 22,619 | 61.8% | 92.9% | 33.4% | 1.0% | 3.7% | 16,375 | 83.8% | 0.1% | 62.9% | 2 | UNREADABLE_TEXT / OK / OK | 4.9 / 1.8 |
| S31 | 90 | 3.8 | 3 | 1 | 0 | 29,767 | 90.1% | 99.9% | 9.9% | 0.0% | 0.1% | 29,568 | 90.2% | 0.0% | 99.5% | 0 | OK / OK / OK | 2.6 / 0.4 |
| S32 | 48 | 11.6 | 3 | 0 | 0 | 8,389 | 75.5% | 99.3% | 23.9% | 0.0% | 0.5% | 9,106 | 72.6% | 0.0% | 89.4% | 0 | UNREADABLE_TEXT / OK / UNREADABLE_TEXT | 1.4 / 0.3 |
| S33 | 51 | 3.3 | 0 | 0 | 0 | 11,817 | 91.9% | 100.0% | 8.0% | 0.0% | 0.0% | 11,810 | 91.9% | 0.0% | 99.9% | 0 | OK / OK / OK | 3.6 / 0.7 |

### Real samples: verdict counts

| verdict | pdfplumber strict | pdfplumber lenient | pdftotext strict | ARCHITECTURE 5.2 (Q1/Q6) |
| --- | --- | --- | --- | --- |
| OK | 19 | 22 | 20 | 25 |
| SCANNED_PDF | 9 | 9 | 9 | 6 |
| TOO_LARGE | 1 | 1 | 1 | 1 |
| UNREADABLE_TEXT | 4 | 1 | 3 | 1 |

### Quality gates of ARCHITECTURE 5.2 (Q1/Q6), simulated

| ID | expected | scan-like / near-empty pages | verdict, first rules | verdict, ARCHITECTURE 5.2 | branch | extractor kept | raw valid kept / other | glued | D / L | accented / L | valid / D | function words / L | (cid:) tokens |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S01 |  | 100.0% / 100.0% | SCANNED_PDF | SCANNED_PDF (image_pages) | - | - | - | - | - | - | - | - | 0 |
| S02 |  | 2.7% / 16.2% | OK | OK | vi | pdfplumber | 92.0% | 0.0% | 92.1% | 82.5% | 99.8% | 0.1% | 0 |
| S03 |  | 0.0% / 39.0% | SCANNED_PDF | OK | vi | pdfplumber | 88.0% | 0.0% | 88.6% | 80.1% | 99.3% | 0.3% | 0 |
| S04 |  | 0.0% / 100.0% | SCANNED_PDF | SCANNED_PDF (no_text_layer) | - | - | - | - | - | - | - | - | 0 |
| S05 |  | 0.0% / 0.0% | OK | OK | vi | pdfplumber | 82.9% | 0.0% | 83.0% | 73.0% | 99.8% | 0.7% | 0 |
| S06 |  | 0.0% / 3.2% | OK | OK | vi | pdfplumber | 82.9% | 1.9% | 86.1% | 73.1% | 96.2% | 0.9% | 0 |
| S07 |  | 19.2% / 19.2% | OK | OK | vi | pdfplumber | 94.2% | 0.1% | 94.4% | 84.6% | 99.9% | 0.3% | 44 |
| S08 |  | 0.0% / 7.1% | OK | OK | vi | pdfplumber | 97.3% | 0.0% | 97.9% | 85.5% | 99.4% | 0.5% | 0 |
| S09 |  | 0.0% / 6.8% | OK | OK | vi | pdfplumber | 88.6% | 0.0% | 88.6% | 80.0% | 100.0% | 2.9% | 0 |
| S10 |  | 0.0% / 9.1% | OK | OK | vi | pdfplumber | 88.3% | 0.0% | 88.5% | 79.7% | 99.8% | 0.0% | 0 |
| S11 |  | 2.0% / 6.1% | OK | OK | vi | pdfplumber | 88.9% | 1.2% | 92.9% | 75.5% | 95.8% | 0.2% | 0 |
| S12 |  | 0.0% / 0.0% | OK | OK | vi | pdfplumber | 93.8% | 0.1% | 94.5% | 83.6% | 99.3% | 0.8% | 0 |
| S13 |  | 0.0% / 3.9% | OK | OK | vi | pdfplumber | 95.3% | 0.0% | 95.4% | 87.2% | 99.9% | 1.6% | 0 |
| S14 |  | 0.0% / 52.9% | SCANNED_PDF | OK | vi | pdfplumber | 98.7% | 0.0% | 98.7% | 86.6% | 100.0% | 0.2% | 0 |
| S15 |  | 0.0% / 1.7% | OK | OK | vi | pdfplumber | 88.3% | 0.0% | 88.6% | 77.1% | 99.6% | 1.6% | 0 |
| S16 |  | 0.0% / 0.0% | OK | OK | vi | pdfplumber | 94.8% | 0.0% | 96.4% | 84.3% | 98.3% | 0.2% | 0 |
| S17 |  | 0.0% / 7.9% | OK | OK | vi | pdfplumber | 83.2% | 0.1% | 83.8% | 73.7% | 99.3% | 0.9% | 0 |
| S18 |  | 0.0% / 37.7% | SCANNED_PDF | OK | vi | pdfplumber | 93.6% | 0.0% | 94.0% | 85.8% | 99.6% | 0.0% | 0 |
| S19 |  | 3.3% / 100.0% | SCANNED_PDF | SCANNED_PDF (no_text_layer) | - | - | - | - | - | - | - | - | 0 |
| S20 |  | 0.0% / 1.7% | UNREADABLE_TEXT | OK | vi | pdfplumber | 45.3% / 45.4% | 0.0% | 46.6% | 33.4% | 97.2% | 5.6% | 0 |
| S21 |  | 0.0% / 8.3% | OK | OK | vi | pdfplumber | 86.7% | 0.0% | 90.4% | 76.7% | 96.0% | 0.3% | 0 |
| S22 |  | 45.7% / 100.0% | SCANNED_PDF | SCANNED_PDF (image_pages) | - | - | - | - | - | - | - | - | 0 |
| S23 |  | 0.0% / 100.0% | SCANNED_PDF | SCANNED_PDF (no_text_layer) | - | - | - | - | - | - | - | - | 0 |
| S24 |  | 3.4% / 8.5% | OK | OK | vi | pdfplumber | 82.6% | 1.8% | 86.4% | 71.0% | 95.5% | 0.5% | 0 |
| S25 |  | 0.0% / 0.0% | OK | OK | vi | pdfplumber | 84.0% | 0.0% | 84.5% | 70.5% | 99.4% | 2.6% | 0 |
| S26 |  | 100.0% / 100.0% | TOO_LARGE | TOO_LARGE | - | - | - | - | - | - | - | - | 0 |
| S27 |  | 0.0% / 9.4% | OK | OK | vi | pdfplumber | 93.9% | 0.0% | 93.9% | 82.6% | 100.0% | 0.6% | 0 |
| S28 |  | 0.0% / 0.0% | UNREADABLE_TEXT | UNREADABLE_TEXT (low_syllable_ratio) | vi | pdfplumber | 15.6% / 15.6% | 5.6% | 73.5% | 14.6% | 21.2% | 0.0% | 0 |
| S29 |  | 24.2% / 100.0% | SCANNED_PDF | SCANNED_PDF (no_text_layer) | - | - | - | - | - | - | - | - | 0 |
| S30 |  | 0.0% / 0.0% | UNREADABLE_TEXT | OK | vi | pdftotext | 83.8% / 61.5% | 0.1% | 84.2% | 73.0% | 99.5% | 0.5% | 0 |
| S31 |  | 0.0% / 3.3% | OK | OK | vi | pdfplumber | 90.1% | 0.0% | 90.1% | 80.7% | 100.0% | 0.6% | 2 |
| S32 |  | 0.0% / 6.2% | UNREADABLE_TEXT | OK | vi | pdfplumber | 75.5% / 72.6% | 0.0% | 76.1% | 65.6% | 99.3% | 0.5% | 0 |
| S33 |  | 0.0% / 0.0% | OK | OK | vi | pdfplumber | 91.9% | 0.0% | 92.0% | 82.5% | 100.0% | 0.1% | 0 |
| blank_pages | SCANNED_PDF | 0.0% / 80.0% | SCANNED_PDF | SCANNED_PDF (no_text_layer) | - | - | - | - | - | - | - | - | 0 |
| encrypted | ENCRYPTED_PDF | 0.0% / 0.0% | ENCRYPTED_PDF | ENCRYPTED_PDF | - | - | - | - | - | - | - | - | 0 |
| encrypted+pw | OK | 0.0% / 0.0% | OK | OK | vi | pdfplumber | 95.3% | 0.0% | 95.3% | 86.8% | 100.0% | 0.4% | 0 |
| latex_style | OK | 0.0% / 0.0% | OK | OK | vi | pdfplumber | 96.3% | 0.0% | 96.3% | 87.1% | 100.0% | 0.5% | 0 |
| legacy_tcvn3 | UNREADABLE_TEXT | 0.0% / 0.0% | UNREADABLE_TEXT | UNREADABLE_TEXT (low_syllable_ratio) | vi | pdfplumber | 29.3% / 29.3% | 6.6% | 92.6% | 17.1% | 31.6% | 0.4% | 0 |
| scanned | SCANNED_PDF | 100.0% / 100.0% | SCANNED_PDF | SCANNED_PDF (image_pages) | - | - | - | - | - | - | - | - | 0 |
| word_style | OK | 0.0% / 0.0% | OK | OK | vi | pdfplumber | 96.3% | 0.0% | 96.3% | 87.1% | 100.0% | 0.5% | 0 |

### ASCII non-syllable tokens on the kept extraction

| ID | ASCII other / L | word-like (retired 5.2(a)) | not word-like: no_vowel | not word-like: inner_punct | not word-like: symbol | not word-like: too_long |
| --- | --- | --- | --- | --- | --- | --- |
| S02 | 7.9% | 83.1% | 10.6% | 4.6% | 1.8% | 0.0% |
| S03 | 11.4% | 82.4% | 16.9% | 0.7% | 0.0% | 0.0% |
| S05 | 17.0% | 85.5% | 9.9% | 4.4% | 0.1% | 0.0% |
| S06 | 13.9% | 53.2% | 43.7% | 1.7% | 0.5% | 0.9% |
| S07 | 5.6% | 80.0% | 15.4% | 4.4% | 0.2% | 0.0% |
| S08 | 2.1% | 68.1% | 29.8% | 2.1% | 0.0% | 0.0% |
| S09 | 11.4% | 86.9% | 3.2% | 9.6% | 0.3% | 0.0% |
| S10 | 11.5% | 75.7% | 10.0% | 11.8% | 2.5% | 0.0% |
| S11 | 7.1% | 48.5% | 48.7% | 2.9% | 0.0% | 0.0% |
| S12 | 5.5% | 90.0% | 8.7% | 1.3% | 0.0% | 0.0% |
| S13 | 4.6% | 95.6% | 2.2% | 2.2% | 0.0% | 0.0% |
| S14 | 1.3% | 18.8% | 81.2% | 0.0% | 0.0% | 0.0% |
| S15 | 11.4% | 54.0% | 41.5% | 0.2% | 4.3% | 0.0% |
| S16 | 3.6% | 45.8% | 30.2% | 2.3% | 21.6% | 0.0% |
| S17 | 16.2% | 43.0% | 55.3% | 1.6% | 0.1% | 0.0% |
| S18 | 6.0% | 35.2% | 64.8% | 0.0% | 0.0% | 0.0% |
| S20 | 53.4% | 45.1% | 16.6% | 5.1% | 33.2% | 0.0% |
| S21 | 9.6% | 74.2% | 20.2% | 4.3% | 1.3% | 0.0% |
| S24 | 13.6% | 50.8% | 46.1% | 3.0% | 0.0% | 0.0% |
| S25 | 15.5% | 84.7% | 7.9% | 6.6% | 0.4% | 0.4% |
| S27 | 6.1% | 75.0% | 21.9% | 3.2% | 0.0% | 0.0% |
| S28 | 26.5% | 63.7% | 15.0% | 10.4% | 10.9% | 0.0% |
| S30 | 15.8% | 50.0% | 39.1% | 7.8% | 3.1% | 0.0% |
| S31 | 9.9% | 79.8% | 16.5% | 3.4% | 0.2% | 0.1% |
| S32 | 23.9% | 61.6% | 11.3% | 20.6% | 6.5% | 0.0% |
| S33 | 8.0% | 89.8% | 6.8% | 2.2% | 0.1% | 1.0% |
| encrypted+pw | 4.7% | 83.3% | 8.3% | 8.3% | 0.0% | 0.0% |
| latex_style | 3.7% | 81.1% | 13.5% | 5.4% | 0.0% | 0.0% |
| legacy_tcvn3 | 7.4% | 22.5% | 75.0% | 2.5% | 0.0% | 0.0% |
| word_style | 3.7% | 81.1% | 13.5% | 5.4% | 0.0% | 0.0% |

### Real samples with a text layer (26/33): aggregates

| metric | min | median | max |
| --- | --- | --- | --- |
| valid (plumber) | 15.6% | 86.3% | 98.7% |
| valid excl. ASCII (plumber) | 21.3% | 99.3% | 100.0% |
| valid (poppler) | 15.6% | 89.6% | 98.7% |
| ASCII other (plumber) | 1.3% | 12.3% | 53.5% |
| glued (plumber) | 0.0% | 0.0% | 5.6% |
| glued (plumber text_flow) | 0.0% | 0.0% | 5.6% |
| glued (poppler) | 0.0% | 0.0% | 5.6% |
| invalid (plumber) | 0.0% | 0.5% | 52.1% |
| agreement plumber/poppler | 62.9% | 98.0% | 99.9% |
| agreement, plumber text_flow | 62.6% | 99.6% | 100.0% |
| agreement, plumber y_tol_6 | 78.2% | 96.7% | 99.9% |
| agreement, plumber text_flow+y_tol_6 | 63.9% | 99.6% | 100.0% |

Speed on 1,836 pages: pdfplumber 68 s (27.1 pages/s), pdftotext 29 s (62.9 pages/s).

### Real samples with a text layer: pdfplumber word grouping vs pdftotext

| ID | short <= 2 plumber / poppler | agreement (spike settings) | agreement text_flow | agreement y_tol_6 | agreement text_flow+y_tol_6 | valid text_flow | valid y_tol_6 | valid text_flow+y_tol_6 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S02 | 20.0% / 18.6% | 98.7% | 100.0% | 98.7% | 100.0% | 92.0% | 91.2% | 92.0% |
| S03 | 18.5% / 16.0% | 95.4% | 98.5% | 95.4% | 98.5% | 88.0% | 86.0% | 88.0% |
| S05 | 16.6% / 16.1% | 99.2% | 99.8% | 99.2% | 99.8% | 82.9% | 82.6% | 82.9% |
| S06 | 19.2% / 21.8% | 90.7% | 88.3% | 90.3% | 88.0% | 82.9% | 85.6% | 83.7% |
| S07 | 14.8% / 14.7% | 99.7% | 99.6% | 91.6% | 99.6% | 94.2% | 86.8% | 94.2% |
| S08 | 19.5% / 19.0% | 97.9% | 98.3% | 97.9% | 98.3% | 97.3% | 97.0% | 97.3% |
| S09 | 19.0% / 15.3% | 93.2% | 99.9% | 93.2% | 99.9% | 88.6% | 85.7% | 88.6% |
| S10 | 23.8% / 17.2% | 92.0% | 99.8% | 92.0% | 99.8% | 88.3% | 83.7% | 88.3% |
| S11 | 26.7% / 23.7% | 95.6% | 99.6% | 95.2% | 99.6% | 88.9% | 86.5% | 88.9% |
| S12 | 20.3% / 20.3% | 98.1% | 98.3% | 98.1% | 98.3% | 93.8% | 93.8% | 93.8% |
| S13 | 21.5% / 21.3% | 99.6% | 99.8% | 99.6% | 99.8% | 95.3% | 95.2% | 95.3% |
| S14 | 19.2% / 19.2% | 99.9% | 100.0% | 99.8% | 100.0% | 98.7% | 98.6% | 98.7% |
| S15 | 25.0% / 18.6% | 91.5% | 91.3% | 91.5% | 91.3% | 88.3% | 88.0% | 88.3% |
| S16 | 23.5% / 17.3% | 88.6% | 98.1% | 88.6% | 98.1% | 94.8% | 87.1% | 94.8% |
| S17 | 28.8% / 22.3% | 93.5% | 94.6% | 93.5% | 94.6% | 83.2% | 82.5% | 83.2% |
| S18 | 33.7% / 19.9% | 78.2% | 100.0% | 78.2% | 100.0% | 93.6% | 80.4% | 93.6% |
| S20 | 21.5% / 21.4% | 99.4% | 99.6% | 99.4% | 99.6% | 45.3% | 45.2% | 45.3% |
| S21 | 17.0% / 16.7% | 99.3% | 99.6% | 99.2% | 99.6% | 86.7% | 86.5% | 86.7% |
| S24 | 21.6% / 14.1% | 91.1% | 89.2% | 93.6% | 91.2% | 82.6% | 85.9% | 84.1% |
| S25 | 19.8% / 19.7% | 99.6% | 99.8% | 99.6% | 99.8% | 84.0% | 83.9% | 84.0% |
| S27 | 18.9% / 18.9% | 99.4% | 99.4% | 99.9% | 99.8% | 93.9% | 94.0% | 94.0% |
| S28 | 22.6% / 22.2% | 99.5% | 99.9% | 99.5% | 99.9% | 15.6% | 15.6% | 15.6% |
| S30 | 61.0% / 28.8% | 62.9% | 62.6% | 83.0% | 63.9% | 61.5% | 75.3% | 62.7% |
| S31 | 20.8% / 20.7% | 99.5% | 99.5% | 99.5% | 99.5% | 90.1% | 90.1% | 90.1% |
| S32 | 17.6% / 17.2% | 89.4% | 89.4% | 89.4% | 89.4% | 75.5% | 75.7% | 75.7% |
| S33 | 17.7% / 17.7% | 99.9% | 100.0% | 99.9% | 100.0% | 91.9% | 91.9% | 91.9% |

### Synthetic fixtures (tests/fixtures/make_pdfs.py, built in the Docker image)

| fixture | expected | verdict plumber / poppler | recall plumber | recall poppler | tokens plumber / poppler | glued plumber / poppler | non-NFC tokens | ligatures |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| blank_pages | SCANNED_PDF | SCANNED_PDF / SCANNED_PDF | 99.8% | 99.5% | 405 / 404 | 0.0% / 0.0% | 30 / 30 | 0 / 1 |
| encrypted | ENCRYPTED_PDF | ENCRYPTED_PDF / ENCRYPTED_PDF | 0.0% | 0.0% | 0 / 0 | - / - | 0 / 0 | 0 / 0 |
| encrypted+pw | OK | OK / OK | 99.6% | 99.2% | 261 / 260 | 0.0% / 0.0% | 0 / 0 | 0 / 1 |
| latex_style | OK | OK / OK | 99.9% | 99.9% | 1529 / 1528 | 0.0% / 0.0% | 30 / 30 | 0 / 1 |
| legacy_tcvn3 | UNREADABLE_TEXT | UNREADABLE_TEXT / UNREADABLE_TEXT | 99.8% | 100.0% | 543 / 543 | 6.6% / 6.6% | 0 / 0 | 0 / 1 |
| scanned | SCANNED_PDF | SCANNED_PDF / SCANNED_PDF | - | - | 0 / 0 | - / - | 0 / 0 | 0 / 0 |
| word_style | OK | OK / OK | 99.9% | 99.9% | 1529 / 1528 | 0.0% / 0.0% | 30 / 30 | 0 / 1 |

### Broken-font ASCII garbage made from the word_style fixture text, step 5

| transform | intact Vietnamese | tokens | D / L | accented / L | valid / D | function words / L | branch | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Caesar shift +3, marks lost | 0.0% | 1,529 | 0.0% | 0.0% | - | 0.0% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| Caesar shift +3, marks lost | 20.0% | 1,529 | 12.7% | 10.8% | 100.0% | 0.1% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| Caesar shift +3, marks lost | 30.0% | 1,529 | 14.6% | 12.7% | 100.0% | 0.1% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| Caesar shift +3, marks lost | 50.0% | 1,529 | 25.5% | 22.5% | 100.0% | 0.2% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| letter permutation, marks lost | 0.0% | 1,529 | 2.0% | 0.0% | 100.0% | 0.1% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| letter permutation, marks lost | 20.0% | 1,529 | 14.6% | 10.8% | 100.0% | 0.1% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| letter permutation, marks lost | 30.0% | 1,529 | 16.5% | 12.7% | 100.0% | 0.1% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| letter permutation, marks lost | 50.0% | 1,529 | 27.2% | 22.5% | 100.0% | 0.2% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| each glyph -> random ASCII letter | 0.0% | 1,529 | 34.4% | 0.1% | 95.6% | 0.1% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| each glyph -> random ASCII letter | 20.0% | 1,529 | 35.4% | 8.0% | 95.2% | 0.2% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| each glyph -> random ASCII letter | 30.0% | 1,529 | 30.4% | 10.4% | 93.8% | 0.2% | vi | OK |
| each glyph -> random ASCII letter | 50.0% | 1,529 | 28.7% | 21.9% | 92.2% | 0.4% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| each glyph -> random printable ASCII | 0.0% | 1,529 | 4.8% | 0.4% | 78.7% | 0.4% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| each glyph -> random printable ASCII | 20.0% | 1,529 | 19.4% | 12.7% | 94.1% | 0.6% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| each glyph -> random printable ASCII | 30.0% | 1,529 | 25.1% | 17.4% | 94.7% | 0.7% | other | UNREADABLE_TEXT (not_vietnamese_or_english) |
| each glyph -> random printable ASCII | 50.0% | 1,529 | 47.2% | 36.8% | 96.6% | 1.0% | vi | OK |
