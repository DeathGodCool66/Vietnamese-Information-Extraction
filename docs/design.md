# Thiết kế framework KIE cho văn bản hành chính tiếng Việt


> Bản thiết kế tham khảo cho giai đoạn 2, gồm kiến trúc, phương pháp dự kiến, hợp đồng dữ liệu và thiết kế dataset.

## 1. Tổng quan hệ thống

Bài toán **F(D, S) → Y** nhận tài liệu hành chính tiếng Việt `D` và Target Schema `S` do người dùng cung cấp, rồi trả dữ liệu có cấu trúc `Y` theo schema. Tập field thay đổi theo yêu cầu trích xuất. Các ví dụ trong tài liệu minh họa hợp đồng dữ liệu.

- **Đầu vào:** PDF digital có lớp văn bản hoặc PDF scanned cần OCR, cùng Target Schema mô tả các field cần trích xuất.
- **Đầu ra:** JSON phẳng `{field_id: value}` với đầy đủ key trong Target Schema. Field không tìm được giá trị hoặc vẫn chưa có giá trị hợp lệ sau giới hạn xử lý được giữ là `null`.

Framework gồm bốn module:

1. **M1 — Document Processing:** trích xuất văn bản, chuẩn hóa dòng nguồn và trả `DocumentRepresentation`.
2. **M2 — Field-guided Retrieval:** tạo retrieval unit từ các dòng nguồn và xếp hạng unit theo từng field. Baseline dùng mỗi dòng làm một unit.
3. **M3 — LLM Extraction.** Dùng ngữ cảnh M2 đã chọn để trích xuất toàn bộ các field trong một lần gọi LLM ở lượt đầu và trả JSON phẳng.
4. **M4 — Validation and Correction.** Kiểm tra cấu trúc, tập key, kiểu và ràng buộc của Target Schema. Yêu cầu M3 trích xuất lại các field cần sửa.

### Luồng dữ liệu

```text
DocumentInput → M1 → DocumentRepresentation
DocumentRepresentation + TargetSchema → M2 → RetrievalResult
Ngữ cảnh từ RetrievalResult + TargetSchema → M3 → ExtractionResult
RetrievalResult + TargetSchema + ExtractionResult → M4 → ValidationResult
ValidationResult → runner → FinalOutput
                    └─ gọi lại M3 cho nhóm field cần sửa
```

Runner điều phối trong cùng tiến trình Python. `RetrievalResult` chứa các unit và danh sách ứng viên theo field. Runner dùng kết quả M2 để chuẩn bị ngữ cảnh cho M3 và chuyển cùng kết quả đó vào M4.

## 2. Quy ước chung

| Thành phần | Quy ước |
| --- | --- |
| JSON | UTF-8, key duy nhất trong mỗi object và số hữu hạn. |
| Tên thuộc tính | Dùng `snake_case` cho các thuộc tính cố định. Key của M3 và đầu ra cuối lấy từ ID trong Target Schema. |
| `document_id` | Chuỗi không rỗng định danh tài liệu, thống nhất giữa M1 và M2. |
| `schema_id` | Chuỗi không rỗng định danh một định nghĩa schema. Cấp ID mới khi đổi tập field, ý nghĩa, kiểu hoặc mô tả. |
| `field_id` | Lấy đúng từ `TargetSchema.fields[].id` và phân biệt hoa/thường. |
| Line/unit ID | Duy nhất trong mapping tương ứng. Key phải trùng thuộc tính `id` của object. |
| Trang | Đánh số từ 1. Trang trống vẫn được tính vào `total_pages`. |
| `bbox` | Thuộc dòng nguồn, theo thứ tự `[xmin, ymin, xmax, ymax]`, chuẩn hóa về `[0, 1]`. Gốc tọa độ ở trên trái, x sang phải, y xuống dưới. |
| `reading_order` | Thứ tự đọc của dòng trong mỗi trang, bắt đầu từ 1. Tra thứ tự qua thuộc tính này thay vì thứ tự key trong dict. |
| `ocr_confidence` | Thuộc dòng nguồn. Giá trị là số hữu hạn trong `[0, 1]` hoặc `null`. PDF digital dùng `null`. |
| Tham chiếu | `unit_id` của ứng viên trỏ vào `RetrievalResult.retrieval_units`. Mỗi `line_id` của unit trỏ vào `DocumentRepresentation.lines`. |
| Giá trị thiếu | Dùng JSON `null`. Một key có giá trị `null` và một key bị thiếu là hai trường hợp khác nhau. |

Runner ghép các artefact thuộc cùng tài liệu, schema và lần xử lý. Khi đổi cách tạo unit, có thể dùng lại biểu diễn tài liệu của M1 và chạy lại M2. Unit ID được tra trong chính kết quả M2 đã tạo ra nó.

## 3. Target Schema

### Hợp đồng

```json
{
  "schema_id": "admin_doc",
  "fields": [
    {
      "id": "document_number",
      "name": "Số ký hiệu",
      "description": "Số và ký hiệu định danh văn bản",
      "type": "string"
    },
    {
      "id": "issue_date",
      "name": "Ngày ban hành",
      "description": "Ngày ban hành của văn bản",
      "type": "string"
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
- `type`: `string` hoặc `number`.

### Kiểu giá trị

| `type` | Giá trị hợp lệ ngoài `null` | Ví dụ |
| --- | --- | --- |
| `string` | Chuỗi không rỗng sau khi bỏ khoảng trắng hai đầu | `"123/QĐ-UBND"`, `"2026-11-05"` |
| `number` | Số hữu hạn theo kiểu JSON number | `123`, `12.5` |

Ngày ban hành (ví dụ `issue_date`) dùng kiểu `string`.

Field nghiệp vụ như nội dung quyết định, trách nhiệm hoặc điều kiện có thể biểu diễn bằng `string`, kể cả khi giá trị cần tổng hợp từ nhiều retrieval unit. Chưa hỗ trợ array/object hoặc nhiều giá trị riêng biệt cho một field. Khi cần, mở rộng contract thay vì nhét JSON con vào một chuỗi.

## 4. M1 — Document Processing

### 4.1. Đầu vào

M1 tiếp nhận PDF digital hoặc PDF scanned. Payload `DocumentInput` gồm đường dẫn đến tệp PDF và mã dùng để nhận diện tệp trong các kết quả trung gian.

```json
{
  "document_id": "doc_0001",
  "source_path": "data/raw/digital_pdf/doc_0001.pdf"
}
```

M1 tự chọn nhánh xử lý dựa trên PDF. Biểu diễn tài liệu tạo ra có thể dùng lại với nhiều Target Schema.

### 4.2. Dòng nguồn

- **SourceLine** là một dòng văn bản sau khi trích xuất hoặc OCR, gồm `id`, `text`, `page`, `bbox`, `reading_order` và `ocr_confidence`.

### 4.3. Phương pháp dự kiến

1. Với PDF digital, dự kiến dùng PyMuPDF để lấy văn bản và tọa độ từ lớp văn bản.
2. Với PDF scanned, kết xuất các trang thành ảnh rồi dùng PaddleOCR để nhận dạng dòng tiếng Việt, vị trí và độ tin cậy.
3. Chuyển kết quả hai nhánh về cùng biểu diễn theo dòng. Chuẩn hóa bbox theo kích thước trang và xác định thứ tự đọc. Quy tắc xử lý khoảng trắng, ranh giới dòng, nhiễu và cấu hình OCR sẽ được xác định khi thử nghiệm.
4. Trả `DocumentRepresentation` để M2 dùng các dòng nguồn khi tạo unit.

### 4.4. Đầu ra: DocumentRepresentation — M1 → M2

`DocumentRepresentation` gồm `document_id`, `total_pages` và `lines`. `lines` là dict ánh xạ `line_id` tới `SourceLine`, với key khớp `id` của object. Tài liệu không có dòng văn bản dùng `"lines": {}`.

```json
{
  "document_id": "doc_0001",
  "total_pages": 1,
  "lines": {
    "p1_l1": {
      "id": "p1_l1",
      "page": 1,
      "text": "Số: 123/QĐ-UBND",
      "bbox": [0.1, 0.12, 0.4, 0.15],
      "reading_order": 1,
      "ocr_confidence": null
    },
    "p1_l2": {
      "id": "p1_l2",
      "page": 1,
      "text": "Hà Nội, ngày 05 tháng 11 năm 2026",
      "bbox": [0.55, 0.12, 0.95, 0.15],
      "reading_order": 2,
      "ocr_confidence": null
    }
  }
}
```

Lỗi mở tài liệu, lỗi OCR hoặc nhánh chưa hỗ trợ được báo riêng. Key trong `lines` khác `id` của object là lỗi contract.

## 5. M2 — Field-guided Retrieval

### Đầu vào và trách nhiệm

**Đầu vào đầy đủ:** DocumentRepresentation + TargetSchema + `top_k` (số nguyên dương từ cấu hình chạy).

### Tạo retrieval unit

M2 tạo các unit từ `document.lines` trước khi đưa văn bản vào mô hình embedding. Ranh giới của unit quyết định nội dung được biểu diễn thành vector, nên cách chia hoặc gom dòng có thể làm thay đổi điểm và thứ hạng dù vẫn dùng cosine similarity.

**Baseline tạm thời dùng mỗi `SourceLine` làm một unit.** Mỗi unit có `id` riêng, `text` lấy từ dòng nguồn và `line_ids` chứa đúng một ID dòng. `line_ids` vẫn là danh sách để thử gom nhiều dòng sau này. Page, bbox và confidence được tra từ dòng nguồn khi cần.

### Phương pháp dự kiến

1. Tạo retrieval unit từ các dòng M1 trả về theo quy tắc trên.
2. Tách từ cho nội dung unit và nội dung mô tả từng field trước khi đưa vào cùng mô hình embedding `bkai-foundation-models/vietnamese-bi-encoder`. [Hướng dẫn của mô hình](https://huggingface.co/bkai-foundation-models/vietnamese-bi-encoder)
3. Tính cosine similarity giữa vector của field và vector của từng unit.
4. Giữ các unit đạt ngưỡng, xếp hạng theo điểm giảm dần và lấy tối đa `top_k` ứng viên cho mỗi field. Cách kết hợp tên và mô tả field thành truy vấn, ngưỡng điểm và giá trị `top_k` sẽ được xác định khi triển khai.

### Đầu ra: RetrievalResult — M2 → M3

`RetrievalResult` chứa `retrieval_units` để tra unit theo ID và `results` để lưu ứng viên theo từng field.

```json
{
  "document_id": "doc_0001",
  "schema_id": "admin_doc",
  "retrieval_units": {
    "ru_0001": {
      "id": "ru_0001",
      "text": "Số: 123/QĐ-UBND",
      "line_ids": ["p1_l1"]
    },
    "ru_0002": {
      "id": "ru_0002",
      "text": "Hà Nội, ngày 05 tháng 11 năm 2026",
      "line_ids": ["p1_l2"]
    }
  },
  "results": [
    {
      "field_id": "document_number",
      "evidence": [
        {"unit_id": "ru_0001", "rank": 1, "score": 0.83}
      ]
    },
    {
      "field_id": "issue_date",
      "evidence": [
        {"unit_id": "ru_0002", "rank": 1, "score": 0.67}
      ]
    },
    {
      "field_id": "signer",
      "evidence": []
    }
  ]
}
```

- Key trong `retrieval_units` khớp `id` của unit. Mọi `unit_id` trong `results` tra được trong mapping này. Các `line_ids` tra trong `document.lines` của M1.
- Mỗi field có 0 đến `top_k` ứng viên; không lặp retrieval unit trong cùng field. Một retrieval unit có thể là ứng viên của nhiều field.
- `rank` bắt đầu từ 1, liên tục, không trùng trong từng field; evidence được sắp theo rank.

- `score` là cosine similarity trong `[-1, 1]`. Các điểm trong ví dụ chỉ minh họa.
- `evidence` lưu danh sách ứng viên truy hồi của field. Nếu không có ứng viên thì danh sách rỗng.
- `schema_id` gắn kết quả với schema đã dùng để truy hồi.

Ví dụ tra nội dung ứng viên đầu tiên và vị trí của các dòng nguồn:

```python
candidate = retrieval.results[0].evidence[0]
unit = retrieval.retrieval_units[candidate.unit_id]
text = unit.text
source_lines = [document.lines[line_id] for line_id in unit.line_ids]
locations = [(line.page, line.bbox) for line in source_lines]
```

## 6. M3 — LLM Extraction

### Đầu vào

- Toàn bộ các field của Target Schema ở lượt đầu. Ở lượt chỉnh sửa, đầu vào gồm các field cần trích xuất lại và phản hồi kiểm tra tương ứng.
- Nội dung các retrieval unit M2 đã chọn cho từng field. Runner tra qua `retrieval.retrieval_units[unit_id].text` theo thứ hạng M2 rồi cấp nội dung cho M3.

### Đầu ra

M3 trả JSON phẳng. Mỗi key là ID của field được yêu cầu. Mỗi value là giá trị ứng viên, hoặc `null` nếu M3 không tìm thấy thông tin trong ngữ cảnh được cấp.

```json
{
  "document_number": "123/QĐ-UBND",
  "issue_date": "2026-11-05",
  "signer": null
}
```

### Phương pháp dự kiến

1. Soạn một prompt gồm tên, mô tả, kiểu dữ liệu của tất cả các field trong lượt và ngữ cảnh M2 đã chọn riêng cho từng field.
2. Gọi LLM một lần cho toàn bộ các field trong prompt. Ở lượt đầu, một phản hồi JSON chứa toàn bộ kết quả theo Target Schema. Mỗi lượt chỉnh sửa gọi lại M3 với tập field cần xử lý và ngữ cảnh ban đầu tương ứng.
3. Dự kiến thử prompt trong Google AI Studio trước khi sử dụng Gemini 3.8 Flash qua Gemini API. [Tài liệu Gemini API](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash)

## 7. M4 — Validation and Correction

### Đầu vào

- `RetrievalResult` từ M2, gồm nội dung các unit và danh sách ứng viên theo từng field.
- Target Schema với tập field cần kiểm tra trong lượt.
- Kết quả trích xuất từ M3.

### Phương pháp dự kiến

| Trường hợp | Cách xử lý |
| --- | --- |
| Phản hồi sai cấu trúc JSON key–value | Yêu cầu M3 trả lại phản hồi đúng cấu trúc. |
| Key ngoài tập field được yêu cầu trong lượt | Loại bỏ key đó. |
| Thiếu key của field được yêu cầu | Đưa field đó và lý do thiếu key vào yêu cầu trích xuất lại. |
| Giá trị sai kiểu hoặc ràng buộc trong schema | Đưa field đó và lý do không hợp lệ vào yêu cầu trích xuất lại. |
| Có key với value `null` | Kiểm tra theo quy ước của schema. Hiện tại `null` biểu diễn thông tin không tìm được. |

M4 kiểm tra phản hồi theo Target Schema. Khi cần trích xuất lại, `RetrievalResult` cung cấp ngữ cảnh ban đầu theo thứ hạng ứng viên của từng field. Runner gom các field cần sửa trong cùng lượt, cấp lại ngữ cảnh tương ứng và gọi M3 một lần. Sau đó, M4 kiểm tra phần kết quả mới và runner giữ các field đã hợp lệ từ các lượt trước. Giới hạn số lượt chỉnh sửa và cách xử lý phản hồi sai cấu trúc sẽ được xác định khi thử nghiệm.

### Đầu ra

M4 trả `ValidationResult` cho runner, gồm kết quả kiểm tra của lượt và thông tin theo từng field.

Kết quả cuối có cùng cấu trúc JSON phẳng với ví dụ ở M3 và có đủ key của Target Schema. Khi hết giới hạn xử lý mà một field vẫn chưa có giá trị hợp lệ, runner trả `null` cho field đó.

## 8. Typed models và interface Python

### 8.1. Data models

Các kiểu dưới đây mô tả hợp đồng dự kiến. `ExtractionResult` là kết quả JSON `{field_id: value}` của M3.

```python
from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, model_validator

NonEmpty: TypeAlias = Annotated[str, Field(min_length=1)]
PositiveInt: TypeAlias = Annotated[int, Field(ge=1)]
BBox: TypeAlias = Annotated[list[float], Field(min_length=4, max_length=4)]
Confidence: TypeAlias = Annotated[float, Field(ge=0.0, le=1.0)]
FieldType: TypeAlias = Literal["string", "number"]
Value: TypeAlias = StrictStr | StrictInt | StrictFloat | None
FinalOutput: TypeAlias = dict[str, Value]
ExtractionResult: TypeAlias = dict[str, Value]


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


class SourceLine(ContractModel):
    id: NonEmpty
    page: PositiveInt
    text: NonEmpty
    bbox: BBox
    reading_order: PositiveInt
    ocr_confidence: Confidence | None


class DocumentRepresentation(ContractModel):
    document_id: NonEmpty
    total_pages: PositiveInt
    lines: dict[NonEmpty, SourceLine]

    @model_validator(mode="after")
    def check_mapping_ids(self) -> "DocumentRepresentation":
        for key, line in self.lines.items():
            if key != line.id:
                raise ValueError(f"Mapping key {key!r} differs from id {line.id!r}")
        return self


class RetrievalUnit(ContractModel):
    id: NonEmpty
    text: NonEmpty
    line_ids: list[NonEmpty] = Field(min_length=1)


class CandidateEvidence(ContractModel):
    unit_id: NonEmpty
    rank: PositiveInt
    score: Annotated[float, Field(ge=-1.0, le=1.0)]


class FieldRetrieval(ContractModel):
    field_id: NonEmpty
    evidence: list[CandidateEvidence]


class RetrievalResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    retrieval_units: dict[NonEmpty, RetrievalUnit]
    results: list[FieldRetrieval]

    @model_validator(mode="after")
    def check_retrieval_units(self) -> "RetrievalResult":
        for key, unit in self.retrieval_units.items():
            if key != unit.id:
                raise ValueError(f"Mapping key {key!r} differs from id {unit.id!r}")
        for result in self.results:
            for candidate in result.evidence:
                if candidate.unit_id not in self.retrieval_units:
                    raise ValueError(f"Unknown retrieval unit id {candidate.unit_id!r}")
        return self


class ValidatedField(ContractModel):
    field_id: NonEmpty
    value: Value
    status: Literal["ok", "invalid", "missing", "unvalidated"]
    messages: list[str]


class ValidationResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    status: Literal["ok", "failed"]
    fields: list[ValidatedField]
```

### 8.2. Ràng buộc tại biên module

| Biên | Kiểm tra |
| --- | --- |
| Input/schema | Tệp PDF truy cập được, các chuỗi định danh, tên và mô tả có nội dung, field ID duy nhất, kiểu là `string` hoặc `number`. |
| M1 | `document_id` khớp đầu vào. Key trong `lines` trùng ID của dòng. Page, bbox và thứ tự đọc hợp lệ. |
| M2 | Kết quả khớp tài liệu và schema. Key trong `retrieval_units` trùng ID của unit. Mỗi `line_id` trỏ về dòng của M1. Ở baseline, mỗi unit lấy nguyên text của một dòng. Mỗi field có một mục với tối đa `top_k` ứng viên, rank liên tục và các `unit_id` hợp lệ, duy nhất trong field. |
| M3 | Một lần gọi LLM cho tất cả các field được yêu cầu trong lượt. Trả một JSON `{field_id: value}` chứa kết quả của các field đó. |
| M4 | Nhận kết quả M2, schema và kết quả M3. Kiểm tra cấu trúc object, tập key, kiểu giá trị và ràng buộc theo các field được yêu cầu trong lượt. |
| Final | Có đúng tập key của Target Schema. Giá trị ngoài `null` thỏa kiểu và ràng buộc đã khai báo. |

Khi đọc JSON, kiểm tra key trùng trong cùng object trước khi chuyển thành dict. Kiểu Pydantic kiểm tra hình dạng dữ liệu. Ràng buộc cần đối chiếu nhiều object được kiểm tra tại biên sử dụng các object đó.

### 8.3. Chữ ký hàm dự kiến

```python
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
    fields: list[FieldSpec],
    context_by_field: dict[str, list[str]],
    *,
    feedback: str | None = None,
) -> ExtractionResult:
    ...


def validate_fields(
    retrieval: RetrievalResult,
    schema: TargetSchema,
    extraction: ExtractionResult,
) -> ValidationResult:
    ...


def run_pipeline(
    source: DocumentInput,
    schema: TargetSchema,
    *,
    top_k: int,
) -> FinalOutput:
    ...
```

Runner dựng `context_by_field` từ `RetrievalResult` bằng cách tra text của từng ứng viên theo thứ hạng. Ở lượt đầu, runner gọi `extract_fields` một lần với toàn bộ `schema.fields`. Hàm này gọi LLM một lần cho toàn bộ danh sách được truyền vào. Khi gọi lại M3, runner truyền tập field cần xử lý cùng ngữ cảnh ban đầu và dùng `feedback` để chuyển yêu cầu sửa cấu trúc hoặc lý do cần trích xuất lại vào prompt.

### 8.4. Mapping JSON và kiểu Python

| Payload | Kiểu Python | Sử dụng |
| --- | --- | --- |
| Target Schema | `TargetSchema`, `FieldSpec` | Runner đọc và cấp cho các bước theo nhu cầu. |
| Input tài liệu | `DocumentInput` | M1 nhận. |
| M1 → M2 | `DocumentRepresentation` | M2 lấy dòng nguồn để tạo unit. |
| `document.lines[line_id]` | `SourceLine` | Tra nội dung và vị trí dòng nguồn. |
| `retrieval.retrieval_units[unit_id]` | `RetrievalUnit` | Tra nội dung unit và các line ID tương ứng. |
| M2 → runner, M4 | `RetrievalResult` | Kết quả truy hồi theo field để chuẩn bị ngữ cảnh trích xuất và dùng lại trong lượt sửa. |
| M3 → M4 | `ExtractionResult` | JSON `{field_id: value}` từ M3. |
| M4 → runner | `ValidationResult` | Kết quả kiểm tra nội bộ theo field. |
| Kết quả cuối | `FinalOutput` | Runner ghi JSON phẳng với các key lấy từ Target Schema. |

Các module gọi nhau qua typed objects trong bộ nhớ. JSON dùng khi đọc đầu vào hoặc lưu artefact. JSON `null` tương ứng Python `None`.

## 9. Tổ chức module và runner

Các module cung cấp hàm xử lý. `src/main.py` điều phối M1 → M2 → M3 → M4, giữ ngữ cảnh ban đầu và gọi lại M3 theo yêu cầu kiểm tra của M4. Mỗi lần kiểm tra lại chỉ cập nhật các field đang được xử lý.

Cấu trúc khung code trong workspace hiện tại:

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

Model, hàm khung, tên thư mục M4 và cấu hình hiện có vẫn theo hợp đồng cũ ở một số chỗ. Các chữ ký trong mục 8 là thiết kế để cập nhật code trong bước hiện thực.

## 10. Thiết kế dataset

### 10.1. Câu hỏi đánh giá

Dataset phục vụ nghiên cứu cách tổ chức và lựa chọn ngữ cảnh cho LLM để tận dụng khả năng xử lý ngữ nghĩa, giảm nội dung không liên quan và hỗ trợ kiểm chứng kết quả trích xuất.

1. **EQ1 — Hiệu quả truy hồi:** Truy hồi ngữ nghĩa theo field có chọn được nội dung chứa bằng chứng liên quan và giảm ngữ cảnh thừa không?
2. **EQ2 — Ảnh hưởng đến trích xuất:** Ngữ cảnh truy hồi ảnh hưởng thế nào đến độ chính xác và hiệu quả xử lý khi so với việc đưa toàn văn bản vào LLM?
3. **EQ3 — Hiệu quả kiểm tra và chỉnh sửa:** M4 có cải thiện mức độ tuân thủ Target Schema, tính hợp lệ và độ chính xác của kết quả không?

### 10.2. Nguồn dữ liệu và phạm vi

Dự kiến thu thập khoảng 50 văn bản hành chính tiếng Việt từ Cổng Thông tin điện tử Chính phủ, tập trung vào quyết định và nghị quyết. Lưu các PDF gốc, gồm cả PDF digital và PDF scanned, cùng metadata như số ký hiệu, loại văn bản, ngày ban hành và đường dẫn nguồn.

### 10.3. Target Schema dùng để đánh giá

Xây dựng tập trường mục tiêu `S` gồm thông tin định danh, hành chính và nội dung nghiệp vụ. Mỗi Target Schema đánh giá lấy một tập con khác nhau của `S`. Nhờ vậy, một tài liệu có thể dùng cho nhiều yêu cầu trích xuất với cùng dữ liệu gán nhãn.

Nhóm cân nhắc các schema gồm 3, 5 và 7 field. Tập field cụ thể và quy mô cuối cùng sẽ được xác định dựa trên khối lượng gán nhãn.

### 10.4. Dữ liệu gán nhãn

- **Extraction label:** Giá trị chuẩn của mỗi field xác định từ tài liệu gốc. Nếu thông tin không có trong tài liệu, gán `null`.
- **Evidence label:** Một hoặc nhiều đoạn nguồn làm căn cứ xác định giá trị, lưu cùng nội dung và vị trí. Tạo nhãn từ tài liệu gốc để có thể dùng lại khi thay đổi cách tạo retrieval unit.

Extraction label dùng để đối chiếu kết quả trích xuất. Evidence label dùng để đánh giá nội dung M2 truy hồi trong thí nghiệm.

> **TODO:** Chốt khối lượng tài liệu và field cần gán nhãn, sau đó tạo hai loại nhãn theo tập `S`.

### 10.5. Tổ chức trường hợp đánh giá

Một **Evaluation Case** là một cặp `(Document, Target Schema)`, gồm tham chiếu tới tài liệu, schema và dữ liệu gán nhãn. Mỗi case được đánh giá trên các field của schema tương ứng.

- **Pilot Set:** Dự kiến 10 tài liệu để chạy thử, phân tích lỗi và chọn cấu hình.
- **Test Set:** Dự kiến 40 tài liệu để đánh giá cấu hình đã chọn.

Chia theo tài liệu để mọi case của cùng một tài liệu thuộc cùng một tập.

> **TODO:** Chốt cột của `evaluation_cases.csv`. Bản nháp đề xuất ID của case, tài liệu và schema, cùng tham chiếu extraction label và evidence label.

## 11. Các quyết định thiết kế

| Đã chốt cho thiết kế hiện tại | Còn để mở |
| --- | --- |
| M1 nhận PDF qua `DocumentInput` gồm `source_path` và `document_id`. M1 trả các dòng nguồn cùng vị trí, thứ tự đọc và độ tin cậy OCR nếu có. | Quy tắc làm sạch, xác định ranh giới và thứ tự dòng, cấu hình OCR. |
| M2 tạo unit từ các dòng M1, dùng embedding tiếng Việt, cosine similarity và chọn tối đa `top_k` theo field. Baseline tạo một unit cho mỗi dòng. | Cách gom nhiều dòng sau baseline, cách tạo truy vấn, ngưỡng điểm và giá trị `top_k`. |
| M3 gọi LLM một lần cho tất cả các field trong lượt và trả JSON phẳng. | Cấu trúc prompt và ngân sách ngữ cảnh. |
| M4 kiểm tra phản hồi theo Target Schema. Runner yêu cầu M3 sửa các field cần xử lý và trả JSON phẳng. | Giới hạn số lượt chỉnh sửa và cách xử lý phản hồi sai cấu trúc. |

## 12. Kiểm tra contract bằng bộ ví dụ

- Với baseline, mỗi dòng trong ví dụ M1 tương ứng một unit do M2 tạo với cùng text. Các `line_ids` của M2 tra được trong `DocumentRepresentation.lines` của M1.
- Mọi `unit_id` của ứng viên M2 tra được trong `RetrievalResult.retrieval_units`. Runner lấy nội dung từ mapping này để cấp cho M3. Trường người ký có danh sách ứng viên rỗng.
- Lượt đầu của M3 dùng một lần gọi LLM cho cả ba field và trả `issue_date` dưới dạng chuỗi. Nếu có nhiều field bị thiếu hoặc sai kiểu, runner gom chúng vào cùng một lượt gọi lại. `"signer": null` vẫn là một key có mặt.
- Thử schema có tập field khác để kiểm tra runner lấy key từ schema.
