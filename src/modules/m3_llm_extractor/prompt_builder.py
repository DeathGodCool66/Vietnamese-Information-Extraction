"""Build consolidated context and flat-JSON extraction prompt for M3."""

import json

from src.contract.models import RetrievalResult, TargetSchema

SYSTEM_INSTRUCTION = """Bạn là hệ thống trích xuất thông tin có cấu trúc từ văn bản hành chính tiếng Việt.
Chỉ sử dụng thông tin có thật trong mục [CONTEXT_BLOCKS] để trích xuất cho từng trường ở mục [TARGET_FIELDS].

Quy tắc bắt buộc:
1. Trả về DUY NHẤT một đối tượng JSON phẳng (flat JSON object), trong đó mỗi key trùng khớp chính xác với field_id trong [TARGET_FIELDS] và mỗi value chỉ là giá trị nguyên thủy (string, number hoặc null) — tuyệt đối không lồng object hay mảng.
2. Tuân thủ nghiêm ngặt kiểu dữ liệu (type) và hướng dẫn định dạng trong mô tả (description) của từng trường:
   - Số hiệu văn bản (document_number, first_referenced_document_number...): bỏ nhãn thừa như "Số:", "số", và xóa khoảng trắng thừa sát dấu "/" hoặc "-" (ví dụ "132 /2026/QĐ-UBND" -> "132/2026/QĐ-UBND").
   - Ngày ban hành / ngày tháng tiếng Việt (issue_date...): chỉ bỏ tên địa danh và dấu phẩy phía trước (ví dụ bỏ "Hà Nội, " hoặc "Ninh Bình, "), GIỮ NGUYÊN cụm "ngày ... tháng ... năm ..." đúng như trong văn bản (chỉ đổi sang định dạng khác nếu mô tả trường yêu cầu rõ).
   - Trường kiểu "number": trả về đúng giá trị số (ví dụ 3), không kèm chữ hay đơn vị.
3. Xử lý trường vắng mặt:
   - Với trường đếm số lượng (như article_count / số lượng Điều): nếu văn bản không có điều khoản nào hoặc có ghi chú [Khối ứng viên từ M2: không có], bắt buộc trả về 0 (KHÔNG trả về null).
   - Với các trường còn lại: nếu không tìm thấy thông tin trong [CONTEXT_BLOCKS] hoặc [Khối ứng viên từ M2: không có], trả về null. Tuyệt đối không tự suy diễn thông tin ngoài văn bản."""

def build_extraction_prompt(schema: TargetSchema, retrieval: RetrievalResult) -> str:
    """Build one prompt combining deduplicated M2 units, field specs, and flat JSON template."""
    evidence_map = {item.field_id: item.evidence for item in retrieval.results}

    units = retrieval.retrieval_units

    def reading_order_key(unit_id: str) -> tuple[bool, int]:
        order = units[unit_id].reading_order
        return order is None, order if order is not None else 0

    candidate_ids = {
        field.id: sorted(
            (ev.unit_id for ev in evidence_map.get(field.id, []) if ev.unit_id in units),
            key=reading_order_key,
        )
        for field in schema.fields
    }
    unique_unit_ids = {uid for ids in candidate_ids.values() for uid in ids}
    sorted_unit_ids = sorted(
        (uid for uid in units if uid in unique_unit_ids),
        key=reading_order_key,
    )

    context_lines = ["[CONTEXT_BLOCKS]"]
    if sorted_unit_ids:
        for uid in sorted_unit_ids:
            text = units[uid].text.strip()
            context_lines.append(f"[{uid}]\n{text}\n")
    else:
        context_lines.append("(Không có khối văn bản ứng viên nào từ M2.)\n")

    field_lines = ["[TARGET_FIELDS]"]
    for field in schema.fields:
        cand_ids = candidate_ids[field.id]
        cand_note = ", ".join(cand_ids) if cand_ids else "không có"
        field_lines.append(
            f"- {field.id} (type: {field.type}) | {field.name}: {field.description} "
            f"[Khối ứng viên từ M2: {cand_note}]"
        )

    json_template = json.dumps(
        {field.id: None for field in schema.fields},
        ensure_ascii=False,
        indent=2,
    )
    format_section = (
        "\n[OUTPUT_FORMAT]\n"
        "Chỉ trả về đúng một JSON object phẳng theo khung key sau (không thêm giải thích hay markdown):\n"
        f"{json_template}"
    )

    return "\n".join(context_lines) + "\n" + "\n".join(field_lines) + "\n" + format_section