# File check scan or digital
python src/build_dataset_catalog.py

# Hàm chạy thử module 1 đối với bản digital
python -m src.m1_document_processing.run_m1_digital

# Lưu ý: cập nhật phiên bản Python hạ xuống 3.12 để dùng OCR (chưa hỗ trợ cho bản 3.14)

# Module M1:
1. Version 1: Hoàn thiện pdf_extractor.py và block_aggregator.py

2. Version 2: 

- block_aggregator.py

    + thêm điều kiện _is_doc_type_heading (Bắt buộc mở block mới khi gặp Tên loại văn bản (Ô 5a)) vào hàm _is_major_structural_start.

    + trong _resolve_effective_column, ép các dòng khớp _is_doc_type_heading luôn nhận làn "FULL_OR_CENTER"

    + điều chỉnh r"^(Phần|Chương|Mục|Tiểu\s+mục|PHẦN|CHƯƠNG|MỤC|TIỂU\s+MỤC)\s+([IVXLCDM]+|\d+)(?!\.\d)\b"
    -> r"^(Phần|Chương|Mục|Tiểu\s+mục|PHẦN|CHƯƠNG|MỤC|TIỂU\s+MỤC)\s+([IVXLCDM]+|\d+)(?!\.\d)\b"
    Tránh câu viện dẫn "trích dẫn từ mục 6.5" bị lầm tưởng thành tiêu đề cấu trúc Mục (theo NDD30 là Mục or MỤC)

    + Thêm phần xử lý vùng Footer trong _resolve_effective_column

3. Version 3

- pdf_extractor.py

    + Chỉnh sửa điều kiện ngắt cột.

    + Thêm điều kiện xóa bỏ dấu "--------" thừa trong văn bản

- block-aggregator.py

    + Chỉnh sửa ngưỡng cột RIGHT trong _get_column_zone:
    x_min >= page_width * 0.38 -> 0.40
    center_x > page_width * 0.52 -> 0.58

    + Thêm logic đảm bảo tất cả các câu "Căn cứ" liên tiếp được gom chugn 1 block.

4. Version 4

- pdf_extractor.py

    + chỉnh sửa điều kiện ngắt đầu trang để tránh ngắt câu có từ "cộng"
    w[4].upper() == "CỘNG" -> w[4] == "CỘNG"

5. Version 5 (final)

- block_aggregator.py:

    + điều chỉnh giải hạn x_max từ 0.62 lên 0.72 trong phần xử lý Footer trong _resolve_effective_column nhằm lấy trọn nội dung dài phần nơi nhận.

    




