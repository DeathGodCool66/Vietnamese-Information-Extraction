# Thiết kế framework KIE cho văn bản hành chính tiếng Việt

> Bản thiết kế tham khảo v1: kiến trúc, hợp đồng dữ liệu và interface Python.
> Các model, cấu trúc thư mục và CLI dưới đây là thiết kế đề xuất, chưa phải chức năng đã hiện thực.

## 1. Mục tiêu và các quyết định giữ nguyên

Bài toán: **F(D, S) → Y**, trong đó D là tài liệu hành chính tiếng Việt, S là Target Schema động, Y là dữ liệu có cấu trúc theo S.

Tài liệu này cụ thể hóa bản JSON đã phác thảo trong design ban đầu, đối chiếu với [proposal](../proposal.pdf), nhất là phần 1.2, 3 và 4. Phạm vi gồm PDF digital, PDF scan và ảnh; không xây OCR hay LLM mới từ đầu. LLM có thể được dùng qua API hoặc triển khai cục bộ. Các trường có thể là thông tin định danh hoặc nội dung nghiệp vụ cần phân tích/tổng hợp ngữ nghĩa.

Giữ kiến trúc bốn module:

1. **M1 — Document Processing:** tạo biểu diễn tài liệu gồm text, vị trí và các block.
2. **M2 — Field-guided Retrieval:** chọn block ứng viên theo mô tả từng field; giữ hướng truy hồi ngữ nghĩa trong proposal.
3. **M3 — LLM Extraction:** trích xuất giá trị ứng viên từ ngữ cảnh được chọn.
4. **M4 — Validation / Grounding and Verification:** kiểm tra nguồn bằng chứng, chuẩn hóa và quyết định giá trị được chấp nhận.

**Target Schema động** nghĩa là tập field đến từ dữ liệu đầu vào, không viết cố định trong code. Các field `document_number`, `issue_date`, `signer` trong ví dụ không giới hạn framework vào ba field này.

Chọn tổ chức **modular monolith**: các module gọi nhau trong một tiến trình Python, có runner chính và CLI riêng tùy chọn. Không cần triển khai thành các dịch vụ hay executable độc lập.

Tài liệu tập trung vào contract/interface để bắt đầu hiện thực. Thuật toán gom block, retriever cụ thể, embedding model, prompt, grounding và retry vẫn là **TBD**, có trade-off ở mục 10.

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

JSON M2 chỉ chứa tham chiếu block. Do đó M3 phải nhận cả DocumentRepresentation để tra nội dung, không chỉ nhận RetrievalResult. M4 cũng cần DocumentRepresentation để đối chiếu bằng chứng.

## 2. Quy ước chung

| Thành phần | Quy ước v1 |
| --- | --- |
| JSON | UTF-8, JSON hợp lệ; không dùng dấu phẩy thừa, `...`, NaN hoặc Infinity trong file thực tế. |
| Tên thuộc tính | `snake_case`; giữ các tên chính đã phác thảo: `fields`, `pages`, `blocks`, `results`, `evidence`. |
| `document_id` | Chuỗi không rỗng định danh tài liệu; thống nhất qua các module. |
| `schema_id` | Chuỗi không rỗng định danh một định nghĩa schema. Khi thay đổi tập field hoặc ý nghĩa/type/mô tả, cấp id mới. |
| `field_id` | Tham chiếu đúng `TargetSchema.fields[].id`, phân biệt hoa/thường; không suy từ tên hiển thị. |
| Line/block ID | Duy nhất trong một DocumentRepresentation; dạng `p1_l1`, `p1_b1` chỉ là quy ước đặt tên. |
| Trang | Đánh số từ 1; có đủ trang theo thứ tự; `total_pages == len(pages)`. Trang không có text vẫn xuất hiện với danh sách rỗng. |
| `bbox` | `[xmin, ymin, xmax, ymax]`, chuẩn hóa về [0, 1], gốc trên trái, x sang phải, y xuống dưới; `xmin < xmax`, `ymin < ymax`. |
| `reading_order` | Thứ tự đọc block trong từng trang, bắt đầu từ 1 và liên tục; danh sách block được sắp theo thứ tự này. Thuật toán xác định thứ tự là TBD. |
| `ocr_confidence` | Số hữu hạn trong [0, 1] hoặc `null`. PDF digital dùng `null` vì không thực hiện OCR; OCR không cung cấp confidence cũng dùng `null`. |
| Thiếu giá trị | Dùng `null`, không dùng chuỗi rỗng, `"null"` hoặc giá trị giả. Lỗi xử lý không được biến thành kết quả thiếu dữ liệu. |
| Tập field | M2, M3, M4 có đúng một mục cho mỗi field, theo thứ tự Target Schema. Final có đủ key schema và không có key ngoài schema. |
| Tham chiếu | `block_id`, `evidence_ids`, `line_ids` phải tra được trong đúng biểu diễn tài liệu đang dùng. |
| Thay đổi contract | Cập nhật đồng thời tài liệu, model và nơi đọc/ghi khi đổi tên, ý nghĩa hoặc ràng buộc bắt buộc. Các ví dụ trong tài liệu cùng thuộc contract v1. |

Các artefact M1–M4 phải thuộc cùng tài liệu, cùng schema và cùng lần xử lý. ID block chỉ ổn định trong biểu diễn đã lưu. Chạy lại M1 với cách gom block khác thì phải chạy lại các bước phụ thuộc; không ghép retrieval cũ với document mới chỉ vì trùng `document_id`. CLI v1 chưa có hash/version tự phát hiện mọi trường hợp trộn artefact.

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
- `type`: một trong `string`, `date`, `number` ở v1.
- Schema có ít nhất một field. Không thêm `required`: mọi field đều được yêu cầu trích xuất và phải xuất hiện ở Final; không tìm thấy thì trả `null`.

### Kiểu tại Final

| `type` | Giá trị hợp lệ ngoài `null` | Ví dụ |
| --- | --- | --- |
| `string` | Chuỗi không rỗng sau khi bỏ khoảng trắng hai đầu | `"123/QĐ-UBND"` |
| `date` | Ngày hợp lệ theo lịch, dạng chuỗi `YYYY-MM-DD` | `"2026-11-05"` |
| `number` | JSON number hữu hạn; không phải boolean hoặc chuỗi số | `123`, `12.5` |

M4 chịu trách nhiệm chuẩn hóa giá trị cuối. Không tự điền phần ngày bị thiếu hoặc đoán cách đọc một chuỗi số mơ hồ; quy tắc chuyển đổi chi tiết là TBD.

Field nghiệp vụ như nội dung quyết định, trách nhiệm hoặc điều kiện có thể biểu diễn bằng `string` ở v1, kể cả khi giá trị cần tổng hợp từ nhiều block. V1 chưa hỗ trợ array/object hoặc nhiều giá trị riêng biệt cho một field. Khi cần, mở rộng contract thay vì nhét JSON con vào một chuỗi.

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
- `source_type`: `pdf` hoặc `image`. V1 quy ước một file ảnh là một trang; nhiều ảnh thành một tài liệu là phần mở rộng TBD.
- `mode`: `digital`, `scanned` hoặc `auto`.
- Nhánh PDF digital định hướng dùng **PyMuPDF**; PDF scan/ảnh dùng **PaddleOCR**, theo thiết kế hiện có.
- Ảnh chỉ dùng `scanned` hoặc `auto`; `digital` cho ảnh là cấu hình không hợp lệ.
- Tiêu chí `auto`, xử lý PDF trộn digital/scan và fallback là TBD. Nếu adapter/nhánh chưa hiện thực thì báo lỗi rõ, không ngầm trả danh sách rỗng.
- M1 không cần Target Schema; biểu diễn tài liệu có thể dùng lại cho schema khác.

### 4.2. Line và block

- **Line:** đơn vị dòng do tầng trích xuất/OCR tạo ra, có text và vị trí. Hai engine không nhất thiết phân đoạn line giống nhau.
- **Block:** đơn vị văn bản có text và bbox mà M1 xuất cho retrieval, nằm trên cùng một trang. Có thể tương ứng một hoặc nhiều line; chưa quy định cách xác định block hay bắt buộc block là đoạn văn, điều hoặc khoản.
- `pages[].lines` và `blocks[].line_ids` là phần truy vết tùy chọn, mặc định danh sách rỗng nếu không xuất line nguồn. Khi có line_ids, chúng theo thứ tự ghép và phải tham chiếu line cùng trang. Không buộc M1 phải dùng thuật toán gom line để tạo block.
- Block text giữ dấu tiếng Việt và nội dung nguồn; không sửa số hiệu/chính tả theo suy đoán. Nếu block được ghép từ các line đã xuất, dùng `\n` để giữ ranh giới dòng. Quy tắc tái dựng line, khử nhiễu và gom nhóm là TBD.
- Nếu xuất line_ids, block bbox phải bao các line được tham chiếu. Tầng xử lý có thể dùng pixel/point nội bộ nhưng phải chuẩn hóa trước khi xuất.
- Cách tổng hợp confidence cấp block là TBD. Khi chưa có quy tắc thì dùng `null`, không mặc định lấy trung bình hoặc gán digital bằng 1.0.

### 4.3. Đầu ra: DocumentRepresentation — M1 → M2

Ví dụ một trang, dùng xuyên suốt các bước sau:

```json
{
  "document_id": "doc_0001",
  "total_pages": 1,
  "pages": [
    {
      "page": 1,
      "lines": [
        {
          "id": "p1_l1",
          "text": "Số: 123/QĐ-UBND",
          "bbox": [0.10, 0.12, 0.40, 0.15],
          "ocr_confidence": null
        },
        {
          "id": "p1_l2",
          "text": "Hà Nội, ngày 05 tháng 11 năm 2026",
          "bbox": [0.55, 0.12, 0.95, 0.15],
          "ocr_confidence": null
        }
      ],
      "blocks": [
        {
          "id": "p1_b1",
          "text": "Số: 123/QĐ-UBND",
          "bbox": [0.10, 0.12, 0.40, 0.15],
          "reading_order": 1,
          "ocr_confidence": null,
          "line_ids": ["p1_l1"]
        },
        {
          "id": "p1_b2",
          "text": "Hà Nội, ngày 05 tháng 11 năm 2026",
          "bbox": [0.55, 0.12, 0.95, 0.15],
          "reading_order": 2,
          "ocr_confidence": null,
          "line_ids": ["p1_l2"]
        }
      ]
    }
  ]
}
```

Giữ cấu trúc `document_id / total_pages / pages / blocks` ban đầu; ví dụ bổ sung `lines` và `line_ids` để minh họa truy vết tùy chọn. Nếu không xuất line nguồn, có thể bỏ hai thuộc tính này hoặc dùng danh sách rỗng; khi đó chỉ truy vết tới block/bbox. Không yêu cầu lưu toàn bộ output riêng của OCR engine vào contract chung.

Trang thật sự không có text có `lines: []`, `blocks: []`. Lỗi mở tài liệu, lỗi OCR hoặc nhánh chưa hỗ trợ là lỗi thực thi. V1 không xuất tài liệu bị thiếu trang do chỉ xử lý thành công một phần.

## 5. M2 — Field-guided Retrieval

### Đầu vào và trách nhiệm

**Đầu vào đầy đủ:** DocumentRepresentation + TargetSchema + `top_k` (số nguyên dương từ cấu hình chạy).

M2 sử dụng `id`, `name`, `description`, `type` để định hướng tìm block cho từng field. Proposal định hướng biểu diễn vector và tương đồng ngữ nghĩa; embedding model, cách tạo query, xếp hạng, BM25 làm đối chứng hay hybrid đều chưa chốt.

### Đầu ra: RetrievalResult — M2 → M3

```json
{
  "document_id": "doc_0001",
  "schema_id": "admin_doc",
  "results": [
    {
      "field_id": "document_number",
      "evidence": [
        {"block_id": "p1_b1", "rank": 1, "score": 8.3}
      ]
    },
    {
      "field_id": "issue_date",
      "evidence": [
        {"block_id": "p1_b2", "rank": 1, "score": 6.7}
      ]
    },
    {
      "field_id": "signer",
      "evidence": []
    }
  ]
}
```

- Mỗi field có 0 đến `top_k` ứng viên; không lặp block trong cùng field. Một block có thể là ứng viên của nhiều field.
- `rank` bắt đầu từ 1, liên tục, không trùng trong từng field; evidence được sắp theo rank.
- `score` là điểm retrieval hữu hạn hoặc `null` nếu backend chỉ có thứ hạng. Điểm ví dụ chỉ minh họa contract, không thuộc một retriever đã chọn.
- Score không mặc định nằm trong [0, 1], không phải xác suất đúng, không so trực tiếp giữa các phương pháp/field. Chiều điểm và cách xử lý hòa điểm thuộc cấu hình retriever; rank là thứ tự ưu tiên cuối.
- Evidence tại M2 là **ứng viên**, chưa phải bằng chứng đã được xác thực cho giá trị.
- Không có ứng viên thì `evidence: []`, không bỏ field khỏi results.
- Bổ sung `schema_id` để gắn kết quả với schema đã sử dụng.

## 6. M3 — LLM Extraction

### Đầu vào và trách nhiệm

**Đầu vào đầy đủ:** RetrievalResult + DocumentRepresentation + TargetSchema.

M3 tra `block_id → text` từ M1 và xây ngữ cảnh từ các ứng viên M2 của từng field. Nhận toàn bộ DocumentRepresentation trong hàm Python không đồng nghĩa đưa toàn văn vào LLM.

V1 yêu cầu evidence M3 chọn nằm trong tập ứng viên của **chính field đó**. Nếu cần block lân cận, M2 phải bổ sung chúng trước khi đưa sang M3.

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
      "evidence_ids": ["p1_b1"]
    },
    {
      "field_id": "issue_date",
      "raw_value": "ngày 05 tháng 11 năm 2026",
      "value": "05/11/2026",
      "evidence_ids": ["p1_b2"]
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

- `raw_value`: nội dung nguồn dùng làm cơ sở cho ứng viên, giữ nguyên văn. Với nhiều đoạn nguồn, có thể nối các đoạn nguyên văn bằng xuống dòng; không yêu cầu toàn chuỗi phải là một substring liên tục của một block. Không dùng trường này để lưu lời giải thích của mô hình.
- `value`: giá trị ứng viên; có thể đã diễn giải/tổng hợp ngữ nghĩa nhưng chưa đảm bảo đúng định dạng đích. V1 cho phép chuỗi, số hữu hạn hoặc `null`; không dùng boolean, object, array.
- `evidence_ids`: các block thực sự dùng cho ứng viên, không lặp và thuộc tập ứng viên của field. Không sao chép mọi block M2 nếu không sử dụng.
- Ứng viên khác `null` phải có raw_value không rỗng và ít nhất một evidence. ID hợp lệ chưa đủ chứng minh giá trị đúng.
- Không rút ra được ứng viên thì raw_value và value đều `null`, evidence_ids rỗng. Candidate evidence vẫn được giữ trong artefact M2.
- M3 có thể tổng hợp nội dung từ nhiều block; việc kiểm chứng cần xét ý nghĩa, không chỉ so chuỗi.
- Prompt, model LLM, gọi theo field/batch, giới hạn token và xử lý nhiều đoạn nguồn là TBD.
- Output LLM sai JSON, thiếu field hoặc sai hình dạng là lỗi contract; không coi là không tìm thấy dữ liệu. Retry/repair chưa chốt.

## 7. M4 — Validation và Final Output

### 7.1. Đầu vào và trách nhiệm

**Đầu vào đầy đủ:** ExtractionResult + TargetSchema + DocumentRepresentation.

M4:

1. Kiểm tra tài liệu/schema, tập field và các evidence tham chiếu.
2. Kiểm tra ứng viên có được nội dung evidence hỗ trợ không (**grounding**).
3. Chuẩn hóa theo type của field và kiểm tra kiểu/định dạng đích.
4. Trả quyết định cho từng field; giá trị chưa được chấp nhận không đi ra Final dưới dạng khác `null`.

Kiểm tra hình dạng, ID tồn tại và kiểu dữ liệu là kiểm tra xác định. Cách kiểm tra grounding, fuzzy match, luật hoặc LLM verifier là **TBD**. Khớp ký tự chưa đủ xác nhận đúng field, ví dụ nhầm ngày viện dẫn với ngày ban hành. Giá trị tổng hợp cần kiểm tra sự hỗ trợ về ngữ nghĩa từ các block nguồn.

M4 không tự tìm block mới hoặc gọi M2/M3 trong luồng nền. Nếu có vòng phản hồi, runner điều phối; điều kiện retry, phạm vi truy hồi lại và điều kiện dừng là TBD theo hướng nghiên cứu của proposal.

### 7.2. Đầu ra kiểm tra: ValidationResult

```json
{
  "document_id": "doc_0001",
  "schema_id": "admin_doc",
  "fields": [
    {
      "field_id": "document_number",
      "value": "123/QĐ-UBND",
      "evidence_ids": ["p1_b1"],
      "status": "accepted",
      "messages": []
    },
    {
      "field_id": "issue_date",
      "value": "2026-11-05",
      "evidence_ids": ["p1_b2"],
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

Đề xuất đặt model dùng chung trong `src/schemas.py`, theo hướng Pydantic đã ghi trong README/requirements. Ví dụ dùng Pydantic 2 và Python 3.10+.

Đây là model ở mức interface: kiểm tra hình dạng và một số ràng buộc cục bộ, **chưa hiện thực thuật toán của module**. Các ràng buộc liên đối tượng ở mục 8.2 cần được kiểm tra thêm tại biên module.

```python
from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr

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
    text: NonEmpty
    bbox: BBox
    ocr_confidence: Confidence | None


class SpatialBlock(ContractModel):
    id: NonEmpty
    text: NonEmpty
    bbox: BBox
    reading_order: PositiveInt
    ocr_confidence: Confidence | None
    line_ids: list[NonEmpty] = Field(default_factory=list)


class DocumentPage(ContractModel):
    page: PositiveInt
    lines: list[SourceLine] = Field(default_factory=list)
    blocks: list[SpatialBlock]


class DocumentRepresentation(ContractModel):
    document_id: NonEmpty
    total_pages: PositiveInt
    pages: list[DocumentPage] = Field(min_length=1)


class CandidateEvidence(ContractModel):
    block_id: NonEmpty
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

Các thuộc tính nullable vẫn bắt buộc có key trong JSON; `null` không đồng nghĩa được bỏ key. Riêng `lines`/`line_ids` có default vì là phần truy vết tùy chọn. `Value` loại boolean và tránh tự đổi chuỗi số thành số. Kiểu cụ thể theo từng field cần kiểm tra cùng TargetSchema ở M4; chỉ annotation `FinalOutput` chưa đảm bảo điều này.

### 8.2. Ràng buộc tại biên module

| Biên | Kiểm tra cần thêm ngoài hình dạng model |
| --- | --- |
| Input/schema | Chuỗi định danh, tên và mô tả không chỉ có khoảng trắng; field ID không trùng; file truy cập được; source_type/mode tương thích. Không âm thầm sửa ID. |
| M1 | Đúng document_id đầu vào; trang 1..N và đúng tổng trang; line/block ID duy nhất; bbox trong miền và đúng thứ tự tọa độ; reading order liên tục; nếu có line_ids thì không lặp, cùng trang và text/bbox phù hợp line nguồn. |
| M2 | Đúng document/schema và tập field; evidence tồn tại, không trùng; rank liên tục; số ứng viên không vượt top_k. |
| M3 | Đúng document/schema và tập field; quan hệ raw_value/value/null hợp lệ; evidence tồn tại, không trùng và nằm trong ứng viên của field ở M2. |
| M4 | Kiểm tra lại đầu vào theo schema/document; status/value/evidence/messages nhất quán; accepted đúng kiểu field và có evidence; not_found không có evidence. Chính sách grounding là TBD. |
| Final | Key đúng tập field; chỉ nhận giá trị accepted hoặc null; chuỗi không rỗng, ngày hợp lệ theo lịch, số hữu hạn và không phải boolean. |

Có thể đặt kiểm tra dùng chung trong `src/contracts.py` hoặc validator của model khi hiện thực. Kiểm tra cần nhiều đối tượng phải nhận đủ schema/document/retrieval, không trông chờ model đơn lẻ tự biết dữ liệu bên ngoài.

### 8.3. Chữ ký gọi module

Mỗi module cung cấp đối tượng có phương thức `run`. `Protocol` mô tả chữ ký, không chọn cách xử lý. Các engine/config cụ thể sẽ được truyền vào implementation khi thiết kế phương pháp sau này.

```python
from typing import Protocol

from src.schemas import (
    DocumentInput,
    DocumentRepresentation,
    ExtractionResult,
    FinalOutput,
    PipelineResult,
    RetrievalResult,
    TargetSchema,
    ValidationResult,
)


class DocumentProcessor(Protocol):
    def run(self, source: DocumentInput) -> DocumentRepresentation: ...


class FieldRetriever(Protocol):
    def run(
        self,
        document: DocumentRepresentation,
        schema: TargetSchema,
        *,
        top_k: int,
    ) -> RetrievalResult: ...


class LLMExtractor(Protocol):
    def run(
        self,
        document: DocumentRepresentation,
        schema: TargetSchema,
        retrieval: RetrievalResult,
    ) -> ExtractionResult: ...


class ResultValidator(Protocol):
    def run(
        self,
        document: DocumentRepresentation,
        schema: TargetSchema,
        extraction: ExtractionResult,
    ) -> ValidationResult: ...


class PipelineRunner(Protocol):
    def run(
        self,
        source: DocumentInput,
        schema: TargetSchema,
        *,
        top_k: int,
    ) -> PipelineResult: ...


def to_final(
    validation: ValidationResult,
    schema: TargetSchema,
) -> FinalOutput:
    ...  # Interface; phép chiếu được mô tả tại mục 7.3.
```

Trong Python, các module truyền typed objects trong bộ nhớ. JSON là định dạng lưu/đọc artefact hoặc giao tiếp với adapter LLM, không bắt buộc serialize rồi deserialize ở mỗi lời gọi.

`top_k` tại biên gọi phải là số nguyên dương và không phải boolean. Cấu hình model, engine và tham số thuật toán không nằm trong payload nghiệp vụ; chưa cần chốt cấu trúc config chi tiết ở bước interface.

### 8.4. Mapping JSON ↔ code

| Payload | Model/kiểu | Hàm nhận hoặc tạo |
| --- | --- | --- |
| Target Schema | `TargetSchema`, `FieldSpec` | M2, M3, M4, runner và to_final |
| Input tài liệu | `DocumentInput` | DocumentProcessor.run nhận |
| M1 → M2 | `DocumentRepresentation` | M1 tạo; M2/M3/M4 nhận |
| `pages[].lines[]` | `SourceLine` | Truy vết line trong M1 |
| `pages[].blocks[]` | `SpatialBlock` | Đơn vị truy hồi |
| M2 → M3 | `RetrievalResult` | M2 tạo; M3 nhận |
| M3 → M4 | `ExtractionResult` | M3 tạo; M4 nhận |
| Kết quả M4 | `ValidationResult` | M4 tạo; to_final nhận |
| Final phẳng | `FinalOutput` | to_final tạo |
| Kết quả runner | `PipelineResult` | Gồm validation và final trong bộ nhớ; không thay định dạng file Final |

Adapter Pydantic đọc bằng `Model.model_validate_json(text)`, ghi bằng `obj.model_dump_json(indent=2)`; JSON `null` tương ứng Python `None`. Final là dict động, được ghi bằng bộ ghi JSON chuẩn sau khi to_final đã kiểm tra theo schema. Không tạo class có tên field cố định theo ví dụ.

### 8.5. Kết quả dữ liệu và lỗi

- Không tìm thấy thông tin: trả field có value null theo contract.
- Input/output sai cấu trúc, thiếu field, ID sai hoặc tham chiếu không tồn tại: báo lỗi contract, dừng lời gọi.
- Không mở được file, engine/API lỗi hoặc adapter chưa hiện thực: báo lỗi thực thi, không chuyển thành null.
- Quyết định bác bỏ hoặc chưa kiểm chứng được một ứng viên hợp lệ: trả trạng thái field ở ValidationResult như mục 7.
- CLI chuyển lỗi contract/thực thi thành exit code khác 0 và thông báo có tên module/nguyên nhân. Bên trong Python có thể dùng hai loại exception chung `ContractError`, `ModuleExecutionError`; chưa cần chốt hệ mã lỗi chi tiết.

## 9. Tổ chức module và runner

### 9.1. Cấu trúc tham khảo

Giữ tên các package đã có trong dự án. Mỗi package chứa logic Python có thể import; `__main__.py` chỉ là lớp bọc CLI tùy chọn, gọi lại cùng implementation.

```text
workspace/
├── design.md
├── src/
│   ├── __init__.py
│   ├── schemas.py                   # Data models dùng chung
│   ├── contracts.py                 # Kiểm tra ràng buộc liên đối tượng
│   ├── interfaces.py                # Các Protocol
│   ├── artifact_io.py               # Adapter đọc/ghi JSON
│   ├── runner.py                    # Ghép pipeline và CLI chính
│   ├── m1_document_processing/
│   │   ├── __init__.py
│   │   ├── __main__.py              # CLI tùy chọn
│   │   ├── pdf_extractor.py         # Đã có bản phác thảo
│   │   ├── ocr_extractor.py
│   │   └── block_aggregator.py
│   ├── m2_semantic_retriever/
│   │   ├── __init__.py
│   │   └── __main__.py
│   ├── m3_llm_extractor/
│   │   ├── __init__.py
│   │   └── __main__.py
│   └── m4_grounding_verifier/
│       ├── __init__.py
│       └── __main__.py
└── outputs/
    └── demo/
        ├── schema.json             # Bản schema dùng cho lần chạy
        ├── m1_document.json
        ├── m2_retrieval.json
        ├── m3_extraction.json
        ├── m4_validation.json
        └── final.json
```

Cấu trúc này là đề xuất, không yêu cầu tạo code implementation trong bước sửa design. Chưa cần tách process, dịch vụ HTTP hoặc hệ thống hàng đợi.

Runner chịu trách nhiệm: đọc/kiểm tra schema → gọi M1 → M2 → M3 → M4 → to_final; kiểm tra contract và lưu output từng bước khi được cấu hình. Các module không tự đọc output file của nhau và không tự gọi module phía trước để retry.

Baseline full-context trong proposal vẫn là cấu hình đối chứng riêng, không làm đổi interface của pipeline chính. Phần đánh giá chất lượng, token, độ trễ và khả năng truy nguyên được thiết kế sau; không thêm hệ đánh giá vào contract này.

### 9.2. CLI đề xuất

Các lệnh dưới đây **chưa phải CLI đã hiện thực**. Chạy từ thư mục workspace; đường dẫn và top_k chỉ là ví dụ.

Chạy toàn bộ:

```text
python -m src.runner --input data/raw/doc_0001.pdf --input-type pdf --document-id doc_0001 --schema schema.json --mode digital --top-k 3 --output-dir outputs/demo
```

Chạy từng module:

```text
python -m src.m1_document_processing --input data/raw/doc_0001.pdf --input-type pdf --document-id doc_0001 --mode digital --output outputs/demo/m1_document.json

python -m src.m2_semantic_retriever --document outputs/demo/m1_document.json --schema schema.json --top-k 3 --output outputs/demo/m2_retrieval.json

python -m src.m3_llm_extractor --document outputs/demo/m1_document.json --schema schema.json --retrieval outputs/demo/m2_retrieval.json --output outputs/demo/m3_extraction.json

python -m src.m4_grounding_verifier --document outputs/demo/m1_document.json --schema schema.json --extraction outputs/demo/m3_extraction.json --output outputs/demo/m4_validation.json --final-output outputs/demo/final.json
```

Mapping tham số M1: `--input → source_path`, `--input-type → source_type`, `--document-id → document_id`, `--mode → mode`.

CLI M3 có RetrievalResult để kiểm tra evidence thuộc tập ứng viên của field. CLI M4 chỉ cần document/schema/extraction theo interface; nếu cần kiểm toán lại candidate membership khi chạy riêng thì có thể bổ sung retrieval như tham số tùy chọn sau.

Quy ước CLI:

- Đọc JSON thành typed objects, gọi cùng interface như runner, ghi kết quả về JSON.
- Tạo thư mục output nếu thiếu; không ghi đè artefact có sẵn trừ khi chọn rõ `--overwrite`.
- Thành công trả exit code 0; lỗi contract/thực thi trả khác 0. Field not_found/rejected là kết quả dữ liệu, không tự động là lỗi tiến trình.
- Khi có unverified, báo rõ trong validation, không mô tả là đã kiểm chứng đầy đủ.
- Nếu lỗi giữa chừng, giữ artefact các bước đã xong để debug; không ghi Final mới như thể pipeline đã hoàn tất.

### 9.3. Mapping với code đang phác thảo

Khi hiện thực adapter M1, cần thống nhất các điểm khác nhau giữa dữ liệu nội bộ và contract:

| Dữ liệu nội bộ | Contract chung |
| --- | --- |
| `RawLine.page_number` | `pages[].page` |
| `RawLine.text` | `SourceLine.text` nếu xuất line nguồn |
| Bbox theo point/pixel và kích thước trang | Bbox chuẩn hóa; thống nhất hệ tọa độ trang sau xử lý xoay trước khi đổi |
| Confidence digital mặc định 1.0 trong bản phác thảo | `ocr_confidence: null` |
| Tên `block_id` nội bộ | JSON `blocks[].id` |
| Reading order bắt đầu từ 0 hoặc toàn tài liệu | Đánh từ 1 theo từng trang ở biên xuất |

`LayoutRegion` có thể là metadata nội bộ, chưa bắt buộc thêm vào contract hay dùng làm bộ lọc. Các script digital/scanned có thể giữ để thử nghiệm nhưng cần xuất cùng DocumentRepresentation.

Những ngưỡng và luật TODO trong code hiện tại vẫn là ghi chú phương án; tài liệu này không coi chúng là thuật toán đã chốt.

## 10. Ranh giới giữa interface và phương án xử lý

| Chốt ở mức interface | Để TBD khi thiết kế phương pháp |
| --- | --- |
| M1 trả text, bbox và block ID theo quy ước chung | Định nghĩa đơn vị gom, cách gom line/block, reading order, phân vùng bố cục |
| M1 có nhánh đầu vào digital/scanned/auto | Tiêu chí auto, fallback, PDF mixed, cấu hình OCR và tổng hợp confidence |
| M2 nhận document + schema, trả ứng viên theo field | Embedding, BM25 đối chứng/dense/hybrid, query, scoring, ngưỡng và top_k phù hợp |
| M3 nhận schema + document + retrieval, trả ứng viên kèm nguồn | Model LLM, prompt, gọi từng field/batch, giới hạn ngữ cảnh |
| M4 nhận schema + document + extraction, trả quyết định/giá trị chuẩn | Luật chuẩn hóa chi tiết, grounding, fuzzy match hay verifier |
| Runner có điểm nối các module và lưu artefact | Điều kiện retry, truy hồi lại, trích xuất lại có mục tiêu, giới hạn số vòng |

Trade-off để lưu ý khi chọn phương án sau: block nhỏ định vị chính xác hơn nhưng dễ thiếu ngữ cảnh; tăng ngữ cảnh có thể tăng recall và chi phí/nhiễu; grounding chặt hơn có thể giảm kết quả sai nhưng tăng số field bị để null. Chưa lựa chọn phương án hoặc ngưỡng nào từ các nhận xét này.

## 11. Kiểm tra contract bằng bộ ví dụ

Trước khi hiện thực thuật toán, có thể kiểm tra các interface bằng fixture/mock:

- Ba field đi xuyên suốt JSON mẫu; signer không có dữ liệu nhưng vẫn có key với null ở Final.
- Các block tham chiếu đều tồn tại; evidence M3 thuộc ứng viên M2 của đúng field.
- M3 giữ nguồn ngày nguyên văn, M4 minh họa giá trị chuẩn `2026-11-05`; không cần chốt thuật toán parse ngày để thống nhất định dạng đích.
- Đổi sang schema có field khác mà không sửa tên field trong interface/code điều phối.
- Input thiếu field, rank trùng, evidence sai, output LLM sai JSON phải bị phân biệt với trường hợp không tìm thấy thông tin.

Các kiểm tra này xác nhận dữ liệu nối được giữa module, chưa xác nhận chất lượng OCR, retrieval, extraction hoặc grounding.
