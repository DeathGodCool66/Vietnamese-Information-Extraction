"""
src/m1_document_processing/ocr_extractor.py
[PHỤ TRÁCH: NGƯỜI 2] - Tầng 1B của Module 1:
Sử dụng PyMuPDF để kết xuất trang PDF Scan thành ảnh độ phân giải cao (300 DPI),
chạy PaddleOCR nhận diện văn bản tiếng Việt kèm tọa độ và điểm tin cậy (ocr_confidence),
sau đó chuẩn hóa về cấu trúc RawLine đồng nhất với nhánh PDF Điện tử.
"""

from pathlib import Path
from typing import List, Tuple
import re
import fitz  # PyMuPDF (dùng để render trang PDF Scan thành ảnh 300 DPI)
import numpy as np

# Nạp tái sử dụng cấu trúc RawLine và các bộ lọc nhiễu từ Tầng 1A của Người 1
from src.m1_document_processing.pdf_extractor import (
    RawLine,
    is_digital_signature_stamp,
    is_isolated_page_number,
)


def _normalize_ocr_text_artifacts(text: str) -> str:
    """
    Tiền xử lý và sửa các lỗi nhận dạng ký tự quang học (OCR noise) phổ biến ở đầu dòng
    để bộ gom khối block_aggregator.py nhận diện đúng từ khóa cấu trúc Nghị định 30.

    Args:
        text: Chuỗi văn bản thô do PaddleOCR nhận diện trên 1 dòng.

    Returns:
        Chuỗi văn bản đã được làm sạch khoảng trắng và chuẩn hóa lỗi OCR cơ bản.

    YÊU CẦU XỬ LÝ (TODO):
        1. Cắt khoảng trắng thừa 2 đầu và gộp khoảng trắng kép bằng re.sub(r"\\s+", " ", text).
        2. Sửa một số lỗi nhận diện dấu tiếng Việt phổ biến ở từ khóa đầu dòng nếu có
           (ví dụ: "Điệu 1.", "ĐIêu 1." -> "Điều 1.").
    """
    pass


def _polygon_to_rect_bbox(polygon: List[List[float]]) -> List[float]:
    """
    Chuyển đổi tọa độ 4 đỉnh đa giác của PaddleOCR về hộp chữ nhật [x_min, y_min, x_max, y_max].

    Args:
        polygon: Danh sách 4 điểm [[x0, y0], [x1, y1], [x2, y2], [x3, y3]].

    Returns:
        Danh sách 4 số thực [x_min, y_min, x_max, y_max] làm tròn 2 chữ số thập phân.

    YÊU CẦU XỬ LÝ (TODO):
        1. Tách danh sách hoành độ xs = [pt[0] for pt in polygon] và tung độ ys = [pt[1] for pt in polygon].
        2. Trả về [round(min(xs), 2), round(min(ys), 2), round(max(xs), 2), round(max(ys), 2)].
    """
    pass


def extract_lines_from_scanned_pdf(
    pdf_path: Path,
    ocr_engine,
    dpi: int = 300,
    min_confidence: float = 0.35,
) -> Tuple[List[RawLine], int]:
    """
    Hàm chính của Tầng 1B: Đọc tệp PDF Scan bằng PaddleOCR và trả về danh sách RawLine.

    Args:
        pdf_path: Đường dẫn tới tệp PDF Scan / Ảnh chụp.
        ocr_engine: Thực thể PaddleOCR đã khởi tạo (PaddleOCR(use_angle_cls=True, lang='vi')).
        dpi: Độ phân giải khi chuyển trang PDF sang ảnh (mặc định 300 DPI).
        min_confidence: Ngưỡng lọc bỏ các vết bẩn/con dấu bị nhận nhầm thành chữ có điểm tin cậy quá thấp.

    Returns:
        Tuple gồm: (danh_sách_RawLine, tổng_số_trang) — giống hệt kiểu trả về của extract_lines_from_digital_pdf.

    YÊU CẦU XỬ LÝ (TODO):
        1. Mở tệp PDF bằng fitz.open(pdf_path) và lấy total_pages = len(doc).
        2. Duyệt qua từng trang (enumerate):
           - Kết xuất trang PDF thành ảnh: pix = page.get_pixmap(dpi=dpi, alpha=False).
           - Lấy kích thước trang ảnh: page_width = float(pix.width), page_height = float(pix.height).
           - Chuyển pix.samples thành mảng NumPy 3 chiều (H, W, 3) kiểu uint8.
           - Gọi ocr_engine.ocr(img_array, cls=True) để nhận diện các dòng trên trang.
           - Với mỗi dòng nhận diện được (polygon, (raw_text, conf_score)):
             + Nếu conf_score < min_confidence -> bỏ qua (lọc nhiễu vết mực/con dấu).
             + Chuẩn hóa chuỗi qua _normalize_ocr_text_artifacts(raw_text).
             + Quy đổi tọa độ qua _polygon_to_rect_bbox(polygon).
             + Kiểm tra qua is_digital_signature_stamp() và is_isolated_page_number() -> nếu True thì bỏ qua.
             + (Tùy chọn) Gom các cụm từ nằm cùng hàng ngang tương tự nhánh PDF điện tử nếu PaddleOCR tách rời.
             + Đóng gói thành đối tượng RawLine (với confidence=round(float(conf_score), 4)) và thêm vào danh sách.
        3. Đóng tài liệu doc.close() và trả về (extracted_lines, total_pages).
    """
    pass