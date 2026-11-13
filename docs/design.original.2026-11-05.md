# Mô tả dữ liệu đầu vào đâu ra
```json
{
    "schema_id": "admin_doc",
    "fields":
    [
        {
            "id": "document_number",
            "name": "Số ký hiệu",
            "description": "Số và ký hiệu định danh văn bản",
            "type": "string",
        },
        {
            "id": ...,
            "name": ...,
            "description": ...,
            "type": ...,
        },
        ...
    ]
}


```

- id: id của một field
- name: tên gọi của field đó (theo ngôn ngữ con người)
- description: mô tả field
- type: kiểu dữ liệu

---

## M1 - M2
```json

{
    "document_id": "doc_0001",
    "total_pages": 3,
    "pages": [
        {
            "page": 1,
            "blocks": [
            {
                "id": "p1_b1",
                "text": "ỦY BAN NHÂN DÂN ...",
                "bbox": [0.10, 0.04, 0.50, 0.08],
                "reading_order": 1,
                "ocr_confidence": 0.1
            },
            {
                "id": "p1_b2",
                "text": "Số: 123/QĐ-UBND",
                "bbox": [0.10, 0.12, 0.40, 0.15],
                "reading_order": 2,
                "ocr_confidence": 0.2
            },
            ...
            ]
        },

        {
            "page": 2,
            "blocks": [
            {
                "id": "p2_b1",
                "text": "...",
                "bbox": ...,
                "reading_order": 1,
                "ocr_confidence": 0.5
            },
            {
                "id": "p2_b2",
                "text": "...",
                "bbox": ...,
                "reading_order": 2,
                "ocr_confidence": 0.9
            },
            ...
            ]
        },
        ...
        
    ]
}

```
- document_id: id của file doc
- total_pages: tổng số trang
- pages: danh sách các trang ocr
- page: số trang
- blocks: danh sách các block ocr
    - id: id của từng block ocr
    - text: nội dung trong block
    - bbox: boundingbox của block
    - reading order: thứ tự đọc của ocr
    - ocr_confidence: confidence của ocr
---
## M2 - M3

```json

{
    "document_id": "doc_0001",
    "results": [

        {
            "field_id": "document_number",
            "evidence": [
                {
                "block_id": "p1_b2",
                "rank": 1,
                "score": 0.95
                },
                {
                "block_id": "p2_b2",
                "rank": 1,
                "score": 0.95
                },
                ...
            ]
        },

        {
            "field_id": "issue_date",
            "evidence": [
                {
                "block_id": "p1_b4",
                "rank": 1,
                "score": 0.95
                },
                {
                "block_id": "p1_b10",
                "rank": 2,
                "score": 0.95
                },
                ...
            ]
        },

        ...
    ]
}

```
---
## M3 - M4

```json

{
  "document_id": "doc_0001",
  "fields": [
    {
      "field_id": "document_number",
      "value": "123/QĐ-UBND",
      "evidence_ids": ["p1_b2"]
    },
    {
      "field_id": "issue_date",
      "value": null,
      "evidence_ids": []
    },
    ...
  ]
}

```

---
## Final
```json

{
  "document_number": "123/QĐ-UBND",
  "issue_date": null,
  "signer": null
}

```

# Phương pháp cho từng module

## M1 - trích xuất văn bản từ pdf
- Nhánh 1: xử lý pdf digital
    - pymupdf

- Nhánh 2: xử lý pdf scanned
    - paddleocr

### 1. Gom block thế nào? định nghĩa một block để gom

Xử lý theo trường hợp:

- từ khóa: điều, khoản, quyết định, nơi nhận, nơi gửi, theo đề nghị của, 
- 