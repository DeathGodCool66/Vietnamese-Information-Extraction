"""
src/m1_document_processing/block_aggregator.py
[PHỤ TRÁCH: NGƯỜI 1] - Tầng 2 của Module 1 (Dùng chung cho cả PDF Điện tử & PDF Scan):
Gom các dòng văn bản rời rạc (RawLine) thành các khối không gian (SpatialBlock)
theo cấu trúc Điều/Khoản/Đoạn văn và gán nhãn phân vùng bố cục (LayoutRegion)
dựa trên Base Logic của Nghị định 30/2020/NĐ-CP.
"""

from typing import List
import re

from src.schemas import LayoutRegion, SpatialBlock
from src.m1_document_processing.pdf_extractor import RawLine


# 1. Mẫu từ khóa bắt đầu một đơn vị cấu trúc mới (bắt buộc ngắt sang SpatialBlock mới)
NEW_BLOCK_TRIGGER_PATTERNS = [
    # TODO: Khai báo các regex nhận diện điểm ngắt khối:
    # - Lệnh ban hành: QUYẾT ĐỊNH:, NGHỊ QUYẾT:
    # - Điều khoản / Mục: Điều 1., I., 1.
    # - Dẫn nhập / Nơi nhận: Căn cứ, Theo đề nghị của, Xét đề nghị của, Kính gửi:, Nơi nhận:
]

# 2. Mẫu nhận diện Tên loại văn bản đứng độc lập tại Ô 5a (Nghị định 30)
DOC_TYPE_TITLE_PATTERNS = [
    # TODO: Khai báo các tên loại văn bản hành chính chuẩn (QUYẾT ĐỊNH, NGHỊ QUYẾT, CÔNG VĂN, THÔNG BÁO...)
]

# 3. Mẫu nhận diện Quyền hạn và Chức vụ người ký tại Ô 7a (Nghị định 30)
SIGNATORY_KEYWORDS = [
    # TODO: Khai báo các từ khóa thẩm quyền ký (TM., KT., TL., TUQ., Q.) và chức danh lãnh đạo
    # (CHỦ TỊCH, PHÓ CHỦ TỊCH, THỦ TƯỚNG, BỘ TRƯỞNG, GIÁM ĐỐC, HIỆU TRƯỞNG...)
]


def _get_column_zone(bbox: List[float], page_width: float) -> str:
    """
    Xác định làn cột ngang của một dòng hoặc một khối trên trang giấy A4.

    Args:
        bbox: Tọa độ [x_min, y_min, x_max, y_max].
        page_width: Chiều rộng của trang giấy.

    Returns:
        Một trong 3 nhãn chuỗi:
        - "LEFT": Nằm hoàn toàn ở nửa bên trái (Cơ quan ban hành, Số hiệu, Nơi nhận).
        - "RIGHT": Nằm hoàn toàn ở nửa bên phải (Quốc hiệu, Ngày tháng, Chữ ký).
        - "FULL_OR_CENTER": Trải rộng toàn trang hoặc canh giữa (Tiêu đề, Thân văn bản).

    YÊU CẦU XỬ LÝ (TODO):
        1. Tính độ rộng dòng width = x_max - x_min và hoành độ tâm center_x = (x_min + x_max) / 2.
        2. Nếu width >= 55% page_width -> trả về "FULL_OR_CENTER".
        3. Nếu nằm lệch hẳn về bên trái (x_max <= 52% page_width và center_x < 38% page_width) -> trả về "LEFT".
        4. Nếu nằm lệch hẳn về bên phải (x_min >= 38% page_width và center_x > 52% page_width) -> trả về "RIGHT".
        5. Mặc định trả về "FULL_OR_CENTER".
    """
    pass


def _starts_new_structural_unit(text: str) -> bool:
    """
    Kiểm tra xem dòng văn bản có bắt đầu một Điều/Khoản/Mục mới cần tách block riêng không.

    YÊU CẦU XỬ LÝ (TODO):
        Duyệt qua NEW_BLOCK_TRIGGER_PATTERNS, dùng re.search kiểm tra chuỗi đã strip().
        Trả về True nếu khớp bất kỳ mẫu nào, ngược lại trả về False.
    """
    pass


def _is_doc_type_heading(text: str) -> bool:
    """
    Kiểm tra xem dòng có phải là Tên loại văn bản đứng riêng (Ô 5a) không.

    YÊU CẦU XỬ LÝ (TODO):
        Chuẩn hóa chuỗi (.strip().upper()) và dùng re.fullmatch đối chiếu với DOC_TYPE_TITLE_PATTERNS.
    """
    pass


def _merge_lines_into_raw_groups(lines: List[RawLine]) -> List[List[RawLine]]:
    """
    Gom danh sách các dòng rời rạc (RawLine) thành các nhóm dòng (mỗi nhóm ứng với 1 SpatialBlock).

    Args:
        lines: Danh sách RawLine của toàn bộ tài liệu.

    Returns:
        Danh sách các nhóm dòng (List[List[RawLine]]).

    YÊU CẦU XỬ LÝ (TODO):
        1. Nhóm các dòng theo từng trang (page_number) để không bao giờ gộp nhầm dòng khác trang.
        2. Trên mỗi trang, sắp xếp các dòng theo thứ tự từ trên xuống dưới (y_min), trái sang phải (x_min).
        3. Duyệt qua từng dòng và kiểm tra xem có thể ghép vào một trong 3 nhóm gần nhất (page_groups[-3:])
           trên cùng trang hay không:
           - Nếu dòng hiện tại thỏa _starts_new_structural_unit(line.text) -> Không ghép, tách nhóm mới.
           - Kiểm tra làn cột (_get_column_zone): Không ghép cột LEFT với cột RIGHT; xử lý ngoại lệ
             cho dòng ngắn cuối đoạn văn trong phần thân bài.
           - Bảo vệ khối Tiêu đề (_is_doc_type_heading): Chỉ cho phép ghép các dòng trích yếu nằm sát bên dưới,
             chặn không cho ghép dòng "Căn cứ...", "Theo đề nghị...", "Điều 1..." vào Tiêu đề.
           - Chặn không cho ghép dòng tiếp theo vào sau dòng khẩu lệnh "QUYẾT ĐỊNH:" / "NGHỊ QUYẾT:".
           - Kiểm tra khoảng cách dọc delta_y = line.bbox[1] - last_line.bbox[3]:
             + Đoạn văn thông thường: Cho phép ghép nếu -5.0 <= delta_y <= 1.65 * line_height.
             + Vùng chữ ký (cột RIGHT chứa SIGNATORY_KEYWORDS): Cho phép nới rộng delta_y (tới ~180 pt)
               để nối chức vụ và họ tên người ký qua khoảng trống đóng dấu mộc đỏ.
        4. Nếu không ghép được vào nhóm nào -> Tạo nhóm mới [line].
    """
    pass


def _classify_block_region(
    block_text: str,
    bbox: List[float],
    page_num: int,
    total_pages: int,
    page_width: float,
    page_height: float,
    seen_body_on_page1: bool,
) -> LayoutRegion:
    """
    Gán nhãn phân vùng bố cục (LayoutRegion) cho khối theo quy chuẩn Nghị định 30/2020/NĐ-CP.

    Args:
        block_text: Nội dung văn bản hoàn chỉnh của khối.
        bbox: Tọa độ hộp bao [x_min, y_min, x_max, y_max] của khối.
        page_num: Trang chứa khối.
        total_pages: Tổng số trang của tài liệu.
        page_width, page_height: Kích thước trang.
        seen_body_on_page1: Cờ đánh dấu đã bắt gặp phần thân văn bản ở trang 1 hay chưa.

    Returns:
        Nhãn LayoutRegion tương ứng (HEADER, TITLE, BODY, SIGNATORY, RECIPIENTS).

    YÊU CẦU XỬ LÝ (TODO):
        Kiểm tra theo thứ tự ưu tiên:
        1. RECIPIENTS (Ô 9b): Bắt đầu bằng "Nơi nhận:" hoặc chứa "- Lưu: VT".
        2. SIGNATORY (Ô 7a, 7b, 8): Nằm ở cột RIGHT, xuất hiện sau phần thân bài và chứa SIGNATORY_KEYWORDS.
        3. TITLE (Ô 5a, 5b): Dòng đầu là tên loại văn bản (_is_doc_type_heading) hoặc bắt đầu bằng "V/v", "Về việc"
           trước phần thân bài ở trang 1.
        4. HEADER (Ô 1, 2, 3, 4): Nằm ở 35% đầu trang 1 trước phần thân bài, thuộc cột LEFT/RIGHT hoặc chứa
           Quốc hiệu, Tiêu ngữ, Số ký hiệu, Ngày tháng ban hành.
        5. BODY (Ô 6): Mặc định cho các khối còn lại.
    """
    pass


def aggregate_lines_to_spatial_blocks(
    lines: List[RawLine],
    total_pages: int,
) -> List[SpatialBlock]:
    """
    Hàm chính của Tầng 2: Biến danh sách RawLine thành danh sách SpatialBlock chuẩn schemas.py.

    Args:
        lines: Danh sách RawLine từ Tầng 1 (PDF Extractor hoặc OCR Extractor).
        total_pages: Tổng số trang của tài liệu.

    Returns:
        Danh sách các đối tượng SpatialBlock (B01, B02, ...).

    YÊU CẦU XỬ LÝ (TODO):
        1. Gọi _merge_lines_into_raw_groups(lines) để lấy các nhóm dòng.
        2. Duyệt qua từng nhóm dòng (enumerate):
           - Ghép text của các dòng trong nhóm bằng ký tự xuống dòng "\n".
           - Tính hộp bao hợp nhất bbox = [min(x_min), min(y_min), max(x_max), max(y_max)].
           - Tính điểm tin cậy trung bình avg_conf = mean(ln.confidence).
           - Cập nhật cờ seen_body_on_page1 nếu khối ở trang 1 bắt đầu bằng Căn cứ / Xét đề nghị / Điều 1.
           - Gọi _classify_block_region() để lấy nhãn LayoutRegion.
           - Khởi tạo đối tượng SpatialBlock (block_id=f"B{idx + 1:02d}", reading_order=idx, ...)
             và thêm vào danh sách kết quả.
    """
    pass