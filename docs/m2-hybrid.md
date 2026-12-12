# M2 của pipeline hybrid

M2 nhận các dòng đã xử lý từ M1 và schema cần trích xuất. Nó gom dòng thành khối theo bố cục, rồi chọn các khối làm bằng chứng cho từng field. Với các field thông thường, điểm kết hợp **cosine, BM25 và quy tắc vị trí/mẫu văn bản**. Với `article_count`, M2 quét các khối chứa tiêu đề Điều và giữ thêm các mốc ranh giới liên quan.

[Điểm vào của hybrid](../pipeline/hybrid.py) · [Gom dòng](../src/modules/m2_semantic_retriever/block_aggregator.py) · [Tính điểm và chọn evidence](../src/modules/m2_semantic_retriever/retriever.py)

## 1. Nhận tài liệu M1 và schema

- `DocumentRepresentation` chứa `document_id`, `total_pages` và các dòng `SourceLine`. Khi gom khối, M2 dùng ID dòng, số trang, văn bản, `reading_order` và tọa độ `bbox = [x_min, y_min, x_max, y_max]` đã chuẩn hóa theo trang.
- `TargetSchema` chứa `schema_id` và danh sách field. Mỗi field có `id`, `name`, `description` và `type`.
- `pipeline/hybrid.py` gọi `retrieve_fields` với ba hàm cụ thể là `build_retrieval_units`, `make_hybrid_scorer` và `select_hybrid_top_k`. Runner dùng `top_k = 5`. Thứ tự xử lý field theo danh sách trong schema.

[Kiểu dữ liệu](../src/contract/models.py) · [Runner](../src/main.py)

## 2. Gom các dòng thành khối theo bố cục

`aggregate_lines_to_units` gom dòng theo trang, bỏ dòng chỉ có khoảng trắng và xử lý các trang từ đầu đến cuối. Trong từng trang, nó sắp dòng theo `(reading_order, y_min, x_min)`, rồi đi qua lần lượt từng dòng.

### 2.1. Xác định cột và vùng của dòng

| Phân loại | Điều kiện trong code |
| --- | --- |
| Rộng hoặc giữa trang | Rộng từ `0.55` chiều ngang trang trở lên, hoặc rơi vào trường hợp mặc định. |
| Cột trái | Với dòng hẹp hơn `0.55`, mép phải `x_max ≤ 0.52` và tâm ngang `center_x < 0.38`. |
| Cột phải | Với dòng hẹp hơn `0.55`, mép trái `x_min ≥ 0.40` và tâm ngang `center_x ≥ 0.58`. |
| Luồng thân bài | Các dòng thuộc thân bài được đưa về chung vùng `BODY_FLOW`, trừ dòng có dấu hiệu chữ ký ở cột phải. |
| Vùng cuối trang văn bản | Dòng cột phải giữ cột phải. Dòng còn lại có `x_min ≤ 0.25` và `x_max ≤ 0.72` được xếp bên trái. |

Trang 1 khởi đầu ở vùng đầu văn bản. Các dấu hiệu như `Căn cứ`, `Theo đề nghị`, `Điều 1`, `I.`, `1.` hoặc tên cơ quan có thẩm quyền sau tiêu đề có thể bật vùng thân bài. Các trang sau khởi đầu ở thân bài. Khi gặp `Nơi nhận:` hoặc dòng chữ ký bên phải trong thân bài, code bật vùng cuối. Tiêu đề tên loại như `QUYẾT ĐỊNH` được xử lý như dòng giữa ở vùng đầu.

### 2.2. Quyết định nối dòng vào khối nào

1. **Bắt đầu khối mới tại mốc cấu trúc.** Các mẫu gồm tên loại văn bản, `V/v`, Phần/Chương/Mục/Tiểu mục, tiêu đề Điều, một số mục đánh số, `Nơi nhận:`, `Kính gửi:` và `Theo đề nghị của...`.
2. **Tìm khối để nối.** Với các dòng còn lại, xét tối đa ba khối gần nhất đã tạo trên trang, từ khối mới nhất trở về trước. Chỉ xét khối cùng cột hiệu dụng. Một khối vì thế có thể chứa các dòng cùng cột mà giữa chúng có dòng thuộc cột khác trong thứ tự đọc.
3. **Giữ tiêu đề và thân bài có ranh giới rõ.** Một dòng bị tách khỏi khối tên loại văn bản nếu khoảng cách dọc vượt `1.8 × chiều cao dòng hiện tại`, hoặc dòng đó mở đầu bằng tên cơ quan có thẩm quyền hay mốc như `Căn cứ`, `Điều ...`, `Kính gửi`. Các dòng `QUYẾT ĐỊNH:`, `NGHỊ QUYẾT:` và `CHỈ THỊ:` cũng kết thúc khối của chúng.
4. **Kiểm tra hình học.** Đặt `delta_y = y_min(dòng mới) - y_max(dòng cuối khối)`. Chiều cao mỗi dòng dùng sàn `0.012`. Code chấp nhận chồng nhẹ đến `delta_y = -0.008`. Với đầu văn bản cột trái/phải, khoảng cách tối đa là `2.5 × max(chiều cao hai dòng)`. Ở các vùng ngoài thân bài còn lại, hệ số là `1.8`.
5. **Trong thân bài, kiểm tra dấu hiệu ngắt đoạn.** Ngắt khi khoảng cách vượt `1.65 × max(chiều cao hai dòng)`. Code cũng kiểm tra tiêu đề ngắn, dòng cơ quan viết hoa, dấu câu và thụt lề. Ngưỡng thụt lề là `0.022` so với lề trái thân bài, ước lượng từ mép trái nhỏ nhất của các dòng rộng, mặc định `0.14`. Khi dòng trước có dấu hiệu kết câu và dòng sau thụt lề, code vẫn có thể nối mục con, lời dẫn ngắn hoặc chuỗi `Căn cứ` nếu khối hiện tại dưới `180` từ. Mốc `180` chỉ áp dụng trong quyết định đó.
6. **Nối qua khoảng trống chữ ký.** Nếu cả hai dòng thuộc cột phải, khối trước có dấu hiệu chức vụ hoặc chữ ký và `0 ≤ delta_y ≤ 0.22`, code có thể nối dòng mới vào khối đó. Quy tắc này giúp giữ chức vụ và tên người ký trong cùng khối khi giữa hai dòng có khoảng trống.
7. **Tạo khối mới nếu chưa nối được.** Việc gom bắt đầu lại ở mỗi trang.

### 2.3. Tạo retrieval unit

Mỗi khối trở thành một `RetrievalUnit`. ID có dạng `p{trang}_b{số khối trên trang}`. Nội dung là các dòng đã cắt khoảng trắng ở hai đầu và nối bằng xuống dòng. `line_ids` giữ ID gốc từ M1. `reading_order` là số thứ tự của khối trong toàn tài liệu, bắt đầu từ 1.

Ví dụ, ở ca C048, `p1_b2` gom ba dòng `p1_l6`, `p1_l8` và `p1_l11` vào cùng khối chứa quốc hiệu, tiêu ngữ và dòng `Hà Nội, ngày 04 tháng 10 năm 2026`.

[Quy tắc gom khối](../src/modules/m2_semantic_retriever/block_aggregator.py)

## 3. Xác định vị trí của mỗi khối

`_locate_units` tra `line_ids` về các dòng M1 để lấy số trang và hình chữ nhật bao quanh khối. Số trang lấy từ dòng nguồn đầu tiên. Bbox lấy `min(x_min)`, `min(y_min)`, `max(x_max)` và `max(y_max)` của các dòng nguồn, làm tròn bốn chữ số thập phân. Tâm ngang dùng công thức `center_x = (x_min + x_max) / 2`. Nếu thiếu dòng nguồn để tra, hàm dùng trang 1 và bbox phủ trang.

Đây là dữ liệu nội bộ dùng khi tính điểm và nhận diện mốc. `RetrievalUnit` trong output vẫn giữ `line_ids` để truy về thông tin vị trí.

## 4. Tính điểm nền cho từng field và từng khối

### 4.1. Cosine đo tương đồng ngữ nghĩa

M2 tạo query `{field.name}: {field.description}`. Query và văn bản khối được gộp khoảng trắng và tách từ bằng `PyVi ViTokenizer`. Bi-encoder `bkai-foundation-models/vietnamese-bi-encoder` tạo embedding riêng cho field và khối. Các vector được chuẩn hóa rồi tính cosine giữa mọi field và khối của PDF. Cosine âm được đưa về 0 khi phối hợp điểm.

### 4.2. BM25 đo khớp từ khóa trong PDF hiện tại

M2 lập chỉ mục `BM25Okapi` trên các khối của PDF. Khi tạo token, code tách từ tiếng Việt, chuyển chữ thường, giữ chữ/số/dấu gạch dưới theo regex, bỏ token một ký tự và các từ dừng như `của`, `và`, `trong`. Khối không còn token dùng token giữ chỗ `_empty_`.

Query dùng `{field.name} {field.description}`. Khi gặp cụm như `không phải`, `không bao gồm`, `trừ trường hợp` hoặc `không tính`, code bỏ phần từ cụm đó đến hết query để các từ trong phần loại trừ không tạo điểm khớp. Với từng field, điểm BM25 thô của mỗi khối được chia cho điểm BM25 lớn nhất của field trên PDF. Nếu điểm lớn nhất không vượt `1e-6`, thành phần BM25 được đặt bằng 0.

### 4.3. Cộng điểm thưởng hoặc trừ điểm theo vị trí và mẫu

Code tìm từ khóa trong `field.id + field.name + field.description` để nhận diện loại field. Bảng dưới theo thứ tự các nhánh trong code. Khi một nhánh trả điểm, điểm đó là toàn bộ thành phần `prior` cho cặp field–khối.

| Loại field hoặc khối | Điểm `prior` |
| --- | --- |
| Nơi nhận | Khối mở đầu `Nơi nhận:` bị trừ `0.35` khi field hỏi thông tin khác. Khi field hỏi nơi nhận hoặc kính gửi, khối `Nơi nhận:` được `+0.55` và khối khác nhận `-0.10`. |
| Dẫn chiếu | Trang 1, `y_min ≤ 0.16`, `center_x < 0.50` nhận `-0.30` vì đây là vùng có thể chứa số hiệu của chính văn bản. Sau điều kiện đó, khối khớp mẫu số hiệu dẫn chiếu nhận `+0.48`, cộng `0.12` ở trang 1 hoặc `0.06` ở trang 2. Khối bắt đầu `Căn cứ`, `Về việc` hoặc `V/v` trên trang 1 nhận `+0.15` nếu chưa khớp mẫu số hiệu. Mặc định `-0.05`. |
| Cơ quan ban hành hoặc số hiệu | Trang 1, `y_min ≤ 0.24`, `center_x < 0.50` nhận `+0.45`. Điểm là `+0.55` nếu field hỏi số và khối có nhãn `Số:`. Ngoài vùng nhận `-0.10`. |
| Địa danh hoặc ngày ban hành | Trang 1, `y_min ≤ 0.25`, `x_min ≥ 0.38`, `center_x ≥ 0.52` nhận `+0.40`, hoặc `+0.65` nếu khớp mẫu `ngày … tháng … năm …`. Ngoài vùng nhận `-0.10`. |
| Tên loại văn bản hoặc trích yếu | `+0.55` nếu ở trang 1, `0.12 ≤ y_min ≤ 0.34` và dòng đầu khớp một trong các tên loại được liệt kê trong code, như `QUYẾT ĐỊNH` hoặc `NGHỊ QUYẾT`. Mặc định `-0.05`. |
| Căn cứ pháp lý | `+0.50` cho khối mở đầu bằng `Căn cứ`, `Theo đề nghị` hoặc `Xét đề nghị`. Mặc định `-0.05`. |
| Người ký, chữ ký hoặc chức vụ | Khối có `x_min ≥ 0.38`, `center_x ≥ 0.52` và khớp dấu hiệu như `TM.`, `KT.`, `CHỦ TỊCH` hoặc `THỨ TRƯỞNG` nhận `+0.65` ở trang cuối, `+0.50` ở các trang khác. Mặc định `-0.10`. |
| Nội dung Điều 1 hoặc hiệu lực | `+0.30` nếu field hỏi nội dung Điều 1 và khối bắt đầu bằng `Điều 1` hoặc `1. Phạm vi...`. `+0.35` nếu field hỏi hiệu lực và khối chứa `hiệu lực`. Nếu chưa có quy tắc nào trả điểm thì dùng `0.00`. |

### 4.4. Gộp ba thành phần

```text
điểm nền = clip(0.65 × max(0, cosine) + 0.35 × BM25_đã_chuẩn_hóa + prior, 0, 1)
```

`clip(..., 0, 1)` giới hạn kết quả trong đoạn từ 0 đến 1. Ví dụ, cosine `0.40`, BM25 chuẩn hóa `0.60` và `prior = +0.40` cho điểm nền `0.87`. Đây là điểm xếp hạng. Ma trận cosine được tính khi có yêu cầu chấm điểm đầu tiên. Điểm hybrid sau khi tính được giữ theo từng field trong lượt chạy.

[Scorer hybrid](../src/modules/m2_semantic_retriever/retriever.py)

## 5. Lan điểm từ khối mốc sang khối liên quan

Sau khi có điểm nền của mọi khối cho một field, M2 có thể nâng điểm một số khối phía sau theo thứ tự đọc.

- **Từ tiêu đề Điều, Chương hoặc Mục.** Khối mốc dài tối đa `25` từ và có điểm nền ít nhất `80%` điểm nền lớn nhất của field. Code xét tối đa bảy khối phía sau. Điểm truyền lần lượt bằng `92%`, `90%`, `88%`, `86%`, `84%`, `82%` và `80%` điểm nền của khối mốc. Dừng khi gặp khối mở Điều/Chương mới, khối `Nơi nhận:`, hoặc khối ngắn có dấu hiệu chữ ký.
- **Từ chức vụ đến tên người ký.** Khi field thuộc nhóm người ký, một khối chữ ký bên phải có điểm nền ít nhất `75%` mức cao nhất có thể truyền `95%` điểm nền sang tối đa hai khối liền sau trên cùng trang. Khối nhận cần nằm bên phải với `x_min ≥ 0.40`, `center_x ≥ 0.52` và dài tối đa `8` từ.
- **Giữ điểm lớn nhất.** Điểm cuối của khối giữ giá trị lớn nhất giữa điểm của chính nó và các điểm truyền đến. Điều kiện chọn và điểm truyền của khối mốc đều dựa vào điểm nền.

## 6. Chọn evidence cho từng field

### 6.1. Field thông thường dùng ngưỡng điểm và top‑5

M2 giữ các khối có điểm cuối từ `0.20` trở lên theo cấu hình mặc định. Nó xếp điểm giảm dần, dùng thứ tự khối trong tài liệu để xử lý đồng điểm và lấy tối đa năm khối. Một field có thể nhận từ không đến năm khối tùy số ứng viên vượt ngưỡng.

### 6.2. Field đếm Điều dùng quy tắc riêng

`select_hybrid_top_k` chọn nhánh này khi ID là `article_count` hoặc ID/tên khớp từ khóa như `số Điều` hay `số lượng Điều`.

1. Quét tất cả các khối. Khối được giữ nếu có dòng mở đầu bằng `Điều` hoặc `ĐIỀU`, sau đó là số và dấu chấm, dấu hai chấm hoặc khoảng trắng. Điểm quy ước của khối là `1.0`.
2. Nếu có ít nhất một khối được giữ, xác định khối Điều đầu tiên và cuối cùng. Trong khoảng giữa hai khối đó, bổ sung các khối có dòng mở đầu bằng `QUY CHẾ`, `QUY ĐỊNH`, `PHỤ LỤC` hoặc `DANH MỤC`. Khối chữ ký nằm bên phải và khớp mẫu chức vụ cũng có thể được bổ sung. Mỗi khối mốc có điểm quy ước `0.9`.
3. Trả các khối theo thứ tự đọc với số lượng do quy tắc trên xác định. Nếu bước quét không thấy khối Điều nào, danh sách evidence rỗng.

Các mốc chữ ký và phụ lục giúp M3 nhận biết ranh giới khi đếm. Regex đánh dấu ứng viên, nên một dòng bắt đầu `Điều 2 Thông tư...` cũng có thể được giữ. Giá trị `article_count` được trích xuất ở M3.

Ví dụ C048 có ba ứng viên đếm là `p1_b8`, `p2_b2` và `p2_b3`, tương ứng Điều 1, 2 và 3. Cùng tài liệu đó, `issue_date` nhận hai ứng viên `p1_b2` điểm `0.7287` và `p2_b2` điểm `0.3763`. Khối `p2_b2` xuất hiện ở hai field với điểm khác nhau vì mỗi field dùng quy tắc chọn riêng.

## 7. Đóng gói đầu ra để M3 sử dụng

`RetrievalResult` gồm `document_id`, `schema_id`, bảng tra `retrieval_units` và danh sách `results` theo thứ tự field trong schema. Mỗi field có danh sách `evidence`. Mỗi ứng viên chứa `unit_id`, `rank` tính từ 1 và `score` làm tròn đến bốn chữ số thập phân sau khi chọn.

Khi ghi `m2.json`, runner thêm `field_spec` vào từng field và `unit_text` vào từng ứng viên để đọc dễ hơn. Khi dựng prompt, M3 lấy hợp các khối đã chọn, gộp các khối trùng ID và sắp theo `reading_order`. Do đó, một khối được chọn cho nhiều field xuất hiện một lần trong context chung.

[Kiểu đầu ra](../src/contract/models.py) · [Xuất m2.json](../src/main.py) · [Dựng context M3](../src/modules/m3_llm_extractor/prompt_builder.py)
