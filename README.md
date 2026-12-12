## Để tránh tình trạng 2 người cùng sửa một file rồi đè lên nhau, nguyên tắc là KHÔNG COMMIT THẲNG VÀO NHÁNH main.

## 1. Cấu trúc mã nguồn

```text
src/
├── __init__.py
├── main.py
├── contract/
│   ├── __init__.py
│   └── models.py
└── modules/
    ├── __init__.py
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

- `src/contract/models.py` chứa các model Pydantic dùng chung.
- **M1** biểu diễn tài liệu thành các dòng nguồn có vị trí và thứ tự đọc.
- **M2** tạo retrieval unit từ các dòng nguồn và chọn tối đa `top_k` ứng viên cho mỗi field.
- **M3** tạo prompt từ schema và ngữ cảnh M2, gọi LLM và chuẩn hóa phản hồi JSON.
- **M4** kiểm tra và sửa kết quả theo schema, sau đó đóng gói kết quả cuối.
- `src/main.py` điều phối M1 → M2 → M3 → M4 và ghi các file JSON đầu ra.

## 2. Cài môi trường và chạy pipeline

Mở PowerShell tại thư mục gốc của dự án, tạo môi trường ảo và cài các thư viện:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Thay `schema.json` và `document.pdf` bằng đường dẫn đến schema và tài liệu đầu vào:

```powershell
python -m src.main --schema schema.json --doc document.pdf --modules-output-dir outputs --output final.json
```

- `--modules-output-dir` là thư mục chứa `m1.json`, `m2.json`, `m3.json` và `m4.json`. Trong `m2.json`, ứng viên có thêm `unit_text` và kết quả theo field có thêm `field_spec` để đọc được nội dung tương ứng với ID.
- `--output` là đường dẫn tới JSON phẳng của tác vụ trích xuất, ví dụ `{ "document_number": "123/QĐ-UBND" }`.

`document_id` lấy từ tên file tài liệu bỏ phần mở rộng. M2 mặc định lấy tối đa 5 ứng viên mỗi field. Hãy dùng đường dẫn đầu ra mới cho mỗi lần chạy vì chương trình giữ các file đã tồn tại.

### Pilot S5

Mở [notebooks/pilot_s5.ipynb](notebooks/pilot_s5.ipynb) và chọn **Run All**. Dùng kernel Python đã cài các phụ thuộc của dự án và VietOCR. Pipeline Qwen yêu cầu PyTorch có CUDA. Đặt `GEMINI_API_KEY` trong môi trường hoặc trong `.env` ở gốc dự án.

Notebook mặc định đọc dataset từ `../dataset/main` và lưu kết quả vào `out/pilot_s5` trong repo. Có thể đổi hai đường dẫn trong ô cấu hình. Mỗi pipeline chạy độc lập từ M1 đến M4 và lưu đầu ra vào thư mục riêng theo dạng `<pipeline>/<case>/`. Notebook giữ các lượt thành công, tự thử lại các lượt lỗi và hiển thị bảng tổng hợp khi đủ kết quả của các pipeline đã chọn.

Chạy pilot từ thư mục gốc của repo bằng lệnh sau.

    python -m scripts.pilot_s5 --dataset ../dataset/main --output-dir out/pilot_s5 --all-variants --resume --require-complete

### Test S5

Mở [notebooks/test_s5.ipynb](notebooks/test_s5.ipynb) và chọn **Run All**, hoặc chạy:

    python -m scripts.test_s5 --dataset ../dataset/main --output-dir out/test_s5 --resume

Test mặc định chạy Hybrid, MiniLM Window P75, Block Qwen và Full Text trên 40 PDF. Có thể đổi cấu hình bằng
`--pipeline` và số lượt bằng `--repeats`. Đầu ra từng PDF nằm trong `repeat_01/<pipeline>/<case>/`.
Bảng kết quả ghi độ phủ bằng chứng, kết quả trước/sau M4, token đầu vào và tổng token M3,
thời gian M1–M4 và thời gian toàn pipeline. Tệp `summary.md` chỉ được tổng hợp khi đủ các lượt đã chọn.

## 3. Các yêu cầu trong video

1. Cụ thể hóa đầu vào (tài liệu D,...). Dựa trên base logic nghị định 30 (ghi vào).
2. Cụ thể hóa đầu ra các module.
3. Xác định sử dụng mô hình có sẵn, tinh chỉnh (fine-tune) hay xây lại từ đầu. 
4. Xác định prompt.
5. Main target: Nên sử dụng cái có sẵn và nối lại thành pipeline của framework.
6. Môn này trình bày các phương pháp làm trước nhiều hơn. Tìm hiểu và đánh giá các phương pháp đi trước chi tiết hơn. Đánh giá về số trong bài báo thì càng tốt.
7. Plan thêm phần chia công việc vì có đánh giá làm nhóm. Dùng template gg sheet.
