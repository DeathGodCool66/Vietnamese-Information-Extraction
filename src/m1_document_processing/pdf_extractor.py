"""
src/m1_document_processing/pdf_extractor.py
Tầng 1 của Module 1 (Pha 2A):
Sử dụng PyMuPDF (fitz) để bóc tách các dòng văn bản (RawLine) kèm tọa độ
hình học [x_min, y_min, x_max, y_max] và kích thước trang từ tệp PDF điện tử.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import List
import re
import fitz  # PyMuPDF


@dataclass
class RawLine:
    """Đơn vị dòng văn bản thô trích xuất từ PDF hoặc OCR trước khi gom khối."""
    page_number: int
    text: str
    bbox: List[float]          # [x_min, y_min, x_max, y_max]
    page_width: float
    page_height: float
    confidence: float = 1.0    # Bằng 1.0 đối với PDF điện tử


DIGITAL_SIGNATURE_STAMP_PATTERNS = [
    r"^cơ\s*quan\s*phát\s*hành\s*:",
    r"^người\s*ký\s*:",
    r"^email\s*:",
    r"^thời\s*gian\s*ký\s*:",
    r"^ký\s*bởi\s*:",
    r"^ngày\s*ký\s*:",
    r"^cơ\s*quan\s*:",
]


def is_digital_signature_stamp(text: str, bbox: List[float], page_height: float, page_num: int) -> bool:
    """Kiểm tra dòng văn bản có thuộc khung chữ ký số phát hành ở lề trên trang 1 không."""
    if page_num != 1:
        return False
    if bbox[3] > page_height * 0.10:
        return False

    clean_lower = text.strip().lower()
    return any(re.search(pattern, clean_lower) for pattern in DIGITAL_SIGNATURE_STAMP_PATTERNS)


def is_isolated_page_number(text: str, bbox: List[float], page_height: float) -> bool:
    """Loại bỏ số thứ tự trang đứng độc lập ở lề trên cùng hoặc lề dưới cùng."""
    clean = text.strip()
    if not re.fullmatch(r"\d{1,3}", clean):
        return False
    y_min, y_max = bbox[1], bbox[3]
    return (y_max < page_height * 0.10) or (y_min > page_height * 0.92)


def is_decorative_separator_line(text: str) -> bool:
    """Loại bỏ các dòng chỉ chứa ký tự gạch ngang / gạch dưới trang trí (ví dụ: '––––––––', '____________')."""
    clean = text.strip()
    if not clean:
        return True
    return bool(re.fullmatch(r"[\-–—_=\*\s\.]{2,}", clean))


def _reconstruct_lines_from_words(words: list, page_width: float) -> list[tuple[str, List[float]]]:
    """
    Gom các từ (words) nằm trên cùng một hàng ngang (cùng độ cao Y) và sắp xếp
    từ trái sang phải theo trục X. Tự động tách cột Trái và cột Phải ở Header/Footer.
    """
    if not words:
        return []

    words_sorted = sorted(words, key=lambda w: (round((w[1] + w[3]) / 2.0, 1), w[0]))

    y_rows = []
    for w in words_sorted:
        w_y_center = (w[1] + w[3]) / 2.0
        placed = False
        for row in y_rows:
            row_y_center = sum((item[1] + item[3]) / 2.0 for item in row) / len(row)
            if abs(w_y_center - row_y_center) <= 5.0:
                row.append(w)
                placed = True
                break
        if not placed:
            y_rows.append([w])

    reconstructed = []
    for row in y_rows:
        row.sort(key=lambda w: w[0])
        sub_lines = [[row[0]]]
        for w in row[1:]:
            prev_w = sub_lines[-1][-1]
            x_gap = w[0] - prev_w[2]

            # Ngắt thành 2 cột nếu:
            # 1) Khoảng trống ngang > 28pt
            # 2) Hoặc vượt qua ranh giới giữa cột Trái và cột Phải ở Header (ví dụ trước chữ "CỘNG HÒA")
            crosses_header_midline = (
                prev_w[2] <= page_width * 0.45
                and w[0] >= page_width * 0.40
                and (x_gap > 14.0 or w[4] == "CỘNG")
            )

            if x_gap > 28.0 or crosses_header_midline:
                sub_lines.append([w])
            else:
                sub_lines[-1].append(w)

        for sub in sub_lines:
            line_text = " ".join(item[4] for item in sub).strip()
            line_text = re.sub(r"\s+", " ", line_text)
            if not line_text or is_decorative_separator_line(line_text):
                continue
            x_min = round(min(float(item[0]) for item in sub), 2)
            y_min = round(min(float(item[1]) for item in sub), 2)
            x_max = round(max(float(item[2]) for item in sub), 2)
            y_max = round(max(float(item[3]) for item in sub), 2)
            reconstructed.append((line_text, [x_min, y_min, x_max, y_max]))

    return reconstructed


def extract_lines_from_digital_pdf(pdf_path: Path) -> tuple[List[RawLine], int]:
    """Trích xuất danh sách các dòng văn bản (RawLine) từ tệp PDF điện tử."""
    doc = fitz.open(pdf_path)
    total_pages = len(doc)
    extracted_lines: List[RawLine] = []

    for page_idx, page in enumerate(doc):
        page_num = page_idx + 1
        page_width = float(page.rect.width)
        page_height = float(page.rect.height)

        words = page.get_text("words")
        reconstructed_lines = _reconstruct_lines_from_words(words, page_width)

        for line_text, bbox in reconstructed_lines:
            if is_digital_signature_stamp(line_text, bbox, page_height, page_num):
                continue
            if is_isolated_page_number(line_text, bbox, page_height):
                continue

            extracted_lines.append(
                RawLine(
                    page_number=page_num,
                    text=line_text,
                    bbox=bbox,
                    page_width=page_width,
                    page_height=page_height,
                    confidence=1.0,
                )
            )

    doc.close()
    return extracted_lines, total_pages