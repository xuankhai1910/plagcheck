# Demo 2026-12-09: số đo, 2026-12-07

Lệnh: `make demo` (3 ca, kho 22 mẫu = mọi mẫu qua cổng chất lượng trừ S15, S17, S25), `PIPELINE_VERSION` m2.10, mặc định `gap_fill = adjacent` khối ≥ 2.

| Ca | Tài liệu | % trùng | Mức | Đoạn | Nguồn |
|---|---|---|---|---|---|
| (a) trộn nguồn | P07 của seed 20261204 (câu gốc từ S15) | 32,6% | cao | 21 | 11 |
| (b) chép nguyên đoạn | P01 của seed 20261204 (câu gốc từ S15) | 29,6% | cao | 4 | 4 |
| (c) mẫu ngoài kho | S25 | 8,2% | trung bình | 39 | 2 |

## 1. Ca (c): 8,2% của S25 gồm những gì

`python -m eval.demo_breakdown` (Docker): mỗi từ được tính gán cho match sở hữu nó (như scoring), tra nhãn so chéo của chủ dự án (`eval/labels/cross_check_labels.tsv`, m2.10) cho cặp câu của match.

| Nhãn | Cặp câu | Từ | % trên 11 623 từ hợp lệ | Phần của 8,2% |
|---|---|---|---|---|
| `chep` | 38 | 823 | 7,08% | **86,2%** |
| `khuon` | 11 | 132 | 1,14% | **13,8%** |
| không nhãn | 0 | 0 | 0% | 0% |

Theo nguồn và theo đoạn của report (nhãn của đoạn = nhãn của đa số từ được tô; 1 đoạn có hai nhãn):

| Nguồn | Từ `chep` | Từ `khuon` | Đoạn `chep` | Đoạn `khuon` | Tổng đoạn |
|---|---|---|---|---|---|
| S16 | 823 | 130 | 28 | 10 | 38 |
| S12 | 0 | 2 | 0 | 1 | 1 |
| **Tổng** | 823 | 132 | 28 | 11 | 39 |

- **7,1 điểm trong 8,2% là chép thật**: S25 chép phần đặc tả use case của S16 (cặp S16↔S25 chủ dự án đã gắn nhãn ở task 8).
- **1,1 điểm là khuôn mẫu lọt lưới** (11 đoạn: 10 với S16, 1 với S12). Chưa xem từng câu (chỉ đo); nguồn khả dĩ: câu khuôn mẫu không bị bộ lọc gắn nhãn, hoặc câu khuôn mẫu được luật lấp lỗ `adjacent` tính lại vì kề khối câu chép (đánh đổi chủ dự án chấp nhận ở task 13).
- Mọi cặp câu đều có nhãn: tập nhãn của so chéo phủ đủ ca này.
- Không sửa engine.

## 2. Chữ bị tách "c ần" trong PDF tổng hợp

**Nguyên nhân: trích xuất mẫu gốc, không phải bộ sinh.** Bộ sinh (`eval/make_plagiarism.write_pdf`) vẽ lại nguyên `IndexedSentence.text` của mẫu, tức các từ pdfplumber trích được. PDF của S15 đặt dấu thanh / mũ thành glyph riêng có khoảng hở, nên pdfplumber cắt âm tiết thành 2 từ ("c ần", "hi ển", "s ố"). P07 và P01 lấy câu gốc từ S15 nên mang lỗi này; câu chép từ kho thì sạch.

Số câu có mẫu "phụ âm + khoảng trắng + nguyên âm" trong text trích của từng mẫu (cache chỉ mục): S15 578/1567, S06 161/573, S24 80/341, S17 47/596, S11 10, S21 10, các mẫu còn lại ≤ 8.

Vì engine cũng nhận "c" và "ần" là 2 token, câu bị tách vẫn khớp với chính nó nhưng không khớp với bản viết đúng ở tài liệu khác. Cách sửa (backlog, **không** làm trước demo, không sinh lại bộ tổng hợp):

1. Bộ sinh: chỉ lấy câu gốc / câu chép không có âm tiết bị tách (lọc bằng `quality.classify`), hoặc vẽ lại theo token đã nối.
2. Trích xuất (lõi, cần đo trước / sau): nối mảnh khi hai mảnh liền nhau trên một dòng ghép thành một âm tiết hợp lệ mà từng mảnh thì không, đo trên 25 mẫu (số âm tiết dính, recall 5 seed).
