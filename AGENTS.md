## Bảo toàn dữ liệu thực nghiệm S5

Mốc `test-s5-v1` dùng kết quả đã tổng hợp sau khi xử lý C015, với mã nguồn và notebook tại `e8f7b5e`. C015 của Block Qwen3 RRF có 1.728 token đầu vào và 1.814 token tổng cộng trong lần gọi thành công. Giữ nguyên nhật ký thô, kể cả các giá trị null ban đầu.

- Trước và sau mỗi lần sửa mã nguồn, notebook, biểu đồ hoặc báo cáo liên quan đến S5, chạy `python -B verification/verify_integrity.py` từ thư mục gốc kho mã nguồn. Nếu kiểm tra thất bại, báo rõ tệp khác biệt hoặc tệp không kiểm tra được. Dừng các thao tác phụ thuộc vào dữ liệu đó, không tự khôi phục hoặc cập nhật mã băm để bỏ qua sai lệch.
- Chỉ đọc bộ dữ liệu `../dataset/main/` và kết quả gốc trong `out/test_s5/`, gồm các tệp đầu vào, JSON của từng mô-đun, kết quả cuối, cấu hình và nhật ký. Không sửa, xóa, di chuyển hoặc ghi đè các tệp này. Không chạy lại thực nghiệm, gọi API hoặc chạy toàn bộ notebook nếu người dùng chưa yêu cầu rõ.
- Chỉ tổng hợp lại CSV và bảng tóm tắt khi người dùng đã duyệt việc thay đổi cách đánh giá. Lệnh `--analyze-only` vẫn ghi tệp. Xuất kết quả mới và biểu đồ tạo lại từ dữ liệu đã xác minh ra thư mục riêng ngoài mốc đã bảo vệ. Không ghi đè bản gốc, kể cả khi chạy ô vẽ biểu đồ trong notebook.
- Khi chỉnh báo cáo, đối chiếu số liệu với nguồn đã xác minh. Không tự đổi số liệu. Nếu phát hiện bất thường, báo lại trước khi sửa.
- Giữ nguyên bản sao `../experiment-backups/test-s5-v1/` và mốc `verification/test_s5.sha256`. Nếu người dùng yêu cầu một mốc mới, tạo phiên bản riêng. Không đưa dữ liệu thô hoặc bản sao lên Git. Kiểm tra bản sao bằng `python -B verification/verify_integrity.py --backup ../experiment-backups/test-s5-v1`.
