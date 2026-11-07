# Thiết kế framework KIE cho văn bản hành chính tiếng Việt

> Bản thiết kế tham khảo v2: kiến trúc, hợp đồng dữ liệu và interface Python.
> Data models và khung hàm đã được khởi tạo trong src; cơ chế xử lý của từng module và các kiểm tra contract liên đối tượng vẫn là TBD.

## 1. Mục tiêu và các quyết định giữ nguyên

Bài toán: **F(D, S) → Y**, trong đó D là tài liệu hành chính tiếng Việt, S là Target Schema động, Y là dữ liệu có cấu trúc theo S.

Tài liệu này cụ thể hóa bản JSON đã phác thảo trong design ban đầu, đối chiếu với [proposal](../proposal.pdf), nhất là phần 1.2, 3 và 4. Phạm vi gồm PDF digital, PDF scan và ảnh; không xây OCR hay LLM mới từ đầu. LLM có thể được dùng qua API hoặc triển khai cục bộ. Các trường có thể là thông tin định danh hoặc nội dung nghiệp vụ cần phân tích/tổng hợp ngữ nghĩa.

Giữ kiến trúc bốn module:

1. **M1 — Document Processing:** tạo biểu diễn tài liệu gồm text, vị trí và các retrieval unit.
2. **M2 — Field-guided Retrieval:** chọn retrieval unit ứng viên theo mô tả từng field; giữ hướng truy hồi ngữ nghĩa trong proposal.
3. **M3 — LLM Extraction:** trích xuất giá trị ứng viên từ ngữ cảnh được chọn.
4. **M4 — Validation / Grounding and Verification:** kiểm tra nguồn bằng chứng, chuẩn hóa và quyết định giá trị được chấp nhận.

**Target Schema động** nghĩa là tập field đến từ dữ liệu đầu vào, không viết cố định trong code. Các field `document_number`, `issue_date`, `signer` trong ví dụ không giới hạn framework vào ba field này.

Chọn tổ chức **modular monolith**: mỗi module cung cấp hàm xử lý chính; main.py gọi trực tiếp các hàm trong cùng tiến trình Python. Chưa cần CLI hoặc executable riêng cho từng module.

Tài liệu tập trung vào contract/interface để bắt đầu hiện thực. Thuật toán gom retrieval unit, retriever cụ thể, embedding model, prompt, grounding và retry vẫn là **TBD**, có trade-off ở mục 10.

### Luồng dữ liệu nền

```text
DocumentInput ── M1 ──> DocumentRepresentation
                               │
TargetSchema + DocumentRepresentation ── M2 ──> RetrievalResult
                                                    │
TargetSchema + DocumentRepresentation + RetrievalResult
                            └── M3 ──> ExtractionResult
                                              │
TargetSchema + DocumentRepresentation + ExtractionResult
                            └── M4 ──> ValidationResult
                                              │
                       chiếu theo TargetSchema ──> FinalOutput
```

Đây là luồng một lượt để đặc tả I/O. Vòng phản hồi kiểm chứng–trích xuất lại theo proposal vẫn là hướng cần khảo sát; chưa chốt cách điều phối hoặc điều kiện retry.

JSON M2 chỉ chứa tham chiếu retrieval unit. Do đó M3 phải nhận cả DocumentRepresentation để tra nội dung, không chỉ nhận RetrievalResult. M4 cũng cần DocumentRepresentation để đối chiếu bằng chứng.

## 2. Quy ước chung

| Thành phần | Quy ước v2 |
| --- | --- |
| JSON | UTF-8, JSON hợp lệ; không dùng dấu phẩy thừa, `...`, NaN hoặc Infinity trong file thực tế. |
| Tên thuộc tính | `snake_case`; M1 có hai dict cấp tài liệu: `lines` và `retrieval_units`. Các payload sau giữ `results`, `fields`, `evidence`. |
| `document_id` | Chuỗi không rỗng định danh tài liệu; thống nhất qua các module. |
| `schema_id` | Chuỗi không rỗng định danh một định nghĩa schema. Khi thay đổi tập field hoặc ý nghĩa/type/mô tả, cấp id mới. |
| `field_id` | Tham chiếu đúng `TargetSchema.fields[].id`, phân biệt hoa/thường; không suy từ tên hiển thị. |
| Line/unit ID | Duy nhất trong từng dict của một DocumentRepresentation; ví dụ line `p1_l1`, unit `ru_0001`. Key dict phải bằng thuộc tính `id` của object tương ứng. |
| Trang | Đánh số từ 1; mỗi line có `page` trong 1..total_pages. Trang rỗng được tính trong total_pages nhưng không có line; không cần object trang riêng. |
| `bbox` | Thuộc line nguồn: [xmin, ymin, xmax, ymax], chuẩn hóa về [0, 1], gốc trên trái, x sang phải, y xuống dưới; xmin < xmax, ymin < ymax. RetrievalUnit không có bbox duy nhất. |
| `reading_order` | Thuộc line: thứ tự đọc trong từng trang, bắt đầu từ 1 và liên tục. Không suy thứ tự đọc từ thứ tự key trong dict; thuật toán xác định là TBD. |
| `ocr_confidence` | Số hữu hạn trong [0, 1] hoặc `null`. PDF digital dùng `null` vì không thực hiện OCR; OCR không cung cấp confidence cũng dùng `null`. |
| Thiếu giá trị | Dùng `null`, không dùng chuỗi rỗng, `"null"` hoặc giá trị giả. Lỗi xử lý không được biến thành kết quả thiếu dữ liệu. |
| Tập field | M2, M3, M4 có đúng một mục cho mỗi field, theo thứ tự Target Schema. Final có đủ key schema và không có key ngoài schema. |
| Tham chiếu | M2 `unit_id` và M3/M4 `evidence_ids` trỏ tới retrieval_units; RetrievalUnit.line_ids trỏ tới lines. Không dùng lẫn line ID với unit ID. |
| Thay đổi contract | Cập nhật đồng thời tài liệu, model và nơi đọc/ghi khi đổi tên, ý nghĩa hoặc ràng buộc bắt buộc. Các ví dụ trong tài liệu cùng thuộc contract v2. |

Các artefact M1–M4 phải thuộc cùng tài liệu, cùng schema và cùng lần xử lý. ID retrieval unit chỉ ổn định trong biểu diễn đã lưu. Chạy lại M1 với cách gom retrieval unit khác thì phải chạy lại các bước phụ thuộc; không ghép retrieval cũ với document mới chỉ vì trùng `document_id`. Contract v2 chưa có hash/version tự phát hiện mọi trường hợp trộn artefact.

## 3. Target Schema

### Hợp đồng

```json
{
  "schema_id": "admin_doc",
  "fields": [
    {
      "id": "document_number",
      "name": "Số ký hiệu",
      "description": "Số và ký hiệu định danh văn bản, không gồm nhãn Số:",
      "type": "string"
    },
    {
      "id": "issue_date",
      "name": "Ngày ban hành",
      "description": "Ngày ban hành của văn bản đang xét, không phải ngày của văn bản được viện dẫn",
      "type": "date"
    },
    {
      "id": "signer",
      "name": "Người ký",
      "description": "Họ tên người ký văn bản",
      "type": "string"
    }
  ]
}
```

- `id`: khóa dùng trong code, retrieval, extraction và Final; duy nhất trong schema.
- `name`: tên dễ đọc cho người dùng/mô hình.
- `description`: mô tả ý nghĩa và phạm vi field, giúp phân biệt các thông tin gần nhau.
- `type`: một trong `string`, `date`, `number` ở v2.
- Schema có ít nhất một field. Không thêm `required`: mọi field đều được yêu cầu trích xuất và phải xuất hiện ở Final; không tìm thấy thì trả `null`.

### Kiểu tại Final

| `type` | Giá trị hợp lệ ngoài `null` | Ví dụ |
| --- | --- | --- |
| `string` | Chuỗi không rỗng sau khi bỏ khoảng trắng hai đầu | `"123/QĐ-UBND"` |
| `date` | Ngày hợp lệ theo lịch, dạng chuỗi `YYYY-MM-DD` | `"2026-11-05"` |
| `number` | JSON number hữu hạn; không phải boolean hoặc chuỗi số | `123`, `12.5` |

M4 chịu trách nhiệm chuẩn hóa giá trị cuối. Không tự điền phần ngày bị thiếu hoặc đoán cách đọc một chuỗi số mơ hồ; quy tắc chuyển đổi chi tiết là TBD.

Field nghiệp vụ như nội dung quyết định, trách nhiệm hoặc điều kiện có thể biểu diễn bằng `string` ở v2, kể cả khi giá trị cần tổng hợp từ nhiều retrieval unit. V2 chưa hỗ trợ array/object hoặc nhiều giá trị riêng biệt cho một field. Khi cần, mở rộng contract thay vì nhét JSON con vào một chuỗi.

## 4. M1 — Document Processing

### 4.1. Đầu vào

```json
{
  "document_id": "doc_0001",
  "source_path": "data/raw/digital_pdf/doc_0001.pdf",
  "source_type": "pdf",
  "mode": "digital"
}
```

- `source_path`: đường dẫn tài liệu mà tiến trình đọc được; chỉ là tham số chạy, không đưa vào prompt.
- `source_type`: `pdf` hoặc `image`. V2 quy ước một file ảnh là một trang; nhiều ảnh thành một tài liệu là phần mở rộng TBD.
- `mode`: `digital`, `scanned` hoặc `auto`.
- Nhánh PDF digital định hướng dùng **PyMuPDF**; PDF scan/ảnh dùng **PaddleOCR**, theo thiết kế hiện có.
- Ảnh chỉ dùng `scanned` hoặc `auto`; `digital` cho ảnh là cấu hình không hợp lệ.
- Tiêu chí `auto`, xử lý PDF trộn digital/scan và fallback là TBD. Nếu adapter/nhánh chưa hiện thực thì báo lỗi rõ, không ngầm trả kết quả rỗng.
- M1 không cần Target Schema; biểu diễn tài liệu có thể dùng lại cho schema khác.

### 4.2. Line và RetrievalUnit

- **SourceLine:** dòng do tầng trích xuất/OCR tạo ra, gồm id, text, page, bbox, reading_order và ocr_confidence. Đây là dữ liệu nguồn phục vụ truy vết vị trí.
- **RetrievalUnit:** đơn vị nội dung để M2 truy hồi, gồm id, text, line_ids và ocr_confidence. Không giả định unit là một khối bố cục hoặc một đoạn văn.
- Một unit có thể tham chiếu nhiều line không liền kề, trên nhiều trang. Các unit có thể dùng chung line; không yêu cầu chúng phân hoạch toàn bộ tài liệu.
- Unit không có một page/bbox/reading_order không gian duy nhất. Vị trí nguồn được lấy qua line_ids; thứ tự line_ids thể hiện trình tự nguồn được dùng cho unit, không phụ thuộc thứ tự key trong dict.
- Unit.text cần được hỗ trợ bởi các line nguồn. Chưa bắt buộc text bằng phép nối toàn bộ line: unit có thể dùng một phần nội dung line. Cách phân đoạn, kết hợp, xử lý phần chồng lấn và tạo text là **TBD**.
- Confidence của line là giá trị engine cung cấp hoặc null. Confidence của unit chỉ có nếu đã định nghĩa cách tổng hợp từ nguồn; chưa có quy tắc thì null. Không tự coi đây là độ tin cậy của extraction.

### 4.3. Đầu ra: DocumentRepresentation — M1 → M2

Hai thuộc tính **lines** và **retrieval_units** là dict bắt buộc, ở cấp tài liệu:

- `lines: dict[line_id, SourceLine]`
- `retrieval_units: dict[unit_id, RetrievalUnit]`
- Mỗi entry có dạng `id → {id, các thuộc tính tương ứng}`. Key phải khớp chính xác object.id; ID được giữ trong object để object vẫn đầy đủ khi được lấy ra riêng.
- Không có text thì hai dict là {}; không bỏ key hoặc dùng null.
- Không cần dựng thêm index từ list để tra theo ID. Khi đọc JSON thành typed models, hai trường vẫn là dict.

Ví dụ dưới đây có một unit tham chiếu nguồn trên hai trang. Các unit dùng cho số hiệu/ngày ở các module sau vẫn là ru_0001 và ru_0002.

```json
{
  "document_id": "doc_0001",
  "total_pages": 2,
  "lines": {
    "p1_l1": {
      "id": "p1_l1",
      "page": 1,
      "text": "Số: 123/QĐ-UBND",
      "bbox": [
        0.1,
        0.12,
        0.4,
        0.15
      ],
      "reading_order": 1,
      "ocr_confidence": null
    },
    "p1_l2": {
      "id": "p1_l2",
      "page": 1,
      "text": "Hà Nội, ngày 05 tháng 11 năm 2026",
      "bbox": [
        0.55,
        0.12,
        0.95,
        0.15
      ],
      "reading_order": 2,
      "ocr_confidence": null
    },
    "p1_l3": {
      "id": "p1_l3",
      "page": 1,
      "text": "Điều 1. Giao Phòng A thực hiện nhiệm vụ.",
      "bbox": [
        0.1,
        0.4,
        0.9,
        0.45
      ],
      "reading_order": 3,
      "ocr_confidence": null
    },
    "p2_l1": {
      "id": "p2_l1",
      "page": 2,
      "text": "Hoàn thành trước ngày 30 tháng 11 năm 2026.",
      "bbox": [
        0.1,
        0.12,
        0.9,
        0.16
      ],
      "reading_order": 1,
      "ocr_confidence": null
    }
  },
  "retrieval_units": {
    "ru_0001": {
      "id": "ru_0001",
      "text": "Số: 123/QĐ-UBND",
      "line_ids": [
        "p1_l1"
      ],
      "ocr_confidence": null
    },
    "ru_0002": {
      "id": "ru_0002",
      "text": "Hà Nội, ngày 05 tháng 11 năm 2026",
      "line_ids": [
        "p1_l2"
      ],
      "ocr_confidence": null
    },
    "ru_0003": {
      "id": "ru_0003",
      "text": "Điều 1. Giao Phòng A thực hiện nhiệm vụ.\nHoàn thành trước ngày 30 tháng 11 năm 2026.",
      "line_ids": [
        "p1_l3",
        "p2_l1"
      ],
      "ocr_confidence": null
    }
  }
}
```

Truy vấn trong Python:

```python
unit = document.retrieval_units["ru_0003"]
source_lines = [document.lines[line_id] for line_id in unit.line_ids]
locations = [(line.page, line.bbox) for line in source_lines]
```

Ví dụ này trả vị trí nguồn trên trang 1 và trang 2; không tạo một bbox bao gộp qua hai trang.

Thay đổi này thay contract cũ `pages[].blocks[]` bằng hai mapping toàn tài liệu. Thông tin không gian của dữ liệu nguồn được giữ tại line; retrieval unit lưu tham chiếu nguồn thay cho một bbox duy nhất. Lines và line_ids nay bắt buộc có để M4 truy nguyên từ unit về nguồn.

M2 đổi `block_id` thành `unit_id`. M3/M4 giữ tên `evidence_ids` nhưng các ID này tham chiếu retrieval unit. Artefact theo contract cũ phải được chuyển đổi hoặc tạo lại đồng bộ; đổi tên ID đơn thuần không đủ nếu nội dung/nguồn của unit đã thay đổi.

Lỗi mở tài liệu, lỗi OCR hoặc nhánh chưa hỗ trợ là lỗi thực thi. Không xuất kết quả thiếu trang do chỉ xử lý thành công một phần. ID không tồn tại hoặc key khác object.id là lỗi contract, không được coi là không có thông tin.

## 5. M2 — Field-guided Retrieval

### Đầu vào và trách nhiệm

**Đầu vào đầy đủ:** DocumentRepresentation + TargetSchema + `top_k` (số nguyên dương từ cấu hình chạy).

M2 sử dụng `id`, `name`, `description`, `type` để định hướng tìm retrieval unit cho từng field. Proposal định hướng biểu diễn vector và tương đồng ngữ nghĩa; embedding model, cách tạo query, xếp hạng, BM25 làm đối chứng hay hybrid đều chưa chốt.

### Đầu ra: RetrievalResult — M2 → M3

```json
{
  "document_id": "doc_0001",
  "schema_id": "admin_doc",
  "results": [
    {
      "field_id": "document_number",
      "evidence": [
        {"unit_id": "ru_0001", "rank": 1, "score": 8.3}
      ]
    },
    {
      "field_id": "issue_date",
      "evidence": [
        {"unit_id": "ru_0002", "rank": 1, "score": 6.7}
      ]
    },
    {
      "field_id": "signer",
      "evidence": []
    }
  ]
}
```

- Mỗi field có 0 đến `top_k` ứng viên; không lặp retrieval unit trong cùng field. Một retrieval unit có thể là ứng viên của nhiều field.
- `rank` bắt đầu từ 1, liên tục, không trùng trong từng field; evidence được sắp theo rank.
- `score` là điểm retrieval hữu hạn hoặc `null` nếu backend chỉ có thứ hạng. Điểm ví dụ chỉ minh họa contract, không thuộc một retriever đã chọn.
- Score không mặc định nằm trong [0, 1], không phải xác suất đúng, không so trực tiếp giữa các phương pháp/field. Chiều điểm và cách xử lý hòa điểm thuộc cấu hình retriever; rank là thứ tự ưu tiên cuối.
- Evidence tại M2 là **ứng viên**, chưa phải bằng chứng đã được xác thực cho giá trị.
- Không có ứng viên thì `evidence: []`, không bỏ field khỏi results.
- Bổ sung `schema_id` để gắn kết quả với schema đã sử dụng.

## 6. M3 — LLM Extraction

### Đầu vào và trách nhiệm

**Đầu vào đầy đủ:** RetrievalResult + DocumentRepresentation + TargetSchema.

M3 tra `document.retrieval_units[unit_id].text` từ M1 và xây ngữ cảnh từ các ứng viên M2 của từng field. Nhận toàn bộ DocumentRepresentation trong hàm Python không đồng nghĩa đưa toàn văn vào LLM.

V2 yêu cầu evidence M3 chọn nằm trong tập ứng viên của **chính field đó**. Nếu cần retrieval unit lân cận, M2 phải bổ sung chúng trước khi đưa sang M3.

### Đầu ra: ExtractionResult — M3 → M4

```json
{
  "document_id": "doc_0001",
  "schema_id": "admin_doc",
  "fields": [
    {
      "field_id": "document_number",
      "raw_value": "123/QĐ-UBND",
      "value": "123/QĐ-UBND",
      "evidence_ids": ["ru_0001"]
    },
    {
      "field_id": "issue_date",
      "raw_value": "ngày 05 tháng 11 năm 2026",
      "value": "05/11/2026",
      "evidence_ids": ["ru_0002"]
    },
    {
      "field_id": "signer",
      "raw_value": null,
      "value": null,
      "evidence_ids": []
    }
  ]
}
```

- `raw_value`: nội dung nguồn dùng làm cơ sở cho ứng viên, giữ nguyên văn. Với nhiều đoạn nguồn, có thể nối các đoạn nguyên văn bằng xuống dòng; không yêu cầu toàn chuỗi phải là một substring liên tục của một retrieval unit. Không dùng trường này để lưu lời giải thích của mô hình.
- `value`: giá trị ứng viên; có thể đã diễn giải/tổng hợp ngữ nghĩa nhưng chưa đảm bảo đúng định dạng đích. V2 cho phép chuỗi, số hữu hạn hoặc `null`; không dùng boolean, object, array.
- `evidence_ids`: danh sách **unit ID**, trỏ tới `document.retrieval_units`; các retrieval unit thực sự dùng cho ứng viên, không lặp và thuộc tập ứng viên của field. Không sao chép mọi retrieval unit M2 nếu không sử dụng.
- Ứng viên khác `null` phải có raw_value không rỗng và ít nhất một evidence. ID hợp lệ chưa đủ chứng minh giá trị đúng.
- Không rút ra được ứng viên thì raw_value và value đều `null`, evidence_ids rỗng. Candidate evidence vẫn được giữ trong artefact M2.
- M3 có thể tổng hợp nội dung từ nhiều retrieval unit; việc kiểm chứng cần xét ý nghĩa, không chỉ so chuỗi.
- Prompt, model LLM, gọi theo field/batch, giới hạn token và xử lý nhiều đoạn nguồn là TBD.
- Output LLM sai JSON, thiếu field hoặc sai hình dạng là lỗi contract; không coi là không tìm thấy dữ liệu. Retry/repair chưa chốt.

## 7. M4 — Validation và Final Output

### 7.1. Đầu vào và trách nhiệm

**Đầu vào đầy đủ:** ExtractionResult + TargetSchema + DocumentRepresentation.

M4:

1. Kiểm tra tài liệu/schema, tập field và các evidence tham chiếu; resolve theo `evidence_ids → retrieval_units[id] → line_ids → lines[id]` để lấy trang/bbox nguồn.
2. Kiểm tra ứng viên có được nội dung evidence hỗ trợ không (**grounding**).
3. Chuẩn hóa theo type của field và kiểm tra kiểu/định dạng đích.
4. Trả quyết định cho từng field; giá trị chưa được chấp nhận không đi ra Final dưới dạng khác `null`.

Kiểm tra hình dạng, ID tồn tại và kiểu dữ liệu là kiểm tra xác định. Cách kiểm tra grounding, fuzzy match, luật hoặc LLM verifier là **TBD**. Khớp ký tự chưa đủ xác nhận đúng field, ví dụ nhầm ngày viện dẫn với ngày ban hành. Giá trị tổng hợp cần kiểm tra sự hỗ trợ về ngữ nghĩa từ các retrieval unit nguồn.

M4 không tự tìm retrieval unit mới hoặc gọi M2/M3 trong luồng nền. Nếu có vòng phản hồi, runner điều phối; điều kiện retry, phạm vi truy hồi lại và điều kiện dừng là TBD theo hướng nghiên cứu của proposal.

### 7.2. Đầu ra kiểm tra: ValidationResult

```json
{
  "document_id": "doc_0001",
  "schema_id": "admin_doc",
  "fields": [
    {
      "field_id": "document_number",
      "value": "123/QĐ-UBND",
      "evidence_ids": ["ru_0001"],
      "status": "accepted",
      "messages": []
    },
    {
      "field_id": "issue_date",
      "value": "2026-11-05",
      "evidence_ids": ["ru_0002"],
      "status": "accepted",
      "messages": []
    },
    {
      "field_id": "signer",
      "value": null,
      "evidence_ids": [],
      "status": "not_found",
      "messages": []
    }
  ]
}
```

Ví dụ minh họa hình dạng kết quả khi bộ kiểm tra chấp nhận ứng viên, không khẳng định một thuật toán grounding đã được lựa chọn.

| status | Ý nghĩa | value |
| --- | --- | --- |
| `accepted` | Đã qua grounding, chuẩn hóa và kiểm tra kiểu theo chính sách được hiện thực | Giá trị đúng kiểu, khác null |
| `not_found` | M3 không có ứng viên | null |
| `rejected` | Có ứng viên nhưng bị bác bỏ, như ngày không hợp lệ hoặc không có nguồn hỗ trợ | null |
| `unverified` | Có ứng viên nhưng chưa thể kết luận, như bước kiểm chứng chưa hiện thực | null |

`messages` ghi lý do cho rejected/unverified. Hai trạng thái này giữ evidence_ids hợp lệ đã xét để kiểm tra; ứng viên gốc vẫn nằm trong ExtractionResult. Không gán accepted chỉ vì JSON/type hợp lệ.

Lỗi cấu trúc/tham chiếu đầu vào là lỗi contract của lời gọi module, không phải rejected của field. Lỗi engine/API là lỗi thực thi, không đổi thành not_found/unverified.

### 7.3. FinalOutput

```json
{
  "document_number": "123/QĐ-UBND",
  "issue_date": "2026-11-05",
  "signer": null
}
```

Giữ JSON phẳng như bản phác thảo:

- Key là `TargetSchema.fields[].id`, không phải name.
- Giá trị lấy từ ValidationResult sau chuẩn hóa; chỉ accepted có giá trị khác null.
- Không thêm document_id, status hoặc evidence vào Final; chúng nằm ở artefact riêng.
- Hàm `to_final` kiểm tra và chiếu theo schema, không trích xuất hoặc quyết định grounding.

## 8. Typed models và interface Python

### 8.1. Data models

Model dùng chung được đặt trong `src/models.py`, theo hướng Pydantic đã ghi trong README/requirements. Ví dụ dùng Pydantic 2 và Python 3.10+.

Đây là model ở mức interface: kiểm tra hình dạng và một số ràng buộc cục bộ, **chưa hiện thực thuật toán của module**. Các ràng buộc liên đối tượng ở mục 8.2 cần được kiểm tra thêm tại biên module.

```python
from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, model_validator

NonEmpty: TypeAlias = Annotated[str, Field(min_length=1)]
PositiveInt: TypeAlias = Annotated[int, Field(ge=1)]
BBox: TypeAlias = Annotated[list[float], Field(min_length=4, max_length=4)]
Confidence: TypeAlias = Annotated[float, Field(ge=0.0, le=1.0)]
FieldType: TypeAlias = Literal["string", "date", "number"]
Value: TypeAlias = StrictStr | StrictInt | StrictFloat | None
FinalOutput: TypeAlias = dict[str, Value]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class FieldSpec(ContractModel):
    id: NonEmpty
    name: NonEmpty
    description: NonEmpty
    type: FieldType


class TargetSchema(ContractModel):
    schema_id: NonEmpty
    fields: list[FieldSpec] = Field(min_length=1)


class DocumentInput(ContractModel):
    document_id: NonEmpty
    source_path: NonEmpty
    source_type: Literal["pdf", "image"]
    mode: Literal["auto", "digital", "scanned"]


class SourceLine(ContractModel):
    id: NonEmpty
    page: PositiveInt
    text: NonEmpty
    bbox: BBox
    reading_order: PositiveInt
    ocr_confidence: Confidence | None


class RetrievalUnit(ContractModel):
    id: NonEmpty
    text: NonEmpty
    line_ids: list[NonEmpty] = Field(min_length=1)
    ocr_confidence: Confidence | None


class DocumentRepresentation(ContractModel):
    document_id: NonEmpty
    total_pages: PositiveInt
    lines: dict[NonEmpty, SourceLine]
    retrieval_units: dict[NonEmpty, RetrievalUnit]

    @model_validator(mode="after")
    def check_mapping_ids(self) -> "DocumentRepresentation":
        for collection in (self.lines, self.retrieval_units):
            for key, item in collection.items():
                if key != item.id:
                    raise ValueError(f"Mapping key {key!r} differs from id {item.id!r}")
        return self


class CandidateEvidence(ContractModel):
    unit_id: NonEmpty
    rank: PositiveInt
    score: float | None


class FieldRetrieval(ContractModel):
    field_id: NonEmpty
    evidence: list[CandidateEvidence]


class RetrievalResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    results: list[FieldRetrieval]


class ExtractedField(ContractModel):
    field_id: NonEmpty
    raw_value: str | None
    value: Value
    evidence_ids: list[NonEmpty]


class ExtractionResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    fields: list[ExtractedField]


class ValidatedField(ContractModel):
    field_id: NonEmpty
    value: Value
    evidence_ids: list[NonEmpty]
    status: Literal["accepted", "not_found", "rejected", "unverified"]
    messages: list[str]


class ValidationResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    fields: list[ValidatedField]


class PipelineResult(ContractModel):
    validation: ValidationResult
    final: FinalOutput
```

Các thuộc tính nullable vẫn bắt buộc có key trong JSON; `null` không đồng nghĩa được bỏ key. `lines` và `retrieval_units` là dict bắt buộc; `line_ids` là danh sách nguồn bắt buộc, không rỗng cho mỗi unit. Validator kiểm tra key == id trong cả hai dict. `Value` loại boolean và tránh tự đổi chuỗi số thành số. Kiểu cụ thể theo từng field cần kiểm tra cùng TargetSchema ở M4; chỉ annotation `FinalOutput` chưa đảm bảo điều này.

### 8.2. Ràng buộc tại biên module

| Biên | Kiểm tra cần thêm ngoài hình dạng model |
| --- | --- |
| Input/schema | Chuỗi định danh, tên và mô tả không chỉ có khoảng trắng; field ID không trùng; file truy cập được; source_type/mode tương thích. Không âm thầm sửa ID. |
| M1 | Đúng document_id đầu vào; hai dict bắt buộc; key == object.id; không trùng key JSON; line.page trong 1..total_pages; bbox line hợp lệ; reading_order line liên tục theo trang; unit.line_ids không rỗng, không lặp, tra được trong lines và bao phủ nguồn nội dung unit. Cho phép nhiều trang/chồng lấn giữa unit. |
| M2 | Đúng document/schema và tập field; evidence tồn tại, không trùng; rank liên tục; số ứng viên không vượt top_k. |
| M3 | Đúng document/schema và tập field; quan hệ raw_value/value/null hợp lệ; evidence tồn tại, không trùng và nằm trong ứng viên của field ở M2. |
| M4 | Kiểm tra lại đầu vào theo schema/document; status/value/evidence/messages nhất quán; accepted đúng kiểu field và có evidence; not_found không có evidence. Chính sách grounding là TBD. |
| Final | Key đúng tập field; chỉ nhận giá trị accepted hoặc null; chuỗi không rỗng, ngày hợp lệ theo lịch, số hữu hạn và không phải boolean. |

Hiện chưa tạo contracts.py hoặc interfaces.py. Ràng buộc thuộc một đối tượng được đặt trong model; các kiểm tra liên đối tượng sẽ được đặt trong module liên quan khi hiện thực. Kiểm tra cần nhiều đối tượng phải nhận đủ schema/document/retrieval, không trông chờ model đơn lẻ tự biết dữ liệu bên ngoài.

### 8.3. Chữ ký hàm của các module

Mỗi module cung cấp một hàm xử lý chính. Các chữ ký dưới đây chỉ chốt kiểu đầu vào/đầu ra; phần thân và cơ chế xử lý là TBD.

```python
from src.models import (
    DocumentInput,
    DocumentRepresentation,
    ExtractionResult,
    FinalOutput,
    PipelineResult,
    RetrievalResult,
    TargetSchema,
    ValidationResult,
)


def process_document(source: DocumentInput) -> DocumentRepresentation:
    ...


def retrieve_fields(
    document: DocumentRepresentation,
    schema: TargetSchema,
    *,
    top_k: int,
) -> RetrievalResult:
    ...


def extract_fields(
    document: DocumentRepresentation,
    schema: TargetSchema,
    retrieval: RetrievalResult,
) -> ExtractionResult:
    ...


def validate_fields(
    document: DocumentRepresentation,
    schema: TargetSchema,
    extraction: ExtractionResult,
) -> ValidationResult:
    ...


def to_final(
    validation: ValidationResult,
    schema: TargetSchema,
) -> FinalOutput:
    ...


def run_pipeline(
    source: DocumentInput,
    schema: TargetSchema,
    *,
    top_k: int,
) -> PipelineResult:
    ...
```

Các hàm nhận/trả typed objects trong bộ nhớ. JSON dùng để lưu/đọc artefact; không bắt buộc serialize rồi deserialize ở mỗi lời gọi.

Hiện giữ dependencies tường minh: M3 và M4 vẫn nhận DocumentRepresentation cùng schema. Cách gói toàn bộ dữ liệu thành output bước trước hoặc một context dùng chung để refactor luồng truyền dữ liệu là **TBD**, chưa thay đổi ở bản này.

top_k phải là số nguyên dương, không phải boolean. Cấu hình engine/model và tham số thuật toán sẽ được bổ sung khi thiết kế cơ chế bên trong module.

### 8.4. Mapping JSON ↔ code

| Payload | Model/kiểu | Hàm nhận hoặc tạo |
| --- | --- | --- |
| Target Schema | `TargetSchema`, `FieldSpec` | M2, M3, M4, runner và to_final |
| Input tài liệu | `DocumentInput` | process_document nhận |
| M1 → M2 | `DocumentRepresentation` | M1 tạo; M2/M3/M4 nhận |
| `lines[line_id]` | `SourceLine` | Tra trực tiếp line nguồn, gồm page/bbox |
| `retrieval_units[unit_id]` | `RetrievalUnit` | Tra trực tiếp đơn vị truy hồi; line_ids dẫn về nguồn |
| M2 → M3 | `RetrievalResult` | M2 tạo; M3 nhận |
| M3 → M4 | `ExtractionResult` | M3 tạo; M4 nhận |
| Kết quả M4 | `ValidationResult` | M4 tạo; to_final nhận |
| Final phẳng | `FinalOutput` | to_final tạo |
| Kết quả runner | `PipelineResult` | Gồm validation và final trong bộ nhớ; không thay định dạng file Final |

Key dict là định danh tra cứu; object bên trong luôn giữ id trùng key. JSON parser phải từ chối key trùng trong cùng object trước khi chuyển thành dict; nếu để parser ghi đè key thì model không còn phát hiện được dữ liệu đã mất.

Sau bước kiểm tra key JSON trùng, adapter Pydantic có thể đọc bằng `Model.model_validate_json(text)`; riêng lời gọi này không thay thế kiểm tra key trùng. Ghi bằng `obj.model_dump_json(indent=2)`; JSON `null` tương ứng Python `None`. Final là dict động, được ghi bằng bộ ghi JSON chuẩn sau khi to_final đã kiểm tra theo schema. Không tạo class có tên field cố định theo ví dụ.

### 8.5. Kết quả dữ liệu và lỗi

- Không tìm thấy thông tin: trả field có value null theo contract.
- Input/output sai cấu trúc, thiếu field, ID sai hoặc tham chiếu không tồn tại: báo lỗi contract, dừng lời gọi.
- Không mở được file, engine/API lỗi hoặc adapter chưa hiện thực: báo lỗi thực thi, không chuyển thành null.
- Quyết định bác bỏ hoặc chưa kiểm chứng được một ứng viên hợp lệ: trả trạng thái field ở ValidationResult như mục 7.
- Hàm Python báo lỗi bằng exception, có thể dùng hai loại chung `ContractError`, `ModuleExecutionError`; chưa cần chốt hệ mã lỗi chi tiết.

## 9. Tổ chức module và runner

### 9.1. Khung file hiện tại

Mỗi module có một file hiện thực chứa hàm xử lý chính và __init__.py rỗng đánh dấu package. Các main.py chạy thử riêng đã tạm gỡ; src/main.py gọi trực tiếp các hàm module.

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

models.py chứa kiểu dữ liệu dùng chung. Chưa tạo contracts.py, interfaces.py hoặc artifact_io.py; phần đọc/ghi tối thiểu nằm trong src/main.py.

Khung hiện có chữ ký hàm và các model; hàm xử lý M1–M4 cùng to_final báo NotImplementedError cho đến khi được hiện thực. run_pipeline trong src/main.py đã nối lời gọi tuần tự nhưng chưa thể xử lý tài liệu end-to-end.

Có thể xem tham số chạy thử từ thư mục workspace bằng:

```text
python -m src.main --help
```

Chỉ giữ src/main.py làm điểm chạy chung. Các module được import và gọi như hàm Python. Khi phần xử lý còn TBD, chạy input hợp lệ báo chưa hiện thực và không ghi output giả.

Runner gọi process_document → retrieve_fields → extract_fields → validate_fields → to_final. run_pipeline trả PipelineResult; main.py hiện chỉ ghi final.json theo đường dẫn --output. Các file đầu ra dùng chế độ tạo mới, không ghi đè file đã tồn tại.

Lưu đủ artefact từng bước, kiểm tra key JSON trùng và các kiểm tra liên đối tượng ở mục 8.2 vẫn là TODO; chưa được hiện thực chỉ bởi việc tạo các file này. Baseline và hệ đánh giá được thiết kế sau.

### 9.2. Tham chiếu code M1 cũ khi hiện thực lại

Code M1 phác thảo cũ đã gỡ khỏi nhánh design và còn ở commit cdab410 trên main. Khi hiện thực lại, có thể tham khảo cách chuyển dữ liệu cũ sang contract theo bảng dưới; không cần giữ cách tổ chức code cũ:

| Dữ liệu nội bộ | Contract chung |
| --- | --- |
| RawLine | Mỗi object trong `lines[line_id]`, giữ id bên trong |
| page_number | SourceLine.page |
| Bbox point/pixel và kích thước trang | SourceLine.bbox chuẩn hóa theo trang nguồn |
| Thứ tự dòng | SourceLine.reading_order theo từng trang |
| Confidence digital mặc định 1.0 | ocr_confidence: null |
| Kết quả phân đoạn nội dung M1 | `retrieval_units[unit_id]`, giữ id, text và line_ids nguồn |
| SpatialBlock/block_id cũ | Không ánh xạ máy móc thành unit; điều chỉnh theo phương pháp tạo RetrievalUnit được chọn sau |

Không yêu cầu một retrieval unit tương ứng đúng một spatial block cũ. Bbox và thông tin trang được giữ trên line nguồn; không tạo hộp bao chung cho unit đa trang.

Các ngưỡng/luật TODO trong code là ghi chú phương án, chưa phải quyết định thiết kế phương pháp.

## 10. Ranh giới giữa interface và phương án xử lý

| Chốt ở mức interface | Để TBD khi thiết kế phương pháp |
| --- | --- |
| M1 trả lines và retrieval_units dạng dict id → object; unit truy vết về line | Cách tạo line/unit, phân đoạn ngữ nghĩa, kết hợp nguồn, thứ tự đọc và phân vùng bố cục |
| M1 có nhánh đầu vào digital/scanned/auto | Tiêu chí auto, fallback, PDF mixed, cấu hình OCR và tổng hợp confidence |
| M2 nhận document + schema, trả ứng viên theo field | Embedding, BM25 đối chứng/dense/hybrid, query, scoring, ngưỡng và top_k phù hợp |
| M3 nhận schema + document + retrieval, trả ứng viên kèm nguồn | Model LLM, prompt, gọi từng field/batch, giới hạn ngữ cảnh |
| M4 nhận schema + document + extraction, trả quyết định/giá trị chuẩn | Luật chuẩn hóa chi tiết, grounding, fuzzy match hay verifier |
| Runner gọi các hàm module và có thể lưu artefact | Cách gói dữ liệu giữa các bước; retry, truy hồi/trích xuất lại có mục tiêu, giới hạn số vòng |

Trade-off để lưu ý khi chọn phương án sau: retrieval unit nhỏ định vị chính xác hơn nhưng dễ thiếu ngữ cảnh; tăng ngữ cảnh có thể tăng recall và chi phí/nhiễu; grounding chặt hơn có thể giảm kết quả sai nhưng tăng số field bị để null. Chưa lựa chọn phương án hoặc ngưỡng nào từ các nhận xét này.

## 11. Kiểm tra contract bằng bộ ví dụ

Trước khi hiện thực thuật toán, có thể kiểm tra các interface bằng fixture/mock:

- Ba field đi xuyên suốt JSON mẫu; signer không có dữ liệu nhưng vẫn có key với null ở Final.
- Hai dict dùng key trùng object.id; mọi unit_id/line_id tham chiếu đều tồn tại. Evidence M3 thuộc ứng viên M2 của đúng field.
- Unit ru_0003 tham chiếu line ở hai trang, không cần một bbox duy nhất; nhiều unit có thể chia sẻ line.
- Key khác id, key JSON trùng hoặc line_id không tồn tại phải bị báo lỗi contract.
- M3 giữ nguồn ngày nguyên văn, M4 minh họa giá trị chuẩn `2026-11-05`; không cần chốt thuật toán parse ngày để thống nhất định dạng đích.
- Đổi sang schema có field khác mà không sửa tên field trong interface/code điều phối.
- Input thiếu field, rank trùng, evidence sai, output LLM sai JSON phải bị phân biệt với trường hợp không tìm thấy thông tin.

Các kiểm tra này xác nhận dữ liệu nối được giữa module, chưa xác nhận chất lượng OCR, retrieval, extraction hoặc grounding.
