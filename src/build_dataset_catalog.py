"""
src/build_dataset_catalog.py
Script KIỂM TRA TĨNH (KHÔNG di chuyển, KHÔNG đổi tên file):
Phân biệt chính xác Born-Digital PDF và Scanned PDF (kể cả bản scan có gắn
chữ ký số hoặc lớp OCR ẩn của Cổng thông tin Chính phủ).
"""

import csv
from pathlib import Path
import fitz  # PyMuPDF


def detect_doc_type(filename: str) -> str:
    """Nhận diện loại văn bản dựa trên tên file."""
    name_upper = filename.upper()
    if any(k in name_upper for k in ["QĐ", "QD", "QUYET"]):
        return "Quyết định"
    if any(k in name_upper for k in ["NQ", "NGHI"]):
        return "Nghị quyết"
    if any(k in name_upper for k in ["CV", "CONG"]):
        return "Công văn"
    if any(k in name_upper for k in ["TB", "THONG"]):
        return "Thông báo"
    return "Khác"


def check_pdf_nature(file_path: Path) -> dict:
    """
    Kiểm tra bản chất thực sự của tệp PDF (Digital vs. Scan):
    - Nếu trang PDF chứa ảnh quét có diện tích lớn (>= 35% diện tích trang)
      hoặc mật độ ký tự < 50 -> Bản chất là 'scan'.
    - Ngược lại mới là 'digital' (Born-digital xuất trực tiếp từ Word/LaTeX).
    """
    doc = fitz.open(file_path)
    total_pages = len(doc)
    total_chars = 0
    scanned_pages_count = 0

    for page in doc:
        page_rect = page.rect
        page_area = max(page_rect.width * page_rect.height, 1.0)

        text = page.get_text("text").strip()
        total_chars += len(text)

        # Kiểm tra xem trang có chứa bức ảnh chụp/quét kích thước lớn hay không
        has_large_scan_image = False
        for img_info in page.get_images(full=True):
            xref = img_info[0]
            img_width, img_height = img_info[2], img_info[3]
            # Nếu bức ảnh có độ phân giải lớn (ảnh chụp trang giấy/vùng văn bản lớn)
            if img_width >= 500 and img_height >= 500:
                has_large_scan_image = True
                break
            # Hoặc kiểm tra diện tích hiển thị của ảnh trên trang
            for rect in page.get_image_rects(xref):
                if (rect.width * rect.height) / page_area >= 0.35:
                    has_large_scan_image = True
                    break

        if has_large_scan_image or len(text) < 50:
            scanned_pages_count += 1

    doc.close()

    # Nếu từ 50% số trang trở lên là ảnh quét -> Kết luận là PDF Scan
    detected_format = "scan" if (scanned_pages_count / max(total_pages, 1)) >= 0.5 else "digital"

    return {
        "total_pages": total_pages,
        "total_chars": total_chars,
        "scanned_pages": scanned_pages_count,
        "detected_format": detected_format,
    }


def main():
    raw_dir = Path("data/raw")
    digital_dir = raw_dir / "digital_pdf"
    scanned_dir = raw_dir / "scanned_pdf"
    output_csv = Path("data/metadata_catalog.csv")

    records = []
    mismatches = []

    targets = [
        (digital_dir, "digital", "digital_pdf"),
        (scanned_dir, "scan", "scanned_pdf"),
    ]

    print("=" * 65)
    print(" BẮT ĐẦU KIỂM TRA BỘ DỮ LIỆU PDF (CHẾ ĐỘ CHỈ ĐỌC)")
    print("=" * 65)

    for folder, expected_format, folder_label in targets:
        if not folder.exists():
            continue

        pdf_files = sorted(list(folder.glob("*.pdf")))
        print(f"\n-> Đang kiểm tra thư mục '{folder_label}': có {len(pdf_files)} tệp.")

        for pdf_file in pdf_files:
            info = check_pdf_nature(pdf_file)
            doc_type = detect_doc_type(pdf_file.name)

            is_correct_folder = (info["detected_format"] == expected_format)
            if is_correct_folder:
                status_note = "OK"
            else:
                status_note = (
                    f"CẢNH BÁO: Đang để trong '{folder_label}' "
                    f"nhưng nội dung thực tế là '{info['detected_format']}'"
                )
                mismatches.append((pdf_file.name, folder_label, info["detected_format"]))

            records.append({
                "file_name": pdf_file.name,
                "current_folder": folder_label,
                "relative_path": str(pdf_file.as_posix()),
                "doc_type": doc_type,
                "total_pages": info["total_pages"],
                "scanned_pages": info["scanned_pages"],
                "total_text_chars": info["total_chars"],
                "detected_nature": info["detected_format"],
                "folder_status": status_note,
            })

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "file_name",
        "current_folder",
        "relative_path",
        "doc_type",
        "total_pages",
        "scanned_pages",
        "total_text_chars",
        "detected_nature",
        "folder_status",
    ]

    with open(output_csv, mode="w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    print("\n" + "=" * 65)
    print(" KẾT QUẢ KIỂM TRA:")
    print(f"- Tổng số văn bản đã quét: {len(records)}")
    print(f"- Bảng theo dõi chi tiết lưu tại: {output_csv}")

    if mismatches:
        print(f"\n[!] CẢNH BÁO: Phát hiện {len(mismatches)} tệp để nhầm thư mục:")
        for fname, cur_fold, detected in mismatches:
            print(f"  • {fname}: Đang ở [{cur_fold}] -> Nhưng bản chất là [{detected}]")
    else:
        print("\n[OK] Toàn bộ các file đều nằm đúng thư mục theo bản chất của chúng!")
    print("=" * 65)


if __name__ == "__main__":
    main()