## Để tránh tình trạng 2 người cùng sửa một file rồi đè lên nhau, nguyên tắc là KHÔNG COMMIT THẲNG VÀO NHÁNH main.

## 1. Cấu trúc Thư mục Dự án

```text
Project/
├── .venv/                            # Môi trường ảo Python (không đẩy lên Git)
├── data/
│   ├── raw/
│   │   ├── digital_pdf/              # Chứa ~25 văn bản PDF điện tử
│   │   └── scanned_pdf/              # Chứa ~25 văn bản PDF scan / ảnh chụp
│   ├── processed_blocks/             # Lưu JSON đầu ra của Module 1 (SpatialBlocks)
│   └── ground_truth/                 # Lưu 50 tệp JSON nhãn chuẩn dùng để đánh giá
├── docs/
│   ├── 01_input_and_data_contract.md # Đặc tả đầu vào Nghị định 30 & Data Contract
│   ├── 02_module_architecture_design.md # Thiết kế chi tiết giải thuật 4 Module
│   └── 03_prompt_specification.md    # Đặc tả System/User Prompt cho M3 & Baseline 1
├── src/
│   ├── __init__.py
│   ├── schemas.py                    # Data Contract (Pydantic)
│   ├── m1_document_processing/       # Mã nguồn Module 1
│   ├── m2_semantic_retriever/        # Mã nguồn Module 2
│   ├── m3_llm_extractor/             # Mã nguồn Module 3
│   ├── m4_grounding_verifier/        # Mã nguồn Module 4
│   └── baselines/                    # Mã nguồn Baseline 1 (OCR + Full-Context LLM)
├── requirements.txt                  # Danh sách thư viện phụ thuộc (chưa cần import, nào hiện thực thử rồi chạy sau)
└── README.md                         # Tài liệu hướng dẫn dự án
```

## 2. Cài môi trường ảo
* **Tạo môi trường ảo:**
py -m venv .venv

* **Kích hoạt môi trường ảo**
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process -Force
.\.venv\Scripts\Activate.ps1

## 3. Các yêu cầu trong video

1. Cụ thể hóa đầu vào (tài liệu D,...). Dựa trên base logic nghị định 30 (ghi vào).
2. Cụ thể hóa đầu ra các module.
3. Xác định sử dụng mô hình có sẵn, tinh chỉnh (fine-tune) hay xây lại từ đầu. 
4. Xác định prompt.
5. Main target: Nên sử dụng cái có sẵn và nối lại thành pipeline của framework.
6. Môn này trình bày các phương pháp làm trước nhiều hơn. Tìm hiểu và đánh giá các phương pháp đi trước chi tiết hơn. Đánh giá về số trong bài báo thì càng tốt.
7. Plan thêm phần chia công việc vì có đánh giá làm nhóm. Dùng template gg sheet.

## 4. Cập nhật file build_dataset_catalog.py

File này dùng fitz trong PyMuPDF để xác định cái nào là scan hay digital để lấy dataset dễ dàng hơn. Nếu scan mà nằm trong data/raw/digital thì sẽ cảnh báo khi chạy.
