# result.json và thư mục output (cho UI demo)

Tài liệu cho repo UI bên ngoài: đọc kết quả của `make demo` và `make check` mà không cần đọc code. Áp dụng cho bản demo 2026-12-09 (`PIPELINE_VERSION` m2.10, chỉ CLI, kho trong RAM). Đây **không** phải contract API của M4 (`ARCHITECTURE.md` mục 8): API sau này có thể khác.

Nguồn sự thật trong code: `plagcheck.cli.to_json` (các trường), `plagcheck.report.model.build` (đánh số đoạn, màu), `eval/demo.py`, `eval/check_live.py`.

## 1. Thư mục output

Mọi output nằm trong `storage/` (git-ignored). Mỗi lần chạy có đúng 3 file:

| File | Nội dung |
|---|---|
| `result.json` | kết quả máy đọc (mục 2), UTF-8 |
| `report.pdf` | báo cáo kiểu Coopy: thông tin tài liệu, % trùng, bảng nguồn có màu, từng đoạn trùng `[n]` |
| `highlight.pdf` | PDF gốc có tô màu theo nguồn, số `[n]` ở lề, popup, bookmark "Đoạn trùng n" |

### `make demo` (3 ca)

```
storage/demo/
  a_tron_nguon/       result.json  report.pdf  highlight.pdf   # (a) P07: trộn nguồn
  b_nguyen_doan/      result.json  report.pdf  highlight.pdf   # (b) P01: chép nguyên đoạn
  c_ngoai_kho_S25/    result.json  report.pdf  highlight.pdf   # (c) S25: đồ án thật ngoài kho
```

Tên thư mục (c) theo mã mẫu (`--sample`, mặc định S25). `storage/demo/` có thể có thêm file khác (ảnh chụp màn hình): UI chỉ đọc các thư mục trên.

### `make check FILE=<pdf>`

```
storage/demo/live/<FILE bỏ thư mục và đuôi>/   result.json  report.pdf  highlight.pdf
```

- `FILE=data/check/bai.pdf` → `storage/demo/live/bai/`; `FILE=S17` (mã mẫu) → `storage/demo/live/S17/`.
- Chạy lại thì ghi đè. Lần chạy lỗi (kể cả lỗi giữa lúc ghi PDF) không để lại file nào trong thư mục đó, nên có `result.json` nghĩa là lần chạy gần nhất đã thành công.
- Kho: giống `make demo` (22 tài liệu: mẫu `data/samples` qua cổng chất lượng, trừ S15, S17, S25). File đem kiểm tra không bao giờ vào kho; nếu nó trùng byte với một mẫu trong kho thì mẫu đó bị bỏ khỏi lần so (`corpus.left_out_same_file`).

## 2. Các trường của `result.json`

Tỷ lệ là số thực 0–1, làm tròn 4 chữ số (`0.2963` = 29,63%). Trang đánh số từ 1. Chỉ số câu đánh từ 0 trong danh sách câu của tài liệu đó.

### Gốc

| Trường | Kiểu | Ý nghĩa | Ví dụ |
|---|---|---|---|
| `check_id` | string | mã bài kiểm tra: mã mẫu nếu file là một mẫu đã có mã (`S17`), còn lại `"CHECK"` | `"CHECK"` |
| `document` | object | thông tin PDF đem kiểm tra | |
| `corpus` | object | kho được so | |
| `summary` | object | số tổng | |
| `sources` | array | theo nguồn, **thứ tự = thứ tự màu** (mục 4) | |
| `passages` | array | đoạn trùng được tính vào % | |
| `common` | array | cặp câu phổ biến (có trong nhiều tài liệu), liệt kê, **không** tính vào % | `[]` |
| `boilerplate` | array | cặp câu khuôn mẫu (cảm ơn, mục lục, đặc tả use case…), liệt kê, **không** tính | `[]` |
| `seconds` | object | thời gian từng bước, giây | `{"corpus_index": 1.896, …}` |
| `report_passages` | int | số đoạn được đánh số `[1]…[n]` trong report.pdf / highlight.pdf | `4` |

### `document`

| Trường | Kiểu | Ý nghĩa | Ví dụ |
|---|---|---|---|
| `pages` | int | số trang | `5` |
| `pages_without_text` | int | trang không trích được chữ (trang hình, trang trắng) | `0` |
| `extractor` | string | `"pdfplumber"` hoặc `"pdftotext"` (dự phòng) | `"pdfplumber"` |
| `code_detection` | string | cách nhận vùng code: `"font"` (font mono) hoặc `"content"` | `"font"` |
| `pages_unreadable` | int | trang bị cổng theo trang loại (chữ rác) | `0` |

### `corpus`

| Trường | Kiểu | Ý nghĩa | Ví dụ |
|---|---|---|---|
| `documents_compared` | int | số tài liệu kho được so | `22` |
| `rejected` | array of `{id, error_code, reason}` | mẫu của thư mục kho bị cổng chất lượng từ chối (không so) | `{"id": "S04", "error_code": "SCANNED_PDF", "reason": "no_text_layer"}` |
| `left_out_same_file` | array of string | mã mẫu bỏ vì trùng byte với file đem kiểm tra | `[]` |

### `summary`

| Trường | Kiểu | Ý nghĩa | Ví dụ |
|---|---|---|---|
| `word_coverage` | float | **% trùng hiển thị**: từ trùng / từ hợp lệ | `0.2963` |
| `sentence_ratio` | float | câu có từ trùng / câu hợp lệ | `0.2697` |
| `level` | string | mức: `"low"` (< 2%), `"medium"`, `"high"` (> 15%); tiếng Việt: thấp / trung bình / cao | `"high"` |
| `eligible_words` | int | từ hợp lệ (mẫu số của %) | `2008` |
| `eligible_sentences` | int | câu hợp lệ (đủ dài, trong vùng được so) | `89` |
| `matched_words` | int | từ trùng (tử số của %); = tổng `sources[].words` | `595` |
| `verbatim_words` | int | từ trùng thuộc cặp câu nguyên văn (sim ≥ 0,90) | `595` |
| `near_verbatim_words` | int | từ trùng thuộc cặp câu gần nguyên văn (0,70 ≤ sim < 0,90) | `0` |
| `excluded_tokens` | object `{tên: số}` | token không tính: theo vùng (`cover`, `toc`, `list_of_figures`, `header_footer`, `caption`, `references`, `appendix`, `code`, `unreadable`, chỉ có khi > 0) và luôn có `short_sentences`, `common_sentences`, `boilerplate_sentences` | `{"header_footer": 52, "short_sentences": 73, …}` |
| `excluded_ratio` | object `{vùng: tỷ lệ}` | phần token của mỗi vùng không so / tổng token | `{"header_footer": 0.0244}` |
| `high_exclusion` | bool | vùng không so chiếm > 40% (chỉ cảnh báo) | `false` |

Ngưỡng mức và sim nằm trong config (`PLAGCHECK_SCORING__LEVEL_LOW_BELOW`, `…LEVEL_HIGH_ABOVE`, `PLAGCHECK_ALIGN__SIM_VERBATIM`…); con số ở trên là mặc định.

### `sources[]`

Sắp theo số từ giảm dần, bằng nhau thì theo mã.

| Trường | Kiểu | Ý nghĩa | Ví dụ |
|---|---|---|---|
| `id` | string | mã tài liệu nguồn (`S01…S33`; file kho chưa có mã: `C01…`) | `"S33"` |
| `coverage` | float | phần % trùng của nguồn này (tổng các nguồn = `word_coverage`, sai lệch làm tròn) | `0.0876` |
| `words` | int | số từ trùng gán cho nguồn (mỗi từ chỉ gán cho một nguồn) | `176` |
| `sentences` | int | số câu của bài có từ gán cho nguồn | `8` |
| `passages` | int | số đoạn trùng với nguồn | `1` |

Tên file nguồn **không** có trong `result.json` (chỉ có trong report.pdf / highlight.pdf, dạng `S33 – <tên file>`). Bảng mã ↔ tên file: `eval/out/sample_ids.tsv` (git-ignored, chứa họ tên; UI demo chỉ nên hiện mã).

### `passages[]`, `common[]`, `boilerplate[]`

`passages[]` là `{source_id, matches: [cặp câu]}`, một đoạn = các câu liền nhau trùng với cùng một nguồn. `common[]` và `boilerplate[]` là danh sách phẳng các cặp câu. Một cặp câu:

| Trường | Kiểu | Ý nghĩa | Ví dụ |
|---|---|---|---|
| `check_sentence` | int | chỉ số câu trong bài | `4` |
| `check_page` | int | trang của câu trong bài | `1` |
| `check_text` | string | **văn bản** câu của bài | `"…"` |
| `source_id` | string | mã nguồn | `"S33"` |
| `source_sentence` | int | chỉ số câu trong nguồn | `336` |
| `source_page` | int | trang của câu trong nguồn | `50` |
| `source_text` | string | **văn bản** câu của nguồn | `"…"` |
| `sim` | float | độ giống (LCS trên âm tiết), 0–1 | `0.9286` |
| `label` | string | `"verbatim"` (nguyên văn) hoặc `"near_verbatim"` (gần nguyên văn) | `"verbatim"` |
| `common` | bool | câu phổ biến (không tính) | `false` |
| `boilerplate` | bool | câu khuôn mẫu (không tính) | `false` |

`check_text` / `source_text` là nội dung đồ án thật: UI demo không gửi ra ngoài, không ghi log.

**Đánh số `[n]` của report khác thứ tự `passages[]`.** Report chỉ giữ đoạn có ít nhất một từ được tô (từ được gán cho đoạn đó), rồi sắp theo trang của từ được tô đầu tiên, câu đầu của đoạn, mã nguồn. Vì vậy:

- `report_passages` ≤ `len(passages)`, không phải luôn bằng;
- `passages[i]` không được bảo đảm là `[i+1]`. Muốn gần đúng: sắp `passages[]` theo (`matches[0].check_page`, `matches[0].check_sentence`, `source_id`). Muốn khớp tuyệt đối: lấy số `[n]` từ report / highlight. Thêm trường `number` (và `color`) vào `result.json` là việc sau demo, cần sửa `src/` (chưa làm).
- Đo 2026-12-07 trên 3 ca `make demo` (21, 4, 39 đoạn) và `make check FILE=S17` (2 đoạn): `report_passages` = `len(passages)`, và thứ tự nguồn của `passages[]` trùng thứ tự `[1]…[n]` trong popup của highlight.pdf. UI demo có thể dùng `passages[i]` ↔ `[i+1]` cho các ca này.

## 3. `make check`: mã thoát và thông báo

Thành công (mã 0), stdout:

```
<tên>: <x,y>% trùng · mức <thấp|trung bình|cao> · <n> đoạn · so với <m> tài liệu
    storage/demo/live/<tên>/report.pdf
    storage/demo/live/<tên>/highlight.pdf
    storage/demo/live/<tên>/result.json
```

`<x,y>%` là `summary.word_coverage` (dấu phẩy thập phân), `<n>` là `report_passages`.

Lỗi: stdout trống; trên stderr một dòng bắt đầu bằng `LỖI `, dạng `LỖI <MÃ>: <thông báo>[ (<chi tiết>)]`. Stderr còn có log của engine (dòng bắt đầu bằng ngày giờ, chỉ có số đếm) và có thể có dòng trống: UI tìm dòng bắt đầu bằng `LỖI `.

| Mã lỗi | Mã thoát | Khi nào | Chi tiết |
|---|---|---|---|
| `FILE_NOT_FOUND` | 2 | không thấy file (trong Docker chỉ thấy thư mục repo) | |
| `NOT_PDF` | 2 | không có `%PDF-` trong 1 KB đầu của file | |
| `NO_CORPUS` | 2 | không thấy `data/samples` | đường dẫn |
| `SCANNED_PDF` | 3 | bản scan / chữ vẽ thành hình | `image_pages`, `no_text_layer` |
| `UNREADABLE_TEXT` | 3 | lớp chữ là rác (font hỏng) | ví dụ `low_syllable_ratio` |
| `ENCRYPTED_PDF` | 3 | PDF có mật khẩu | |
| `TOO_LARGE` | 3 | vượt giới hạn dung lượng / số trang | ví dụ `file_too_large` |
| `INTERNAL` | 1 | PDF hỏng làm parser lỗi, hoặc lỗi chương trình | tên lớp exception |

Ví dụ: `LỖI NOT_PDF: file không phải PDF (không có %PDF- trong 1 KB đầu)`.

**Mã thoát qua make.** GNU make trả **2** cho mọi lỗi của lệnh con và in thêm `make: *** [Makefile:<dòng>: check] Error <mã thật>` trên stderr. UI cần mã thật thì gọi thẳng (cùng thư mục repo):

```
docker compose run --rm tools python -m eval.check_live data/check/bai.pdf
```

## 4. Bảng màu nguồn

`result.json` **không** có trường màu. Màu suy ra từ vị trí của nguồn trong `sources[]` (report làm đúng như vậy):

- nguồn thứ `i` (đếm từ 0) của `sources[]`, `i` < 16: `palette[i]`;
- `i` ≥ 16: gộp thành một dòng "Nguồn khác (k nguồn)", màu `#bdbdbd`;
- đoạn (`passages[]`) có màu của nguồn `source_id`;
- cặp câu trong `common[]` / `boilerplate[]` không tô.

| i | Màu | | i | Màu |
|---|---|---|---|---|
| 0 | `#ffd54f` vàng | | 8 | `#9575cd` tím violet |
| 1 | `#4fc3f7` xanh nhạt | | 9 | `#e57373` đỏ |
| 2 | `#81c784` xanh lá | | 10 | `#64b5f6` xanh dương |
| 3 | `#f06292` hồng | | 11 | `#aed581` xanh lá nhạt |
| 4 | `#ba68c8` tím | | 12 | `#ffb74d` hổ phách |
| 5 | `#ff8a65` cam | | 13 | `#a1887f` nâu |
| 6 | `#4db6ac` xanh ngọc | | 14 | `#f8bbd0` hồng nhạt |
| 7 | `#dce775` vàng chanh | | 15 | `#80deea` xanh lơ |
| | | | khác | `#bdbdbd` xám |

Bảng trên là mặc định của `Settings.report.palette` / `report.other_color` (`src/plagcheck/config.py`), đổi được bằng env `PLAGCHECK_REPORT__PALETTE` (JSON array) và `PLAGCHECK_REPORT__OTHER_COLOR`. Demo dùng mặc định. Highlight tô màu này với độ trong suốt; UI muốn giống highlight thì dùng nền màu này, chữ đen.

## 5. Mẫu rút gọn: ca (b) `b_nguyen_doan/result.json`

Số lấy từ lần chạy `make demo` ngày 2026-12-07. Văn bản câu thay bằng `"…"` (là câu của đồ án thật); `rejected` và `matches` cắt bớt (`// …` không có trong file thật, JSON thật không có chú thích).

```jsonc
{
 "check_id": "CHECK",
 "document": {"pages": 5, "pages_without_text": 0, "extractor": "pdfplumber",
              "code_detection": "font", "pages_unreadable": 0},
 "corpus": {
  "documents_compared": 22,
  "rejected": [
   {"id": "S01", "error_code": "SCANNED_PDF", "reason": "image_pages"},
   {"id": "S26", "error_code": "TOO_LARGE", "reason": "file_too_large"},
   {"id": "S28", "error_code": "UNREADABLE_TEXT", "reason": "low_syllable_ratio"}
   // … 8 mẫu bị từ chối
  ],
  "left_out_same_file": []
 },
 "summary": {
  "word_coverage": 0.2963, "sentence_ratio": 0.2697, "level": "high",
  "eligible_words": 2008, "eligible_sentences": 89, "matched_words": 595,
  "verbatim_words": 595, "near_verbatim_words": 0,
  "excluded_tokens": {"header_footer": 52, "short_sentences": 73,
                      "common_sentences": 0, "boilerplate_sentences": 0},
  "excluded_ratio": {"header_footer": 0.0244},
  "high_exclusion": false
 },
 "sources": [
  {"id": "S33", "coverage": 0.0876, "words": 176, "sentences": 8, "passages": 1},  // #ffd54f
  {"id": "S14", "coverage": 0.0827, "words": 166, "sentences": 7, "passages": 1},  // #4fc3f7
  {"id": "S07", "coverage": 0.0717, "words": 144, "sentences": 5, "passages": 1},  // #81c784
  {"id": "S10", "coverage": 0.0543, "words": 109, "sentences": 4, "passages": 1}   // #f06292
 ],
 "passages": [
  {"source_id": "S33", "matches": [
   {"check_sentence": 4, "check_page": 1, "check_text": "…",
    "source_id": "S33", "source_sentence": 336, "source_page": 50, "source_text": "…",
    "sim": 1.0, "label": "verbatim", "common": false, "boilerplate": false}
   // … 8 cặp câu
  ]},
  {"source_id": "S07", "matches": [/* 5 cặp, trang 3 ↔ S07 trang 49 */]},
  {"source_id": "S10", "matches": [/* 4 cặp, trang 3–4 ↔ S10 trang 3 */]},
  {"source_id": "S14", "matches": [
   {"check_sentence": 93, "check_page": 5, "check_text": "…",
    "source_id": "S14", "source_sentence": 6, "source_page": 4, "source_text": "…",
    "sim": 0.9286, "label": "verbatim", "common": false, "boilerplate": false}
   // … 7 cặp câu
  ]}
 ],
 "common": [],
 "boilerplate": [],
 "seconds": {"corpus_index": 1.896, "check_extract_index": 0.348,
             "retrieve": 0.0, "align": 0.002, "score": 0.0},
 "report_passages": 4
}
```

Ở ca này 4 đoạn của `passages[]` trùng đúng thứ tự `[1]…[4]` của report (S33, S07, S10, S14). Màu của đoạn theo `sources[]`: đoạn S07 màu `#81c784` dù là đoạn `[2]`.
