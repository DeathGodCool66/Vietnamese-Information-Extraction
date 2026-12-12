# So sánh các pipeline trên pilot S5

10 tài liệu, 5 field mỗi tài liệu. Module 3 dùng gemini-3.5-flash-lite. Module 4 dùng gemini-3.5-flash-lite khi cần sửa.

| Pipeline | Hoàn thành | Bằng chứng M1 | Bằng chứng M2 | Đúng M3 | Đúng cuối | Ký tự M2/field | M2 (giây) | Token M3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| block_qwen_reranker | 10/10 | 102/108 | 98/108 | 46/50 | 46/50 | 1153.2 | 2.239 (n=10) | 2037.40 (n=10) |

Bằng chứng M2 được tính khi đoạn nhãn xuất hiện trong nội dung của một unit đã chọn. Khi chấm field, khóa vắng và giá trị null được xử lý riêng. Chuỗi được chuẩn hóa khoảng trắng và chữ hoa, chữ thường. Định dạng ngày được giữ nguyên.

Thời gian M2 là trung vị và token đầu vào M3 là trung bình theo tài liệu. Ký hiệu n cho biết số lượt có số đo của từng pipeline.

Các bảng dưới ghi độ phủ bằng chứng M2 và số field đúng ở đầu ra cuối trong mỗi ô.

### Theo field

| Pipeline | document_number | issue_date | signer_name | first_referenced_document_number | article_count |
| --- | ---: | ---: | ---: | ---: | ---: |
| block_qwen_reranker | 8/10 · 10/10 | 6/10 · 7/10 | 10/10 · 10/10 | 7/10 · 10/10 | 67/68 · 9/10 |

### Theo loại pdf

| Pipeline | digital | scanned |
| --- | ---: | ---: |
| block_qwen_reranker | 27/28 · 25/25 | 71/80 · 21/25 |

### Thay đổi từ module 3 đến đầu ra cuối

- block_qwen_reranker: 0 field từ sai thành đúng, 0 field từ đúng thành sai.
