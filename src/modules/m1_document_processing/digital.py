"""Digital PDF line extraction and PDF type detection for M1 (PyMuPDF)."""

import re
from pathlib import Path
from typing import Literal

import pymupdf  # PyMuPDF

from src.contract.models import DocumentInput, DocumentRepresentation, SourceLine

DIGITAL_SIGNATURE_STAMP_PATTERNS = (
    r"^cơ\s*quan\s*phát\s*hành\s*:",
    r"^người\s*ký\s*:",
    r"^email\s*:",
    r"^thời\s*gian\s*ký\s*:",
    r"^ký\s*bởi\s*:",
    r"^ngày\s*ký\s*:",
    r"^cơ\s*quan\s*:",
)

MIN_AVG_CHARS_PER_PAGE = 50
MIN_SCAN_IMAGE_COVERAGE = 0.35


def is_digital_signature_stamp(text: str, norm_bbox: list[float], page_num: int) -> bool:
    """Kiểm tra dòng có thuộc khung chữ ký số phát hành ở 10% trên cùng trang 1 không."""
    if page_num != 1 or norm_bbox[3] > 0.10:
        return False
    clean_lower = text.strip().lower()
    return any(re.search(pattern, clean_lower) for pattern in DIGITAL_SIGNATURE_STAMP_PATTERNS)


def is_isolated_page_number(text: str, norm_bbox: list[float]) -> bool:
    """Loại bỏ số trang đứng độc lập ở lề trên (<10%) hoặc lề dưới (>92%)."""
    clean = text.strip()
    if not re.fullmatch(r"\d{1,3}", clean):
        return False
    return norm_bbox[3] < 0.10 or norm_bbox[1] > 0.92


def is_decorative_separator_line(text: str) -> bool:
    """Loại bỏ dòng chỉ gồm ký tự gạch ngang / gạch dưới trang trí."""
    clean = text.strip()
    if not clean:
        return True
    return bool(re.fullmatch(r"[\-–—_=\*\s\.]{2,}", clean))


def _normalize_bbox(
    bbox: list[float], page_width: float, page_height: float
) -> list[float]:
    """Chuẩn hóa tọa độ điểm về [0.0, 1.0] và đảm bảo đúng kiểu float cho strict Pydantic."""
    if page_width <= 0 or page_height <= 0:
        raise ValueError(f"Invalid page size: width={page_width}, height={page_height}")

    x0 = min(max(float(bbox[0]) / page_width, 0.0), 1.0)
    y0 = min(max(float(bbox[1]) / page_height, 0.0), 1.0)
    x1 = min(max(float(bbox[2]) / page_width, 0.0), 1.0)
    y1 = min(max(float(bbox[3]) / page_height, 0.0), 1.0)

    return [
        round(min(x0, x1), 4),
        round(min(y0, y1), 4),
        round(max(x0, x1), 4),
        round(max(y0, y1), 4),
    ]


def _reconstruct_lines_from_words(
    words: list, page_width: float
) -> list[tuple[str, list[float]]]:
    """Gom các từ cùng hàng ngang, tách cột Trái/Phải ở Header và Footer."""
    if not words:
        return []

    words_sorted = sorted(words, key=lambda w: (round((w[1] + w[3]) / 2.0, 1), w[0]))

    y_rows: list[list] = []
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

    reconstructed: list[tuple[str, list[float]]] = []
    for row in y_rows:
        row.sort(key=lambda w: w[0])
        sub_lines = [[row[0]]]
        for w in row[1:]:
            prev_w = sub_lines[-1][-1]
            x_gap = w[0] - prev_w[2]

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
            line_text = re.sub(r"\s+", " ", " ".join(item[4] for item in sub)).strip()
            if not line_text:
                continue
            raw_bbox = [
                float(min(item[0] for item in sub)),
                float(min(item[1] for item in sub)),
                float(max(item[2] for item in sub)),
                float(max(item[3] for item in sub)),
            ]
            reconstructed.append((line_text, raw_bbox))

    return reconstructed

def _page_has_large_scan_image(page: pymupdf.Page) -> bool:
    """Kế thừa logic check_pdf_nature(): nhận diện trang chứa ảnh quét lớn."""
    page_area = max(float(page.rect.width * page.rect.height), 1.0)
    for img_info in page.get_images(full=True):
        xref = img_info[0]
        img_width, img_height = img_info[2], img_info[3]
        rects = page.get_image_rects(xref)

        if rects:
            # Dùng diện tích hiển thị thực tế để tránh nhận nhầm dấu mộc đỏ
            # có độ phân giải lớn nhưng hiển thị rất nhỏ trên trang Digital
            for rect in rects:
                if (rect.width * rect.height) / page_area >= MIN_SCAN_IMAGE_COVERAGE:
                    return True
        elif img_width >= 500 and img_height >= 500:
            # Dự phòng trường hợp ảnh nằm trong Form XObject không trả rect
            return True
    return False


def detect_pdf_type_from_text_layer(source_path: Path) -> Literal["digital", "scanned"]:
    """Phân loại PDF digital hay scanned bằng độ phủ ảnh quét + mật độ text thật."""
    if not source_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {source_path}")

    with pymupdf.open(source_path) as doc:
        total_pages = len(doc)
        if total_pages < 1:
            raise ValueError(f"PDF has no pages: {source_path}")

        scanned_pages = 0
        digital_pages = 0

        for page_idx, page in enumerate(doc):
            if _page_has_large_scan_image(page):
                scanned_pages += 1
                continue

            page_num = page_idx + 1
            page_width = float(page.rect.width)
            page_height = float(page.rect.height)
            words = page.get_text("words")

            page_chars = 0
            for line_text, raw_bbox in _reconstruct_lines_from_words(words, page_width):
                norm_bbox = _normalize_bbox(raw_bbox, page_width, page_height)
                if is_digital_signature_stamp(line_text, norm_bbox, page_num):
                    continue
                if is_isolated_page_number(line_text, norm_bbox):
                    continue
                if is_decorative_separator_line(line_text):
                    continue
                page_chars += len(line_text.replace(" ", ""))

            if page_chars >= MIN_AVG_CHARS_PER_PAGE:
                digital_pages += 1
            elif page.get_images(full=True):
                # Ít chữ nhưng có ảnh -> trang scan
                scanned_pages += 1
            # Ngược lại (ít chữ và không có ảnh) -> trang trắng thừa cuối văn bản, bỏ qua

    evaluated_pages = scanned_pages + digital_pages
    if evaluated_pages == 0:
        return "scanned"
    return "scanned" if (scanned_pages / evaluated_pages) >= 0.5 else "digital"


def extract_digital_document(source: DocumentInput) -> DocumentRepresentation:
    """Trích xuất các dòng văn bản kèm bbox chuẩn hóa [0, 1] từ PDF điện tử."""
    pdf_path = Path(source.source_path)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    lines: dict[str, SourceLine] = {}

    with pymupdf.open(pdf_path) as doc:
        total_pages = len(doc)
        if total_pages < 1:
            raise ValueError(f"PDF has no pages: {pdf_path}")

        for page_idx, page in enumerate(doc):
            page_num = page_idx + 1
            page_width = float(page.rect.width)
            page_height = float(page.rect.height)

            words = page.get_text("words")
            reconstructed = _reconstruct_lines_from_words(words, page_width)

            order = 0
            for line_text, raw_bbox in reconstructed:
                order += 1
                line_id = f"p{page_num}_l{order}"
                lines[line_id] = SourceLine(
                    id=line_id,
                    page=page_num,
                    text=line_text,
                    bbox=_normalize_bbox(raw_bbox, page_width, page_height),
                    reading_order=order,
                    ocr_confidence=None,
                )

    return DocumentRepresentation(
        document_id=source.document_id,
        total_pages=total_pages,
        lines=lines,
    )