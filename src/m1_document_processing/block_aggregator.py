"""
src/m1_document_processing/block_aggregator.py
Tầng 2 của Module 1 (Dùng chung cho cả PDF Điện tử & PDF Scan):
Gom các dòng văn bản rời rạc (RawLine) thành các đơn vị truy xuất (RetrievalUnit)
và đóng gói DocumentRepresentation dựa trên:
1. Quy chuẩn thể thức Phụ lục I - Nghị định 30/2020/NĐ-CP (Ô số 1 -> 14).
2. Phân tích Hình học Bố cục (Geometric Paragraph Boundary: delta_y, x_min indent, x_max wrap).
3. Gom thích ứng theo Ngưỡng dung lượng ngữ cảnh (Adaptive Grouping <= 180 từ cho PhoBERT).
-> Cái này tham khảo cho module 2 (không ảnh hưởng đến module 1), khi nào làm module 2 chỉnh sau.
"""

"""
Tất cả nội dung luật đã được note trong từng hàm.
"""

from typing import Dict, List, Optional
import re

from src.models import DocumentRepresentation, RetrievalUnit, SourceLine
from src.m1_document_processing.pdf_extractor import RawLine


def _get_column_zone(bbox: List[float], page_width: float) -> str:
    """
    Luật 1: Phân làn cột ngang trên trang A4 theo Sơ đồ Mục IV.2 Nghị định 30/2020/NĐ-CP.
    Lưu ý: Lề trái chuẩn NĐ30 (30-35mm ~ 0.143) rộng gấp đôi lề phải (15-20mm ~ 0.071),
    nên trục căn giữa của vùng soạn thảo nằm quanh X ~ 0.535 * page_width.
    """
    x_min, x_max = bbox[0], bbox[2]
    center_x = (x_min + x_max) / 2.0
    width = x_max - x_min

    # Dòng trải rộng >= 55% trang -> Dòng toàn trang
    if width >= page_width * 0.55:
        return "FULL_OR_CENTER"

    # Nằm gọn ở nửa bên trái (Ô 2, 3 Header trái hoặc Ô 9b Nơi nhận)
    if x_max <= page_width * 0.52 and center_x < page_width * 0.38:
        return "LEFT"

    # Nằm gọn ở nửa bên phải (Ô 1, 4 Header phải hoặc Ô 7a, 7b, 8 Chữ ký):
    # Cột phải thực sự luôn có center_x >= 0.58 * page_width hoặc x_min >= 0.44 * page_width
    if x_min >= page_width * 0.40 and center_x >= page_width * 0.58:
        return "RIGHT"

    return "FULL_OR_CENTER"


MAJOR_STRUCTURAL_PATTERNS_CASE_SENSITIVE = [
    r"^(QUYẾT\s+ĐỊNH|NGHỊ\s+QUYẾT|CHỈ\s+THỊ|THÔNG\s+BÁO)\s*:\s*$",
    r"^(Phần|Chương|Mục|Tiểu\s+mục|PHẦN|CHƯƠNG|MỤC|TIỂU\s+MỤC)\s+([IVXLCDM]+|\d+)(?!\.\d)(?!\s+(Điều|điều|khoản|như\s+sau)\b)\b",
    r"^(Điều|ĐIỀU|Article|Section)\s+\d+[\.\:\s]",
    r"^[IVXLCDM]{1,4}\.\s+[A-ZÀ-ỸĐ]",
    r"^\d{1,2}(\.\d{1,2})*\.\s+[A-ZÀ-ỸĐ]",
    r"^(Nơi\s+nhận|NƠI\s+NHẬN|Kính\s+gửi|KÍNH\s+GỬI)\s*:",
    r"^(Theo|Xét)\s+đề\s+nghị\s+của\b",
]


DOC_TYPE_TITLE_PATTERNS = [
    r"^QUYẾT\s+ĐỊNH$", r"^NGHỊ\s+QUYẾT$", r"^THÔNG\s+BÁO$", r"^CÔNG\s+VĂN$",
    r"^KẾ\s+HOẠCH$", r"^CHỈ\s+THỊ$", r"^TỜ\s+TRÌNH$", r"^BÁO\s+CÁO$",
    r"^HƯỚNG\s+DẪN$", r"^QUY\s+ĐỊNH$", r"^QUY\s+CHẾ$", r"^ĐỀ\s+ÁN$", r"^PHƯƠNG\s+ÁN$",
]

ISSUING_AUTHORITY_LINE_PATTERNS = [
    r"^ỦY\s+BAN\s+NHÂN\s+DÂN\b",
    r"^CHỦ\s+TỊCH\s+ỦY\s+BAN\s+NHÂN\s+DÂN\b",
    r"^HỘI\s+ĐỒNG\s+NHÂN\s+DÂN\b",
    r"^THỦ\s+TƯỚNG\s+CHÍNH\s+PHỦ$",
    r"^CHÍNH\s+PHỦ$",
    r"^BỘ\s+TRƯỞNG\b",
    r"^TRƯỞNG\s+BAN\b",
    r"^BAN\s+CHỈ\s+ĐẠO\b",
]


def _is_doc_type_heading(text: str) -> bool:
    """Luật 3: Kiểm tra dòng có phải là Tên loại văn bản đứng độc lập (Ô 5a) không."""
    stripped = text.strip().upper()
    return any(re.fullmatch(p, stripped) for p in DOC_TYPE_TITLE_PATTERNS)


def _is_issuing_authority_heading(text: str) -> bool:
    """Kiểm tra dòng thẩm quyền ban hành in hoa nằm giữa trang ngay trước phần Căn cứ."""
    stripped = text.strip()
    if stripped != stripped.upper():
        return False
    return any(re.search(p, stripped) for p in ISSUING_AUTHORITY_LINE_PATTERNS)


def _is_major_structural_start(text: str) -> bool:
    """Luật 2: Kiểm tra dòng có phải là đầu mục cấu trúc lớn bắt buộc tách Block mới không."""
    stripped = text.strip()
    if _is_doc_type_heading(stripped):
        return True
    return any(re.search(pattern, stripped) for pattern in MAJOR_STRUCTURAL_PATTERNS_CASE_SENSITIVE)


MAX_ADAPTIVE_BLOCK_WORDS = 180


def _should_break_body_paragraph(
    candidate_group: List[RawLine],
    curr_line: RawLine,
    body_left_margin: float,
) -> bool:
    """
    Luật 4 & Luật 5: Quyết định ngắt đoạn văn dựa trên Hình học Bố cục (Mục II.6.e NĐ30)
    kết hợp Gom thích ứng các điểm con (a, b, c) và cụm Căn cứ theo ngưỡng dung lượng từ.
    """
    last_line = candidate_group[-1]
    prev_text = last_line.text.strip()
    curr_text = curr_line.text.strip()
    line_height = max(curr_line.bbox[3] - curr_line.bbox[1], 10.0)

    # 1. Khoảng cách dọc delta_y lớn (> 1.65 lần chiều cao dòng -> ngắt đoạn)
    delta_y = curr_line.bbox[1] - last_line.bbox[3]
    if delta_y > max(line_height, last_line.bbox[3] - last_line.bbox[1]) * 1.65:
        return True

    # 2. Cô lập dòng Tiêu đề Điều ngắn hoặc dòng Thẩm quyền ban hành đứng riêng làm Block neo
    first_text = candidate_group[0].text.strip()
    if _is_issuing_authority_heading(first_text):
        # Nếu dòng tiếp theo vẫn là chữ IN HOA toàn bộ (dòng 2 của tên Ban Chỉ đạo) thì gom chung,
        # nếu sang dòng chữ thường ("Căn cứ...") thì ngắt khối!
        return curr_text != curr_text.upper() or bool(re.match(r"^Căn\s+cứ\b", curr_text, re.I))

    if len(candidate_group) == 1 and re.match(
        r"^(Điều|ĐIỀU|Phần|Chương|Mục|Tiểu\s+mục)\s+([IVXLCDM]+|\d+)\b", first_text
    ):
        # Nếu là "Chương I" đứng riêng 1 mình, cho phép gom thêm dòng tiêu đề IN HOA ngay dưới nó ("QUY ĐỊNH CHUNG")
        if re.fullmatch(r"^(Phần|Chương|Mục|Tiểu\s+mục)\s+([IVXLCDM]+|\d+)", first_text, re.I) and (
            curr_text == curr_text.upper() and not re.match(r"^(Điều|ĐIỀU)\s+\d+", curr_text)
        ):
            return False
        if last_line.bbox[2] < curr_line.page_width * 0.82 and not prev_text.endswith(":"):
            return True

    # 3. Phát hiện Ngắt đoạn Hình học theo Mục II.6.e Nghị định 30
    prev_sentence_ended = (
        last_line.bbox[2] < curr_line.page_width * 0.82
        or prev_text.endswith((".", ";", ":", "!", "?"))
    )
    curr_is_indented = (curr_line.bbox[0] - body_left_margin) >= 14.0

    if prev_sentence_ended and curr_is_indented:
        current_words = sum(len(ln.text.split()) for ln in candidate_group)
        is_sub_point = bool(re.match(r"^([a-zđ]\)|[-\+•])\s+", curr_text, re.I))
        is_short_lead = (len(first_text.split()) <= 12 and not first_text.endswith(".")) or prev_text.endswith(":")
        is_legal_basis_chain = bool(
            re.match(r"^Căn\s+cứ\b", first_text, re.I) and re.match(r"^Căn\s+cứ\b", curr_text, re.I)
        )

        if current_words < MAX_ADAPTIVE_BLOCK_WORDS and (is_sub_point or is_short_lead or is_legal_basis_chain):
            return False

        return True

    return False


SIGNATORY_KEYWORDS = [
    r"\bTM\.", r"\bKT\.", r"\bTL\.", r"\bTUQ\.", r"\bQ\.",
    r"CHỦ\s+TỊCH", r"PHÓ\s+CHỦ\s+TỊCH", r"THỦ\s+TƯỚNG", r"PHÓ\s+THỦ\s+TƯỚNG",
    r"BỘ\s+TRƯỞNG", r"THỨ\s+TRƯỞNG", r"TRƯỞNG\s+BAN", r"PHÓ\s+TRƯỞNG\s+BAN",
    r"CHÁNH\s+VĂN\s+PHÒNG", r"GIÁM\s+ĐỐC", r"PHÓ\s+GIÁM\s+ĐỐC",
    r"HIỆU\s+TRƯỞNG", r"PHÓ\s+HIỆU\s+TRƯỞNG", r"CỤC\s+TRƯỞNG", r"VỤ\s+TRƯỞNG",
    r"ĐẠI\s+DIỆN\s+BÊN",
]


def _is_signatory_gap(line_col: str, last_col: str, group_text_upper: str, delta_y: float) -> bool:
    """Luật 6: Nối chức vụ (Ô 7a) và họ tên người ký (Ô 7b) qua khoảng trống đóng dấu đỏ (Ô 7c, 8)."""
    if line_col == "RIGHT" and last_col == "RIGHT" and (0.0 <= delta_y <= 165.0):
        return any(re.search(kw, group_text_upper) for kw in SIGNATORY_KEYWORDS)
    return False


def _normalize_bbox(bbox: List[float], page_width: float, page_height: float) -> List[float]:
    """Luật 7: Chuẩn hóa tọa độ bbox từ Point/Pixel về miền [0.0, 1.0]."""
    x_min = max(0.0, min(1.0, bbox[0] / page_width))
    y_min = max(0.0, min(1.0, bbox[1] / page_height))
    x_max = max(0.0, min(1.0, bbox[2] / page_width))
    y_max = max(0.0, min(1.0, bbox[3] / page_height))

    if x_max <= x_min:
        x_max = min(1.0, x_min + 0.001)
    if y_max <= y_min:
        y_max = min(1.0, y_min + 0.001)

    return [round(x_min, 4), round(y_min, 4), round(x_max, 4), round(y_max, 4)]


def _estimate_body_left_margin(page_lines: List[RawLine]) -> float:
    """Ước lượng tọa độ lề trái chuẩn (x_min) của các dòng văn bản thân bài trên trang."""
    full_lines_x = [
        ln.bbox[0]
        for ln in page_lines
        if (ln.bbox[2] - ln.bbox[0]) >= ln.page_width * 0.55
    ]
    if full_lines_x:
        return min(full_lines_x)
    return page_lines[0].page_width * 0.14 if page_lines else 85.0


def _resolve_effective_column(
    line: RawLine,
    in_body_zone: bool,
    in_footer_zone: bool,
) -> str:
    """Xác định làn cột hiệu dụng của dòng dựa trên ngữ cảnh Header / Body / Footer."""
    text_stripped = line.text.strip()
    text_upper = text_stripped.upper()
    raw_col = _get_column_zone(line.bbox, line.page_width)

    if not in_body_zone and not in_footer_zone and _is_doc_type_heading(text_stripped):
        return "FULL_OR_CENTER"

    if in_footer_zone:
        if raw_col == "RIGHT":
            return "RIGHT"
        if line.bbox[0] <= line.page_width * 0.25 and line.bbox[2] <= line.page_width * 0.72:
            return "LEFT"
        return raw_col

    is_sig = raw_col == "RIGHT" and any(re.search(kw, text_upper) for kw in SIGNATORY_KEYWORDS)
    if in_body_zone and not is_sig:
        return "BODY_FLOW"

    return raw_col


def _merge_lines_on_page(page_lines: List[RawLine], page_num: int) -> List[List[RawLine]]:
    """Gom các dòng trên cùng 1 trang thành các nhóm dòng (mỗi nhóm ứng với 1 RetrievalUnit)."""
    if not page_lines:
        return []

    page_lines.sort(key=lambda ln: (round(ln.bbox[1], 1), ln.bbox[0]))
    body_left_margin = _estimate_body_left_margin(page_lines)

    page_groups: List[List[RawLine]] = []
    in_body_zone = page_num > 1
    in_footer_zone = False

    for line in page_lines:
        text_stripped = line.text.strip()
        text_upper = text_stripped.upper()

        # Nhận diện thời điểm bước vào phần Nội dung văn bản (Ô số 6) trên trang 1
        has_seen_doc_title = any(
            _is_doc_type_heading(grp[0].text) for grp in page_groups
        )
        if not in_body_zone and (
            re.search(
                r"^(CĂN\s+CỨ|XÉT\s+ĐỀ\s+NGHỊ|THEO\s+ĐỀ\s+NGHỊ|ĐIỀU\s+1\b|I\.\s+|1\.\s+|TRONG\s+CÔNG\s+TÁC)",
                text_upper,
            )
            or (has_seen_doc_title and _is_issuing_authority_heading(text_stripped))
        ):
            in_body_zone = True

        raw_col = _get_column_zone(line.bbox, line.page_width)
        is_signatory_line = raw_col == "RIGHT" and any(
            re.search(kw, text_upper) for kw in SIGNATORY_KEYWORDS
        )

        # Nhận diện thời điểm bước vào vùng Footer 2 cột (Nơi nhận & Chữ ký)
        if re.search(r"^NƠI\s+NHẬN\s*:", text_upper) or (in_body_zone and is_signatory_line):
            in_body_zone = False
            in_footer_zone = True

        line_col = _resolve_effective_column(line, in_body_zone, in_footer_zone)
        line_height = max(line.bbox[3] - line.bbox[1], 10.0)

        merged = False
        if page_groups and not _is_major_structural_start(text_stripped):
            for candidate_group in reversed(page_groups[-3:]):
                last_line = candidate_group[-1]
                group_text_upper = "\n".join(ln.text for ln in candidate_group).upper()

                if _is_doc_type_heading(candidate_group[0].text):
                    last_col = "FULL_OR_CENTER"
                else:
                    last_col = _resolve_effective_column(last_line, in_body_zone, in_footer_zone)

                # Chốt chặn 1 (Luật 1): Không ghép khác làn cột
                if line_col != last_col:
                    continue

                # Chốt chặn 2 (Luật 3): Bảo vệ khối Tên loại văn bản + Trích yếu (Ô 5a, 5b)
                if _is_doc_type_heading(candidate_group[0].text):
                    if (
                        (line.bbox[1] - last_line.bbox[3] > line_height * 1.8)
                        or _is_issuing_authority_heading(text_stripped)
                        or re.match(r"^(Căn\s+cứ|Xét\s+|Theo\s+đề\s+nghị|Điều\s+\d+|Kính\s+gửi)", text_stripped, re.I)
                    ):
                        continue

                # Chốt chặn 3: Không ghép dòng tiếp theo vào sau dòng khẩu lệnh "QUYẾT ĐỊNH:"
                if re.fullmatch(
                    r"^(QUYẾT\s+ĐỊNH|NGHỊ\s+QUYẾT|CHỈ\s+THỊ)\s*:\s*$",
                    last_line.text.strip(),
                    re.I,
                ):
                    continue

                delta_y = line.bbox[1] - last_line.bbox[3]

                # Chốt chặn 4 (Luật 6): Cầu nối khoảng trống con dấu & chữ ký ở cột phải (Ô 7a -> Ô 7b)
                if _is_signatory_gap(line_col, last_col, group_text_upper, delta_y):
                    candidate_group.append(line)
                    merged = True
                    break

                # Chốt chặn 5 (Luật 4 & Luật 5): Xử lý ngắt đoạn hình học & gom thích ứng trong Thân văn bản
                if line_col == "BODY_FLOW":
                    if -5.0 <= delta_y and not _should_break_body_paragraph(
                        candidate_group, line, body_left_margin
                    ):
                        candidate_group.append(line)
                        merged = True
                        break
                else:
                    gap_factor = 2.5 if (not in_body_zone and not in_footer_zone and line_col in ("LEFT", "RIGHT")) else 1.8
                    max_allowed_gap = max(line_height, last_line.bbox[3] - last_line.bbox[1]) * gap_factor
                    if -5.0 <= delta_y <= max_allowed_gap:
                        candidate_group.append(line)
                        merged = True
                        break

        if not merged:
            page_groups.append([line])

    return page_groups


def build_document_representation(
    document_id: str,
    lines: List[RawLine],
    total_pages: int,
    *,
    is_digital: bool = True,
) -> DocumentRepresentation:
    """
    Hàm chính đóng gói đầu ra của Module 1 khớp 100% với ContractModel trong src/models.py.
    """
    pages_dict: Dict[int, List[RawLine]] = {}
    for ln in lines:
        if ln.text and ln.text.strip():
            pages_dict.setdefault(ln.page_number, []).append(ln)

    all_source_lines: Dict[str, SourceLine] = {}
    all_retrieval_units: Dict[str, RetrievalUnit] = {}

    for page_num in range(1, total_pages + 1):
        raw_page_lines = pages_dict.get(page_num, [])
        if not raw_page_lines:
            continue

        raw_page_lines.sort(key=lambda ln: (round(ln.bbox[1], 1), ln.bbox[0]))
        line_id_map: Dict[int, str] = {}

        for l_idx, ln in enumerate(raw_page_lines, start=1):
            lid = f"p{page_num}_l{l_idx}"
            line_id_map[id(ln)] = lid
            line_conf: Optional[float] = (
                None if is_digital else round(max(0.0, min(1.0, float(ln.confidence))), 4)
            )

            all_source_lines[lid] = SourceLine(
                id=lid,
                page=int(page_num),
                text=ln.text.strip(),
                bbox=_normalize_bbox(ln.bbox, ln.page_width, ln.page_height),
                reading_order=int(l_idx),
                ocr_confidence=line_conf,
            )

        grouped_lines = _merge_lines_on_page(raw_page_lines, page_num)

        for b_idx, group in enumerate(grouped_lines, start=1):
            unit_id = f"p{page_num}_b{b_idx}"
            unit_text = "\n".join(ln.text.strip() for ln in group if ln.text.strip())
            if not unit_text:
                continue

            ref_line_ids = [line_id_map[id(ln)] for ln in group if id(ln) in line_id_map]
            if not ref_line_ids:
                continue

            unit_conf: Optional[float] = (
                None
                if is_digital
                else round(
                    max(0.0, min(1.0, sum(float(ln.confidence) for ln in group) / len(group))),
                    4,
                )
            )

            all_retrieval_units[unit_id] = RetrievalUnit(
                id=unit_id,
                text=unit_text,
                line_ids=ref_line_ids,
                ocr_confidence=unit_conf,
            )

    return DocumentRepresentation(
        document_id=document_id,
        total_pages=max(1, int(total_pages)),
        lines=all_source_lines,
        retrieval_units=all_retrieval_units,
    )