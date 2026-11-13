Dựa trên bản `design.md` và phần đánh giá trước đó, mình tổng hợp các việc cần sửa theo thứ tự ưu tiên. Mục tiêu là hoàn thiện Data Contract trước khi chuyển sang thiết kế thuật toán chi tiết cho từng module.

## Checklist chỉnh sửa `design.md`

Tiến độ chỉnh sửa

0/18

1\. Target Schema

Bỏ thuộc tính \`required\` vì mọi field trong schema đều được yêu cầu trích xuất.

Quy định tập giá trị hỗ trợ cho \`type\` (ban đầu: string, date, number).

Quy định mọi field phải xuất hiện trong final output; không tìm thấy giá trị thì trả \`null\`.

2\. M1 → M2: Document Representation

Định nghĩa rõ \`line\` và \`block\`; cân nhắc lưu line gốc và block được gom từ các line.

Quy định \`bbox\` theo [xmin, ymin, xmax, ymax], chuẩn hóa 0–1, gốc ở góc trên trái.

Quy định \`reading_order\` tăng dần và đánh số lại trên mỗi trang.

Quy định \`ocr_confidence\`: nullable đối với text digital; định nghĩa cách tổng hợp nếu dùng confidence cấp block.

Đảm bảo \`block_id\` duy nhất trong document và có thể truy ngược về line gốc.

3\. M2 → M3: Retrieval Result

Sửa \`rank\` thành 1, 2, 3... theo từng field, không để nhiều evidence cùng rank 1.

Định nghĩa \`score\` là retrieval score, không mặc định là xác suất hoặc confidence.

Nêu rõ evidence của M2 là candidate evidence, chưa phải bằng chứng đã xác thực.

4\. M3 → M4: Extraction Result

Chốt module chịu trách nhiệm chuẩn hóa giá trị: M3 hay M4.

Cân nhắc tách \`raw_value\` và \`value\` để hỗ trợ kiểm tra grounding.

Quy định \`evidence_ids\` tham chiếu đến block hợp lệ và cho phép rỗng khi chưa tìm được giá trị.

5\. Final Output và dependencies

Quy định final output chỉ chứa các field trong Target Schema, đúng kiểu dữ liệu hoặc \`null\`.

Bổ sung input đầy đủ của M2: Document Representation + Target Schema.

Bổ sung input đầy đủ của M3: Retrieval Result + Document Representation + Target Schema.

Bổ sung input đầy đủ của M4: Extraction Result + Target Schema + Document Representation.

&#x20;Sao chép checklist

## Thứ tự thực hiện mình đề xuất

Ưu tiên 1 — Hoàn thiện hợp đồng dữ liệu. Sửa Target Schema, quy ước định danh, bbox, reading order, null và input dependencies. Đây chủ yếu là công việc đặc tả, chưa cần chạy thử thuật toán.

Ưu tiên 2 — Chốt các quyết định thiết kế ảnh hưởng đến contract. Đặc biệt là cách biểu diễn line/block, cách giữ thông tin OCR gốc và module chịu trách nhiệm chuẩn hóa giá trị.

Ưu tiên 3 — Kiểm tra tính nhất quán end-to-end. Lấy một tài liệu giả định, một schema gồm 3–5 field, rồi viết các JSON mẫu hợp lệ qua M1 → M2 → M3 → M4. Đảm bảo mọi `field_id`, `block_id` và `evidence_ids` tham chiếu nhất quán.

Sau khi hoàn thành ba bước này, bạn có thể coi thiết kế dữ liệu phiên bản đầu tiên (v1) đã đủ để bắt đầu thiết kế chi tiết và hiện thực các module. Không cần mở rộng thêm metadata khi chưa có nhu cầu cụ thể.