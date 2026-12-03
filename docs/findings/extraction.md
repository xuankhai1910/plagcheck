# Spike trích xuất: pdfplumber vs pdftotext (M0)

Ngày đo: 2026-12-03. Script: `eval/extract_spike.py`, chạy bằng `make spike` (trong Docker image, xem DECISIONS).
Số trong file này lấy từ output của script trong `eval/out/`: `extraction_tables.md` (phụ lục cuối file) và
`extraction_spike.json` (tổng trang/dung lượng, số ký tự PUA), cùng log của lần chạy (số cảnh báo pdfminer).
Chỗ nào ghi *thử tay* là số đo bằng script tạm, **không** nằm trong `eval/extract_spike.py`, nên chưa tái lập được bằng `make spike`.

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

## 2. Môi trường và dữ liệu

| Mục | Giá trị |
|---|---|
| Image | `plagcheck:dev` (Debian 13 trixie, Python 3.12.16), Docker Desktop trên Windows, 12 vCPU |
| pdfplumber / pdfminer.six | 0.11.11 / 20260107, `extract_words(x_tolerance=1.5)` (giá trị trong `config.py`) |
| poppler | `pdftotext` 25.03.0, `-enc UTF-8`, không `-layout` |
| Mẫu thật | 30 file, 2.000 trang, 259,8 MB, `data/samples/` (không commit) |
| Mẫu tổng hợp | 7 file từ `tests/fixtures/make_pdfs.py`, sinh **trong image** bằng Noto Serif / Noto Mono (ReportLab 5.1.3) |

Mẫu thật được đánh mã ẩn danh S01–S30 theo thứ tự tên file. Bảng mã ↔ tên file nằm ở `eval/out/sample_ids.tsv`
(git-ignored), không đưa vào tài liệu. Script chỉ ghi số đếm và tỷ lệ, không ghi nội dung văn bản.

## 3. Cách đo

- **Token**: pdfplumber dùng `extract_words`; pdftotext dùng `split()` trên toàn văn. Mỗi token được bỏ dấu câu ở hai đầu,
  chuẩn hóa NFC rồi phân loại bằng `eval/vn_syllable.py`:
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

## Phụ lục: bảng số do script sinh ra

Thresholds: near-empty page < 50 chars; SCANNED_PDF > 30% near-empty pages; UNREADABLE_TEXT < 80% valid; GLUED > 2%; pdfplumber x_tolerance=1.5; pdftotext version 25.03.0.
Producers of the real samples: Skia/PDF m158 x30

### Real samples: one row per document

| ID | pages | MB | near-empty | image-only | scan-like | tokens (plumber) | valid | valid excl. ASCII | ASCII other | glued | invalid | tokens (poppler) | valid (poppler) | glued (poppler) | agreement | repeated lines | verdict plumber strict / lenient / poppler | s plumber / poppler |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S01 | 32 | 8.9 | 32 | 32 | 32 | 2 | - | - | - | - | - | 2 | - | - | 100.0% | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.1 / 0.1 |
| S02 | 37 | 3.5 | 6 | 5 | 1 | 4,024 | 91.2% | 99.8% | 8.6% | 0.0% | 0.2% | 3,989 | 92.0% | 0.0% | 98.7% | 0 | OK / OK / OK | 1.0 / 0.4 |
| S03 | 41 | 0.9 | 16 | 7 | 0 | 1,477 | 86.0% | 99.3% | 13.4% | 0.0% | 0.6% | 1,446 | 87.7% | 0.0% | 95.4% | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.5 / 0.3 |
| S04 | 22 | 0.2 | 22 | 1 | 0 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.1 / 0.0 |
| S05 | 40 | 2.9 | 0 | 0 | 0 | 9,503 | 82.6% | 99.8% | 17.2% | 0.0% | 0.2% | 9,457 | 82.9% | 0.0% | 99.2% | 0 | OK / OK / OK | 2.8 / 0.6 |
| S06 | 94 | 9.6 | 3 | 3 | 0 | 15,508 | 84.7% | 97.3% | 12.9% | 1.0% | 1.4% | 15,705 | 86.6% | 0.0% | 90.7% | 2 | OK / OK / OK | 4.5 / 1.5 |
| S07 | 99 | 12.4 | 19 | 19 | 19 | 10,013 | 94.2% | 99.9% | 5.7% | 0.1% | 0.1% | 9,970 | 94.2% | 0.1% | 99.7% | 0 | OK / OK / OK | 5.0 / 8.0 |
| S08 | 28 | 3.9 | 2 | 2 | 0 | 2,375 | 97.0% | 99.4% | 2.4% | 0.0% | 0.6% | 2,393 | 97.2% | 0.0% | 97.9% | 0 | OK / OK / OK | 0.7 / 0.2 |
| S09 | 59 | 3.7 | 4 | 2 | 0 | 7,129 | 85.7% | 99.9% | 14.2% | 0.0% | 0.1% | 6,813 | 88.6% | 0.0% | 93.2% | 0 | OK / OK / OK | 2.1 / 0.6 |
| S10 | 33 | 3.5 | 3 | 2 | 0 | 4,212 | 83.7% | 99.4% | 15.8% | 0.0% | 0.5% | 4,002 | 88.3% | 0.0% | 92.0% | 1 | OK / OK / OK | 1.1 / 0.4 |
| S11 | 49 | 4.6 | 3 | 3 | 1 | 8,226 | 86.7% | 95.6% | 9.4% | 1.2% | 2.7% | 7,983 | 89.0% | 1.2% | 95.6% | 0 | OK / OK / OK | 1.9 / 0.6 |
| S12 | 37 | 3.6 | 0 | 0 | 0 | 4,510 | 93.8% | 99.3% | 5.5% | 0.1% | 0.6% | 4,524 | 93.9% | 0.1% | 98.1% | 0 | OK / OK / OK | 0.9 / 0.4 |
| S13 | 77 | 10.2 | 3 | 2 | 0 | 8,691 | 95.2% | 99.9% | 4.7% | 0.0% | 0.1% | 8,680 | 95.4% | 0.0% | 99.6% | 1 | OK / OK / OK | 1.8 / 0.9 |
| S14 | 17 | 0.2 | 9 | 0 | 0 | 1,305 | 98.7% | 100.0% | 1.3% | 0.0% | 0.0% | 1,306 | 98.7% | 0.0% | 99.9% | 1 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.3 / 0.1 |
| S15 | 237 | 12.5 | 4 | 4 | 0 | 31,295 | 88.0% | 99.6% | 11.6% | 0.0% | 0.3% | 29,749 | 91.8% | 0.1% | 91.5% | 0 | OK / OK / OK | 6.2 / 3.3 |
| S16 | 49 | 4.5 | 0 | 0 | 0 | 8,848 | 87.1% | 95.3% | 8.6% | 0.0% | 4.3% | 8,382 | 94.7% | 0.0% | 88.6% | 3 | OK / OK / OK | 2.0 / 0.5 |
| S17 | 76 | 7.3 | 6 | 1 | 0 | 13,428 | 82.5% | 98.9% | 16.7% | 0.1% | 0.7% | 12,692 | 87.0% | 0.2% | 93.5% | 0 | OK / OK / OK | 3.2 / 1.0 |
| S18 | 77 | 7.8 | 29 | 27 | 0 | 9,125 | 80.4% | 98.5% | 18.4% | 0.2% | 1.0% | 7,878 | 93.6% | 0.0% | 78.2% | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 2.3 / 0.6 |
| S19 | 30 | 0.1 | 30 | 1 | 1 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.1 / 0.0 |
| S20 | 118 | 4.4 | 2 | 1 | 0 | 10,201 | 45.2% | 97.2% | 53.5% | 0.0% | 1.3% | 10,172 | 45.4% | 0.0% | 99.4% | 2 | UNREADABLE_TEXT / OK / UNREADABLE_TEXT | 3.1 / 1.1 |
| S21 | 48 | 3.4 | 4 | 4 | 0 | 8,434 | 86.6% | 95.9% | 9.7% | 0.0% | 3.7% | 8,412 | 86.7% | 0.0% | 99.3% | 0 | OK / OK / OK | 2.1 / 0.6 |
| S22 | 35 | 12.3 | 35 | 35 | 16 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.1 / 0.0 |
| S23 | 83 | 0.1 | 83 | 1 | 0 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.1 / 0.1 |
| S24 | 59 | 6.7 | 5 | 5 | 2 | 9,407 | 83.9% | 96.6% | 13.1% | 0.8% | 2.1% | 8,842 | 91.7% | 0.0% | 91.1% | 1 | OK / OK / OK | 2.1 / 1.1 |
| S25 | 88 | 3.0 | 0 | 0 | 0 | 14,260 | 83.9% | 99.4% | 15.6% | 0.0% | 0.5% | 14,221 | 84.0% | 0.0% | 99.6% | 5 (url/email) | OK / OK / OK | 3.2 / 1.3 |
| S26 | 89 | 92.4 | 89 | 89 | 89 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | TOO_LARGE / TOO_LARGE / TOO_LARGE | 0.6 / 0.1 |
| S27 | 53 | 3.9 | 5 | 3 | 0 | 8,758 | 93.9% | 100.0% | 6.1% | 0.0% | 0.0% | 8,727 | 93.9% | 0.0% | 99.4% | 0 | OK / OK / OK | 1.4 / 0.6 |
| S28 | 150 | 13.8 | 0 | 0 | 0 | 21,618 | 15.6% | 21.3% | 26.7% | 5.6% | 52.1% | 21,542 | 15.6% | 5.6% | 99.5% | 3 | UNREADABLE_TEXT / UNREADABLE_TEXT / UNREADABLE_TEXT | 7.1 / 1.9 |
| S29 | 62 | 9.1 | 62 | 62 | 15 | 0 | - | - | - | - | - | 0 | - | - | - | 0 | SCANNED_PDF / SCANNED_PDF / SCANNED_PDF | 0.2 / 0.1 |
| S30 | 81 | 10.4 | 0 | 0 | 0 | 22,619 | 61.8% | 92.9% | 33.4% | 1.0% | 3.7% | 16,375 | 83.8% | 0.1% | 62.9% | 2 | UNREADABLE_TEXT / OK / OK | 5.0 / 1.8 |

### Real samples: verdicts under the current thresholds

| verdict | pdfplumber strict | pdfplumber lenient | pdftotext strict |
| --- | --- | --- | --- |
| OK | 17 | 19 | 18 |
| SCANNED_PDF | 9 | 9 | 9 |
| TOO_LARGE | 1 | 1 | 1 |
| UNREADABLE_TEXT | 3 | 1 | 2 |

### Real samples with a text layer (23/30): aggregates

| metric | min | median | max |
| --- | --- | --- | --- |
| valid (plumber) | 15.6% | 86.0% | 98.7% |
| valid excl. ASCII (plumber) | 21.3% | 99.3% | 100.0% |
| valid (poppler) | 15.6% | 89.0% | 98.7% |
| ASCII other (plumber) | 1.3% | 12.9% | 53.5% |
| glued (plumber) | 0.0% | 0.0% | 5.6% |
| glued (poppler) | 0.0% | 0.0% | 5.6% |
| invalid (plumber) | 0.0% | 0.6% | 52.1% |
| agreement plumber/poppler | 62.9% | 97.9% | 99.9% |
| agreement, plumber text_flow | 62.6% | 99.6% | 100.0% |
| agreement, plumber y_tol_6 | 78.2% | 95.4% | 99.9% |
| agreement, plumber text_flow+y_tol_6 | 63.9% | 99.6% | 100.0% |

Speed on 1,647 pages: pdfplumber 60 s (27.2 pages/s), pdftotext 28 s (59.2 pages/s).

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
