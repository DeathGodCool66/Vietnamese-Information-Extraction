## Để tránh tình trạng 2 người cùng sửa một file rồi đè lên nhau, nguyên tắc là KHÔNG COMMIT THẲNG VÀO NHÁNH main.

## 1. Cấu trúc khởi đầu

Thiết kế dữ liệu nằm trong [design.md](docs/design.md). Khung code hiện gồm:

```text
src/
├── __init__.py
├── models.py
├── main.py
├── m1_document_processing/
│   ├── __init__.py
│   └── processor.py
├── m2_semantic_retriever/
│   ├── __init__.py
│   └── retriever.py
├── m3_llm_extractor/
│   ├── __init__.py
│   └── extractor.py
└── m4_grounding_verifier/
    ├── __init__.py
    └── validator.py
```

- models.py chứa các model Pydantic dùng chung; M1 có lines và retrieval_units dạng dict id → object.
- Mỗi module có một file chứa hàm xử lý và __init__.py rỗng; tạm thời không có main.py riêng.
- src/main.py điều phối toàn bộ pipeline bằng lời gọi hàm trực tiếp.
- Các file __init__.py để rỗng, đánh dấu package và hỗ trợ import; không cần thêm logic vào đó.
- Chưa tách contracts.py hoặc interfaces.py. Kiểm tra liên đối tượng và thuật toán module vẫn là TODO.
- Data, proposal và các tài liệu hiện có được giữ nguyên.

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
