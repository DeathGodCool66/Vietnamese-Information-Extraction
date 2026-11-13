"""
src/m1_document_processing/run_m1_digital.py
Script thực thi Pha 2A của Module 1 (Tương thích 100% với src/models.py):
Chuyển đổi các tệp PDF trong data/raw/digital_pdf/ thành các tệp JSON
biểu diễn tài liệu (DocumentRepresentation chứa lines và retrieval_units)
lưu tại data/processed_blocks/.
"""

import argparse
from collections import Counter
from pathlib import Path
from typing import List

from src.models import DocumentRepresentation, RetrievalUnit, SourceLine
from src.m1_document_processing.pdf_extractor import extract_lines_from_digital_pdf
from src.m1_document_processing.block_aggregator import build_document_representation


def process_single_digital_pdf(pdf_path: Path, output_dir: Path) -> DocumentRepresentation:
    """Xử lý 1 tệp PDF điện tử và lưu kết quả JSON ra output_dir."""
    doc_id = pdf_path.stem
    raw_lines, total_pages = extract_lines_from_digital_pdf(pdf_path)

    doc_repr = build_document_representation(
        document_id=doc_id,
        lines=raw_lines,
        total_pages=total_pages,
        is_digital=True,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / f"{doc_id}_blocks.json"
    out_file.write_text(
        doc_repr.model_dump_json(indent=2),
        encoding="utf-8",
    )
    return doc_repr


def _get_unit_page_and_bbox(
    unit: RetrievalUnit,
    lines_dict: dict[str, SourceLine],
) -> tuple[int, List[float]]:
    """Tra cứu số trang và tính hộp bao hợp nhất [xmin, ymin, xmax, ymax] của RetrievalUnit từ line_ids."""
    unit_lines = [lines_dict[lid] for lid in unit.line_ids if lid in lines_dict]
    if not unit_lines:
        return 1, [0.0, 0.0, 0.0, 0.0]

    page_num = unit_lines[0].page
    union_bbox = [
        round(min(ln.bbox[0] for ln in unit_lines), 4),
        round(min(ln.bbox[1] for ln in unit_lines), 4),
        round(max(ln.bbox[2] for ln in unit_lines), 4),
        round(max(ln.bbox[3] for ln in unit_lines), 4),
    ]
    return page_num, union_bbox


def print_doc_summary(doc_repr: DocumentRepresentation) -> None:
    """In tóm tắt kết quả phân đoạn dòng (SourceLine) và khối (RetrievalUnit) lên màn hình."""
    units_list = list(doc_repr.retrieval_units.values())
    page_counts = Counter(
        _get_unit_page_and_bbox(u, doc_repr.lines)[0] for u in units_list
    )

    print(
        f"\n[OK] Tài liệu: {doc_repr.document_id} ({doc_repr.total_pages} trang) "
        f"-> Tổng số dòng: {len(doc_repr.lines)} | Tổng số khối (RetrievalUnit): {len(units_list)}"
    )
    print(f"     Phân bố khối theo trang: {dict(sorted(page_counts.items()))}")

    if not units_list:
        return

    print("     5 khối đầu tiên & khối cuối cùng:")
    preview_units = units_list[:5]
    if len(units_list) > 5:
        preview_units.append(units_list[-1])

    for u in preview_units:
        page_num, union_bbox = _get_unit_page_and_bbox(u, doc_repr.lines)
        one_line_text = u.text.replace("\n", " | ")
        if len(one_line_text) > 85:
            one_line_text = one_line_text[:85] + "..."
        print(
            f"       • [{u.id:<6}] (Trang {page_num} | {len(u.line_ids):>2} dòng | "
            f"bbox={union_bbox}): {one_line_text}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Chạy Module 1 (Pha 2A) cho PDF điện tử.")
    parser.add_argument(
        "--input",
        type=str,
        default="data/raw/digital_pdf",
        help="Đường dẫn tới 1 file PDF hoặc thư mục chứa các file PDF điện tử.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="data/processed_blocks",
        help="Thư mục lưu file JSON đầu ra của Module 1.",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    output_dir = Path(args.output)

    if input_path.is_file() and input_path.suffix.lower() == ".pdf":
        pdf_files = [input_path]
    elif input_path.is_dir():
        pdf_files = sorted(list(input_path.glob("*.pdf")))
    else:
        print(f"[!] Không tìm thấy đường dẫn hợp lệ: {input_path}")
        return

    if not pdf_files:
        print(f"[!] Chưa có tệp PDF nào trong '{input_path}'. Hãy bỏ ít nhất 1 file PDF vào đó để chạy thử!")
        return

    print("=" * 80)
    print(f" MODULE 1 (PHA 2A): ĐANG XỬ LÝ {len(pdf_files)} TỆP PDF ĐIỆN TỬ")
    print("=" * 80)

    for pdf_file in pdf_files:
        doc_repr = process_single_digital_pdf(pdf_file, output_dir)
        print_doc_summary(doc_repr)

    print("\n" + "=" * 80)
    print(f" HOÀN TẤT! Toàn bộ tệp JSON DocumentRepresentation đã được lưu tại: {output_dir.as_posix()}/")
    print("=" * 80)


if __name__ == "__main__":
    main()