"""Extract source lines from scanned PDF pages with PaddleOCR."""

from pathlib import Path

import pymupdf

from src.contract.models import DocumentInput, DocumentRepresentation, SourceLine

from . import _normalize_bbox


def _select_ocr_device() -> str:
    """Use the first CUDA GPU when the installed Paddle runtime can access it."""
    import paddle

    if paddle.device.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0:
        return "gpu:0"
    return "cpu"


def extract_scanned_text(source: DocumentInput) -> DocumentRepresentation:
    """Render each page and turn PaddleOCR's text regions into source lines.

    Keep the OCR pipeline's reading order and recognition scores. Normalize
    boxes against the raster so they locate the text on the displayed page.
    """
    import numpy as np
    from paddleocr import PaddleOCR

    ocr = PaddleOCR(
        text_detection_model_name="PP-OCRv6_tiny_det",
        text_recognition_model_name="PP-OCRv6_tiny_rec",
        device=_select_ocr_device(),
        # Paddle 3.3 on Windows can fail during OCR inference with oneDNN.
        enable_mkldnn=False,
        text_det_limit_side_len=1280,
        text_det_limit_type="max",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    lines: dict[str, SourceLine] = {}
    with pymupdf.open(Path(source.source_path)) as pdf:
        total_pages = len(pdf)
        for page_number, page in enumerate(pdf, start=1):
            pixmap = page.get_pixmap(dpi=200, colorspace=pymupdf.csRGB, alpha=False)
            rgb = np.frombuffer(pixmap.samples_mv, dtype=np.uint8).reshape(
                pixmap.height, pixmap.width, 3
            )
            # PaddleOCR expects OpenCV's BGR channel order for array input.
            (result,) = ocr.predict(rgb[:, :, ::-1].copy())
            regions = zip(
                result["rec_texts"], result["rec_boxes"], result["rec_scores"], strict=True
            )
            nonblank_regions = (
                (text, bbox, score) for text, bbox, score in regions if text.strip()
            )
            for reading_order, (text, bbox, score) in enumerate(nonblank_regions, start=1):
                line_id = f"p{page_number}_l{reading_order}"
                lines[line_id] = SourceLine(
                    id=line_id,
                    page=page_number,
                    text=text,
                    bbox=_normalize_bbox(bbox, pixmap.width, pixmap.height),
                    reading_order=reading_order,
                    ocr_confidence=float(score),
                )

    return DocumentRepresentation(
        document_id=source.document_id,
        total_pages=total_pages,
        lines=lines,
    )
