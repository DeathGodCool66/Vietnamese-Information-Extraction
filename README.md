# Xây dựng framework trích xuất thông tin từ văn bản hành chính tiếng Việt dựa trên mô hình ngôn ngữ lớn

Đồ án tổng hợp hướng Trí tuệ nhân tạo · Nhóm 02 · Khoa Khoa học và Kỹ thuật Máy tính, Trường Đại học Bách khoa, ĐHQG-HCM

## Giới thiệu

Hệ thống nhận một tệp PDF và một lược đồ JSON mô tả các trường cần trích xuất, chẳng hạn như số ký hiệu, ngày ban hành và người ký. Hệ thống đọc văn bản trực tiếp hoặc dùng OCR cho bản quét, chọn ngữ cảnh cho từng trường, dùng Gemini để trích xuất rồi kiểm tra kết quả theo lược đồ và trả về JSON.

Đồ án so sánh ba phương pháp chọn ngữ cảnh (Hybrid, MiniLM Window P75 và Block Qwen3 RRF) với phương pháp sử dụng toàn văn (Full Text).

[Notebook demo](notebooks/demo_e2e.ipynb) · [Báo cáo cuối kỳ](docs/final-report.pdf)

## Thành viên

| Họ và tên | MSSV |
| --- | --- |
| Nguyễn Bá Nhật | 2412475 |
| Nguyễn Anh Quân | 2412899 |

## Giảng viên hướng dẫn

- Mai Xuân Toàn
- Trần Tuấn Anh
- Trần Hồng Tài

## Tái hiện pilot và test S5

### 1. Cài môi trường

Cấu hình tham chiếu dùng Windows, Python 3.12, PyTorch CUDA 12.6 trên RTX 4050 và PaddleOCR trên CPU. Cần GPU NVIDIA hỗ trợ BF16 cho Qwen, driver tương thích CUDA 12.6 và Internet để tải mô hình, gọi Gemini. Cài Git, VS Code cùng hai tiện ích Python và Jupyter.

Chạy trong PowerShell. Nếu đã có repo, bắt đầu từ lệnh tạo môi trường tại thư mục gốc. Các lệnh dưới cài trực tiếp bộ thư viện dùng cho thí nghiệm, gồm PaddlePaddle bản CPU và cặp PyTorch, Torchvision cùng bản CUDA.

```powershell
git clone https://github.com/DeathGodCool66/Vietnamese-Information-Extraction.git
Set-Location Vietnamese-Information-Extraction
py -3.12 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cu126
& $py -m pip install paddlepaddle==3.3.1 paddleocr==3.7.0 paddlex==3.7.2
& $py -m pip install google-genai==3.6.1 sentence-transformers==6.3.0 transformers==5.24.1 pyvi rank-bm25 pymupdf pydantic python-dotenv filelock numpy
& $py -m pip install ipykernel pandas matplotlib einops==0.2.0 gdown beautifulsoup4 pyyaml pillow
& $py -m pip install --no-deps vietocr==0.3.13
& $py -m ipykernel install --user --name vnie --display-name "Python (VNIE)"
```

Tải cấu hình và trọng số VietOCR cho PDF quét. Lần chạy đầu tiên, PaddleOCR và các mô hình truy xuất sẽ tải thêm trọng số.

```powershell
$assets = ".venv/vietocr-assets"
New-Item -ItemType Directory -Force -Path $assets | Out-Null
$config = "https://raw.githubusercontent.com/pbcquoc/vietocr/master/config"
Invoke-WebRequest "$config/base.yml" -OutFile "$assets/base.yml"
Invoke-WebRequest "$config/vgg-seq2seq.yml" -OutFile "$assets/vgg-seq2seq.yml"
Invoke-WebRequest "https://github.com/pbcquoc/vietocr/releases/download/v0.3.2/vgg-seq2seq.pth" -OutFile "$assets/vgg-seq2seq.pth"
```

### 2. Chuẩn bị dữ liệu và khóa Gemini

Tải và giải nén [bộ dữ liệu](https://drive.google.com/drive/folders/1QgTwsZAourbGX4TpU5hbkW66i94_f52n?usp=sharing) vào `../dataset/main/` tính từ gốc repo. Giữ cách chia pilot và test có sẵn trong `evaluation_cases.csv`.

```text
../dataset/main/
    documents/             50 PDF
    annotations/           50 tệp JSON
    schemas/               Gồm S5.json
    manifest.csv
    evaluation_cases.csv
```

Tạo tệp `.env` ở gốc repo. Thay giá trị mẫu bằng [khóa Gemini](https://aistudio.google.com/apikey) có quyền gọi `gemini-3.5-flash-lite`. Chọn hai thư mục đầu ra riêng để lưu kết quả mới. Các đường dẫn dưới đây tính từ gốc repo.

```dotenv
GEMINI_API_KEY=your_api_key
VIETOCR_ASSETS=.venv/vietocr-assets
PILOT_S5_DATASET=../dataset/main
TEST_S5_DATASET=../dataset/main
PILOT_S5_OUTPUT=../results/pilot_s5_rerun
TEST_S5_OUTPUT=../results/test_s5_rerun
```

<details>
<summary>Kiểm tra môi trường và tập dữ liệu trước khi chạy</summary>

Chạy tại gốc repo trong PowerShell. Kết quả dự kiến gồm 10 PDF × 10 pipeline, 40 PDF × 4 pipeline, tên GPU và `Paddle: cpu`.

```powershell
@'
from pathlib import Path
import os
from dotenv import load_dotenv
load_dotenv(".env")
import torch, torchvision, pandas, matplotlib
from vietocr.tool.predictor import Predictor
from scripts.pilot_s5 import load_cases, PIPELINES, select_paddleocr_device
from scripts.test_s5 import DEFAULT_PIPELINES
assert torch.cuda.is_available() and torch.cuda.is_bf16_supported()
assets = Path(os.environ["VIETOCR_ASSETS"])
for name in ("base.yml", "vgg-seq2seq.yml", "vgg-seq2seq.pth"):
    assert (assets / name).is_file(), name
data = Path(os.getenv("PILOT_S5_DATASET", "../dataset/main"))
for split, variants in [("pilot", PIPELINES), ("test", DEFAULT_PIPELINES)]:
    schema, cases = load_cases(data, split=split)
    print(split, len(cases), "PDF x", len(variants), "pipelines")
print(torch.cuda.get_device_name(), "Paddle:", select_paddleocr_device())
'@ | & .\.venv\Scripts\python.exe -B -
```

</details>

### 3. Chạy từng notebook

Mở thư mục repo trong VS Code. Với mỗi notebook, chọn **Select Kernel → Python (VNIE)** rồi bấm **Run All**. Nếu thiếu tên kernel, chọn **Python Environments** và trỏ tới `.venv\Scripts\python.exe`. Giữ cấu hình mặc định trong các ô đầu.

| Notebook | Phạm vi | Hoàn tất |
| --- | --- | --- |
| [Pilot S5](notebooks/pilot_s5.ipynb) | 10 pipeline trên 5 PDF văn bản và 5 PDF quét | 100/100 lượt, 500 giá trị |
| [Test S5](notebooks/test_s5.ipynb) | Hybrid, MiniLM Window P75, Block Qwen3 RRF và Full Text trên 20 PDF văn bản và 20 PDF quét, `repeats = 1` | 160/160 lượt, 800 giá trị |

Hai notebook chạy độc lập. Mỗi lượt gửi ngữ cảnh cho Gemini và có thể phát sinh phí. Notebook tự thử lại các lượt lỗi, tối đa 5 lần chạy mỗi cặp PDF và pipeline. Nếu bị gián đoạn, xem `run.log`, xử lý lỗi hoặc cập nhật khóa trong `.env`, khởi động lại kernel rồi **Run All** với cùng dữ liệu, thiết bị và thư mục đầu ra. Các cặp hoàn tất được bỏ qua. Để chạy mới toàn bộ, đổi đường dẫn đầu ra sang thư mục trống.

### 4. Đối chiếu kết quả

- Pilot lưu từng lượt trong `<pipeline>/<case>/`. Test lưu trong `repeat_01/<pipeline>/<case>/`. Mỗi lượt có `m1.json` đến `m4.json`, `final.json` và `run.json`.
- Cả hai notebook hiển thị bảng tổng hợp và lưu `summary.md`, `fields.csv`. Test còn có `documents.csv`, `metrics_by_run.csv` và biểu đồ trong `figures/repeat_01/`.
- Dùng các bảng đã lưu trong notebook làm mốc đối chiếu. Phản hồi Gemini, số token và thời gian xử lý có thể thay đổi giữa các lần chạy.

## Cấu trúc thư mục

```text
src/            Bộ điều phối, kiểu dữ liệu chung và bốn module xử lý
pipeline/       Các pipeline trích xuất với từng phương pháp chọn ngữ cảnh
scripts/        Chương trình chạy và đánh giá pilot, test trên lược đồ S5
notebooks/      Demo và kết quả thực nghiệm pilot, test
tests/          Kiểm thử mã nguồn
verification/   Công cụ và mã băm để kiểm tra tính toàn vẹn dữ liệu test S5
docs/           Báo cáo từng giai đoạn và báo cáo cuối kỳ
references/     Tài liệu tham khảo
```
