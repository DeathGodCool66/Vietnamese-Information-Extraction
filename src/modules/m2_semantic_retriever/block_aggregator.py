"""Build semantic RetrievalUnits from M1 SourceLines using NĐ30 layout rules."""

import re

from src.contract.models import DocumentRepresentation, RetrievalUnit, SourceLine

MAJOR_STRUCTURAL_PATTERNS_CASE_SENSITIVE = (
    r"^(QUYẾT\s+ĐỊNH|NGHỊ\s+QUYẾT|CHỈ\s+THỊ|THÔNG\s+BÁO)\s*:\s*$",
    r"^(?:V/v|v/v)\b",
    r"^(Phần|Chương|Mục|Tiểu\s+mục|PHẦN|CHƯƠNG|MỤC|TIỂU\s+MỤC)\s+([IVXLCDM]+|\d+)(?!\.\d)(?!\s+(Điều|điều|khoản|như\s+sau)\b)\b",
    r"^(Điều|ĐIỀU|Article|Section)\s+\d+[\.\:\s]",
    r"^[IVXLCDM]{1,4}\.\s+[A-ZÀ-ỸĐ]",
    r"^\d{1,2}(\.\d{1,2})*\.\s+[A-ZÀ-ỸĐ]",
    r"^(Nơi\s+nhận|NƠI\s+NHẬN|Kính\s+gửi|KÍNH\s+GỬI)\s*:",
    r"^(Theo|Xét)\s+đề\s+nghị\s+của\b",
)

DOC_TYPE_TITLE_PATTERNS = (
    r"^QUYẾT\s+ĐỊNH$", r"^NGHỊ\s+QUYẾT$", r"^THÔNG\s+BÁO$", r"^CÔNG\s+VĂN$",
    r"^KẾ\s+HOẠCH$", r"^CHỈ\s+THỊ$", r"^TỜ\s+TRÌNH$", r"^BÁO\s+CÁO$",
    r"^HƯỚNG\s+DẪN$", r"^QUY\s+ĐỊNH$", r"^QUY\s+CHẾ$", r"^ĐỀ\s+ÁN$", r"^PHƯƠNG\s+ÁN$",
)

ISSUING_AUTHORITY_LINE_PATTERNS = (
    r"^ỦY\s+BAN\s+NHÂN\s+DÂN\b",
    r"^CHỦ\s+TỊCH\s+ỦY\s+BAN\s+NHÂN\s+DÂN\b",
    r"^HỘI\s+ĐỒNG\s+NHÂN\s+DÂN\b",
    r"^THỦ\s+TƯỚNG\s+CHÍNH\s+PHỦ$",
    r"^CHÍNH\s+PHỦ$",
    r"^BỘ\s+TRƯỞNG\b",
    r"^TRƯỞNG\s+BAN\b",
    r"^BAN\s+CHỈ\s+ĐẠO\b",
)

SIGNATORY_KEYWORDS = (
    r"\bTM\.", r"\bKT\.", r"\bTL\.", r"\bTUQ\.", r"\bQ\.",
    r"CHỦ\s+TỊCH", r"PHÓ\s+CHỦ\s+TỊCH", r"THỦ\s+TƯỚNG", r"PHÓ\s+THỦ\s+TƯỚNG",
    r"BỘ\s+TRƯỞNG", r"THỨ\s+TRƯỞNG", r"TRƯỞNG\s+BAN", r"PHÓ\s+TRƯỞNG\s+BAN",
    r"CHÁNH\s+VĂN\s+PHÒNG", r"GIÁM\s+ĐỐC", r"PHÓ\s+GIÁM\s+ĐỐC",
    r"HIỆU\s+TRƯỞNG", r"PHÓ\s+HIỆU\s+TRƯỞNG", r"CỤC\s+TRƯỞNG", r"VỤ\s+TRƯỞNG",
    r"ĐẠI\s+DIỆN\s+BÊN",
)

# Ngưỡng chuẩn hóa theo hệ tọa độ [0.0, 1.0] (tương đương khổ A4 ~595x842pt)
MIN_LINE_HEIGHT = 0.012
INDENT_THRESHOLD_X = 0.022
SIGNATORY_MAX_GAP_Y = 0.22
OVERLAP_TOLERANCE_Y = -0.008
MAX_ADAPTIVE_BLOCK_WORDS = 180


def _get_column_zone(bbox: list[float]) -> str:
    """Phân làn cột ngang trên trang A4 theo Sơ đồ Mục IV.2 Nghị định 30."""
    x_min, x_max = bbox[0], bbox[2]
    center_x = (x_min + x_max) / 2.0
    width = x_max - x_min

    if width >= 0.55:
        return "FULL_OR_CENTER"
    if x_max <= 0.52 and center_x < 0.38:
        return "LEFT"
    if x_min >= 0.40 and center_x >= 0.58:
        return "RIGHT"
    return "FULL_OR_CENTER"


def _is_doc_type_heading(text: str) -> bool:
    stripped = text.strip().upper()
    return any(re.fullmatch(p, stripped) for p in DOC_TYPE_TITLE_PATTERNS)


def _is_issuing_authority_heading(text: str) -> bool:
    stripped = text.strip()
    if stripped != stripped.upper():
        return False
    return any(re.search(p, stripped) for p in ISSUING_AUTHORITY_LINE_PATTERNS)


def _is_major_structural_start(text: str) -> bool:
    stripped = text.strip()
    if _is_doc_type_heading(stripped):
        return True
    return any(re.search(p, stripped) for p in MAJOR_STRUCTURAL_PATTERNS_CASE_SENSITIVE)


def _is_signatory_gap(
    line_col: str, last_col: str, group_text_upper: str, delta_y: float
) -> bool:
    """Nối chức vụ (Ô 7a) và họ tên người ký (Ô 7b) qua khoảng trống đóng dấu đỏ."""
    if line_col == "RIGHT" and last_col == "RIGHT" and (0.0 <= delta_y <= SIGNATORY_MAX_GAP_Y):
        return any(re.search(kw, group_text_upper) for kw in SIGNATORY_KEYWORDS)
    return False


def _estimate_body_left_margin(page_lines: list[SourceLine]) -> float:
    full_lines_x = [
        ln.bbox[0] for ln in page_lines if (ln.bbox[2] - ln.bbox[0]) >= 0.55
    ]
    return min(full_lines_x) if full_lines_x else 0.14


def _resolve_effective_column(
    line: SourceLine, in_body_zone: bool, in_footer_zone: bool
) -> str:
    text_stripped = line.text.strip()
    text_upper = text_stripped.upper()
    raw_col = _get_column_zone(line.bbox)

    if not in_body_zone and not in_footer_zone and _is_doc_type_heading(text_stripped):
        return "FULL_OR_CENTER"

    if in_footer_zone:
        if raw_col == "RIGHT":
            return "RIGHT"
        if line.bbox[0] <= 0.25 and line.bbox[2] <= 0.72:
            return "LEFT"
        return raw_col

    is_sig = raw_col == "RIGHT" and any(re.search(kw, text_upper) for kw in SIGNATORY_KEYWORDS)
    if in_body_zone and not is_sig:
        return "BODY_FLOW"

    return raw_col


def _should_break_body_paragraph(
    candidate_group: list[SourceLine],
    curr_line: SourceLine,
    body_left_margin: float,
) -> bool:
    """Quyết định ngắt đoạn thân bài dựa trên hình học bố cục và ngưỡng dung lượng từ."""
    last_line = candidate_group[-1]
    prev_text = last_line.text.strip()
    curr_text = curr_line.text.strip()

    curr_height = max(curr_line.bbox[3] - curr_line.bbox[1], MIN_LINE_HEIGHT)
    last_height = max(last_line.bbox[3] - last_line.bbox[1], MIN_LINE_HEIGHT)

    # 1. Khoảng cách dọc delta_y lớn -> ngắt đoạn
    delta_y = curr_line.bbox[1] - last_line.bbox[3]
    if delta_y > max(curr_height, last_height) * 1.65:
        return True

    # 2. Cô lập dòng Thẩm quyền ban hành hoặc Tiêu đề Điều/Chương ngắn
    first_text = candidate_group[0].text.strip()
    if _is_issuing_authority_heading(first_text):
        return curr_text != curr_text.upper() or bool(re.match(r"^Căn\s+cứ\b", curr_text, re.I))

    if len(candidate_group) == 1 and re.match(
        r"^(Điều|ĐIỀU|Phần|Chương|Mục|Tiểu\s+mục)\s+([IVXLCDM]+|\d+)\b", first_text
    ):
        if re.fullmatch(r"^(Phần|Chương|Mục|Tiểu\s+mục)\s+([IVXLCDM]+|\d+)", first_text, re.I) and (
            curr_text == curr_text.upper() and not re.match(r"^(Điều|ĐIỀU)\s+\d+", curr_text)
        ):
            return False
        if last_line.bbox[2] < 0.82 and not prev_text.endswith(":"):
            return True

    # 3. Ngắt đoạn hình học (dòng trước kết thúc câu + dòng hiện tại thụt lề)
    prev_sentence_ended = (
        last_line.bbox[2] < 0.82 or prev_text.endswith((".", ";", ":", "!", "?"))
    )
    curr_is_indented = (curr_line.bbox[0] - body_left_margin) >= INDENT_THRESHOLD_X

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


def _merge_lines_on_page(page_lines: list[SourceLine], page_num: int) -> list[list[SourceLine]]:
    if not page_lines:
        return []

    ordered = sorted(page_lines, key=lambda ln: (ln.reading_order, ln.bbox[1], ln.bbox[0]))
    body_left_margin = _estimate_body_left_margin(ordered)

    page_groups: list[list[SourceLine]] = []
    in_body_zone = page_num > 1
    in_footer_zone = False

    for line in ordered:
        text_stripped = line.text.strip()
        text_upper = text_stripped.upper()

        has_seen_doc_title = any(_is_doc_type_heading(grp[0].text) for grp in page_groups)
        if not in_body_zone and (
            re.search(
                r"^(CĂN\s+CỨ|XÉT\s+ĐỀ\s+NGHỊ|THEO\s+ĐỀ\s+NGHỊ|ĐIỀU\s+1\b|I\.\s+|1\.\s+|TRONG\s+CÔNG\s+TÁC)",
                text_upper,
            )
            or (has_seen_doc_title and _is_issuing_authority_heading(text_stripped))
        ):
            in_body_zone = True

        raw_col = _get_column_zone(line.bbox)
        is_signatory_line = raw_col == "RIGHT" and any(
            re.search(kw, text_upper) for kw in SIGNATORY_KEYWORDS
        )

        if re.search(r"^NƠI\s+NHẬN\s*:", text_upper) or (in_body_zone and is_signatory_line):
            in_body_zone = False
            in_footer_zone = True

        line_col = _resolve_effective_column(line, in_body_zone, in_footer_zone)
        line_height = max(line.bbox[3] - line.bbox[1], MIN_LINE_HEIGHT)

        merged = False
        if page_groups and not _is_major_structural_start(text_stripped):
            for candidate_group in reversed(page_groups[-3:]):
                last_line = candidate_group[-1]
                group_text_upper = "\n".join(ln.text for ln in candidate_group).upper()

                if _is_doc_type_heading(candidate_group[0].text):
                    last_col = "FULL_OR_CENTER"
                else:
                    last_col = _resolve_effective_column(last_line, in_body_zone, in_footer_zone)

                if line_col != last_col:
                    continue

                if _is_doc_type_heading(candidate_group[0].text):
                    if (
                        (line.bbox[1] - last_line.bbox[3] > line_height * 1.8)
                        or _is_issuing_authority_heading(text_stripped)
                        or re.match(r"^(Căn\s+cứ|Xét\s+|Theo\s+đề\s+nghị|Điều\s+\d+|Kính\s+gửi)", text_stripped, re.I)
                    ):
                        continue

                if re.fullmatch(
                    r"^(QUYẾT\s+ĐỊNH|NGHỊ\s+QUYẾT|CHỈ\s+THỊ)\s*:\s*$",
                    last_line.text.strip(),
                    re.I,
                ):
                    continue

                delta_y = line.bbox[1] - last_line.bbox[3]

                if _is_signatory_gap(line_col, last_col, group_text_upper, delta_y):
                    candidate_group.append(line)
                    merged = True
                    break

                if line_col == "BODY_FLOW":
                    if OVERLAP_TOLERANCE_Y <= delta_y and not _should_break_body_paragraph(
                        candidate_group, line, body_left_margin
                    ):
                        candidate_group.append(line)
                        merged = True
                        break
                else:
                    gap_factor = (
                        2.5
                        if (not in_body_zone and not in_footer_zone and line_col in ("LEFT", "RIGHT"))
                        else 1.8
                    )
                    last_height = max(last_line.bbox[3] - last_line.bbox[1], MIN_LINE_HEIGHT)
                    max_allowed_gap = max(line_height, last_height) * gap_factor
                    if OVERLAP_TOLERANCE_Y <= delta_y <= max_allowed_gap:
                        candidate_group.append(line)
                        merged = True
                        break

        if not merged:
            page_groups.append([line])

    return page_groups


def aggregate_lines_to_units(document: DocumentRepresentation) -> list[RetrievalUnit]:
    """Gom các SourceLine của M1 thành danh sách RetrievalUnit theo đúng thứ tự đọc."""
    pages_dict: dict[int, list[SourceLine]] = {}
    for line in document.lines.values():
        if line.text.strip():
            pages_dict.setdefault(line.page, []).append(line)

    units: list[RetrievalUnit] = []
    for page_num in range(1, document.total_pages + 1):
        page_lines = pages_dict.get(page_num, [])
        if not page_lines:
            continue

        # Groups are created in reading order at their first source line.
        grouped_lines = _merge_lines_on_page(page_lines, page_num)
        for b_idx, group in enumerate(grouped_lines, start=1):
            unit_text = "\n".join(ln.text.strip() for ln in group if ln.text.strip())
            ref_line_ids = [ln.id for ln in group if ln.text.strip()]
            if not unit_text or not ref_line_ids:
                continue

            units.append(
                RetrievalUnit(
                    id=f"p{page_num}_b{b_idx}",
                    text=unit_text,
                    line_ids=ref_line_ids,
                    reading_order=len(units) + 1,
                )
            )

    return units