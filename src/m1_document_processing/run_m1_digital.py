"""
src/m1_document_processing/run_m1_digital.py
[PHỤ TRÁCH: NGƯỜI 1] - Tầng 3A của Module 1:
Script điều phối thực thi nhánh PDF Điện tử: Đọc các tệp PDF trong data/raw/digital_pdf/,
chạy qua Tầng 1A + Tầng 2 và xuất tệp JSON DocumentRepresentation ra data/processed_blocks/.
"""

import argparse
from collections import Counter
from pathlib import Path

from src.schemas import DocumentRepresentation
from src.m1_document_processing.pdf_extractor import extract_lines_from_digital_pdf
from src.m1_document_processing.block_aggregator import aggregate_lines_to_spatial_blocks


def process_single_digital_pdf(pdf_path: Path, output_dir: Path) -> DocumentRepresentation:
    """
    Xử lý trọn gói 1 tệp PDF điện tử và lưu kết quả JSON ra thư mục output_dir.

    YÊU CẦU XỬ LÝ (TODO):
        1. Lấy doc_id từ tên tệp (pdf_path.stem).
        2. Gọi extract_lines_from_digital_pdf(pdf_path) lấy (raw_lines, total_pages).
        3. Gọi aggregate_lines_to_spatial_blocks(raw_lines, total_pages) lấy danh sách SpatialBlock.
        4. Khởi tạo đối tượng DocumentRepresentation (is_scanned=False).
        5. Tạo thư mục output_dir (nếu chưa có) và lưu tệp <doc_id>_blocks.json bằng model_dump_json(indent=2).
        6. Trả về đối tượng DocumentRepresentation.
    """
    pass


def print_doc_summary(doc_repr: DocumentRepresentation) -> None:
    """
    In bảng tóm tắt kết quả phân đoạn khối của văn bản ra màn hình Terminal.

    YÊU CẦU XỬ LÝ (TODO):
        1. Dùng Counter thống kê số lượng khối theo từng nhãn region.
        2. In thông tin tổng quan: doc_id, total_pages, tổng số khối, phân bố vùng Nghị định 30.
        3. In thông tin xem trước của 5 khối đầu tiên và khối cuối cùng (block_id, trang, region, bbox, text).
    """
    pass


def main() -> None:
    """
    Hàm giao diện dòng lệnh (CLI) quét thư mục hoặc tệp PDF chỉ định để chạy hàng loạt.

    YÊU CẦU XỬ LÝ (TODO):
        1. Cấu hình argparse với 2 tham số --input (mặc định: "data/raw/digital_pdf")
           và --output (mặc định: "data/processed_blocks").
        2. Kiểm tra input_path là 1 tệp .pdf lẻ hay 1 thư mục chứa các tệp .pdf.
        3. Lặp qua danh sách tệp PDF, gọi process_single_digital_pdf() và print_doc_summary().
    """
    pass


if __name__ == "__main__":
    main()