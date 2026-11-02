"""
src/m1_document_processing/run_m1_scanned.py
[PHỤ TRÁCH: NGƯỜI 2] - Tầng 3B của Module 1:
Script điều phối thực thi nhánh PDF Scan: Đọc các tệp PDF trong data/raw/scanned_pdf/,
chạy qua Tầng 1B (ocr_extractor.py) + Tầng 2 (block_aggregator.py của Người 1)
và xuất tệp JSON DocumentRepresentation ra data/processed_blocks/.
"""

import argparse
from pathlib import Path
from paddleocr import PaddleOCR

from src.schemas import DocumentRepresentation
from src.m1_document_processing.ocr_extractor import extract_lines_from_scanned_pdf
from src.m1_document_processing.block_aggregator import aggregate_lines_to_spatial_blocks
from src.m1_document_processing.run_m1_digital import print_doc_summary


def process_single_scanned_pdf(
    pdf_path: Path,
    output_dir: Path,
    ocr_engine: PaddleOCR,
) -> DocumentRepresentation:
    """
    Xử lý trọn gói 1 tệp PDF Scan và lưu kết quả JSON ra thư mục output_dir.

    YÊU CẦU XỬ LÝ (TODO):
        1. Lấy doc_id = pdf_path.stem.
        2. Gọi extract_lines_from_scanned_pdf(pdf_path, ocr_engine) để lấy (raw_lines, total_pages).
        3. Truyền raw_lines vào hàm aggregate_lines_to_spatial_blocks(raw_lines, total_pages)
           (tái sử dụng 100% bộ gom khối Nghị định 30 của Người 1).
        4. Đóng gói vào DocumentRepresentation với cờ is_scanned=True.
        5. Lưu thành tệp <doc_id>_blocks.json trong output_dir và trả về doc_repr.
    """
    pass


def main() -> None:
    """
    Hàm giao diện dòng lệnh (CLI) khởi tạo PaddleOCR 1 lần và quét thư mục data/raw/scanned_pdf/.

    YÊU CẦU XỬ LÝ (TODO):
        1. Thiết lập argparse với --input (mặc định: "data/raw/scanned_pdf")
           và --output (mặc định: "data/processed_blocks").
        2. Khởi tạo đối tượng ocr_engine = PaddleOCR(use_angle_cls=True, lang="vi") một lần duy nhất
           trước vòng lặp để không phải nạp lại trọng số mô hình ở mỗi file.
        3. Lặp qua từng tệp PDF Scan, gọi process_single_scanned_pdf() và print_doc_summary().
    """
    pass


if __name__ == "__main__":
    main()