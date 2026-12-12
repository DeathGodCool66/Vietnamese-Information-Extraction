"""Extract source lines from scanned PDF pages."""

import os
from pathlib import Path

import pymupdf

from src.contract.models import DocumentInput, DocumentRepresentation, SourceLine

from . import _normalize_bbox


################################################################################################
#######################  PADDLE OCR TEXT DETECTION & RECOGNITION  ##############################
################################################################################################

def select_paddleocr_device() -> str:
    """Use the first CUDA GPU when the installed Paddle runtime can access it."""
    import paddle

    if paddle.device.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0:
        return "gpu:0"
    return "cpu"


def extract_with_paddleocr(source: DocumentInput) -> DocumentRepresentation:
    """Use PaddleOCR for both text detection and recognition on each page.

    Keep the OCR pipeline's reading order and recognition scores. Normalize
    boxes against the raster so they locate the text on the displayed page.
    """
    import numpy as np
    from paddleocr import PaddleOCR

    ocr = PaddleOCR(
        text_detection_model_name="PP-OCRv6_tiny_det",
        text_recognition_model_name="PP-OCRv6_tiny_rec",
        device=select_paddleocr_device(),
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


################################################################################################
##############  PADDLE OCR TEXT DETECTION & VIETOCR TEXT RECOGNITION  ##########################
################################################################################################

def extract_with_vietocr(source: DocumentInput) -> DocumentRepresentation:
    """Detect text with PaddleOCR and recognize cropped regions with VietOCR.

    Load both models once per document. Process one page at a time and
    recognize its regions in batches to bound memory use. Return source
    lines ordered by region coordinates with boxes relative to the page.
    """
    import numpy as np
    import torch
    from PIL import Image
    from vietocr.tool.config import Cfg
    from vietocr.tool.predictor import Predictor

    # Load PyTorch first to avoid the Paddle/PyTorch DLL conflict on Windows.
    from paddleocr import TextDetection

    config = Cfg.load_config_from_name("vgg_seq2seq")
    config["device"] = "cuda:0" if torch.cuda.is_available() else "cpu"
    config["cnn"]["pretrained"] = False
    config["predictor"]["beamsearch"] = False
    recognizer = Predictor(config)
    detector = TextDetection(
        model_name="PP-OCRv6_tiny_det",
        device=select_paddleocr_device(),
        enable_mkldnn=False,
        limit_side_len=1280,
        limit_type="max",
    )

    batch_size = 8
    lines: dict[str, SourceLine] = {}
    with pymupdf.open(Path(source.source_path)) as pdf:
        total_pages = len(pdf)
        for page_number, page in enumerate(pdf, start=1):
            pixmap = page.get_pixmap(dpi=200, colorspace=pymupdf.csRGB, alpha=False)
            width, height = pixmap.width, pixmap.height
            rgb = np.frombuffer(pixmap.samples_mv, dtype=np.uint8).reshape(height, width, 3)
            (detection,) = detector.predict(rgb[:, :, ::-1].copy())

            # The detector returns quadrilaterals on the original page raster.
            regions = []
            for polygon in detection["dt_polys"]:
                points = np.asarray(polygon, dtype=np.float32)
                if points.shape != (4, 2) or not np.isfinite(points).all():
                    continue
                points = np.clip(points, (0, 0), (width - 1, height - 1))
                xmin, ymin = np.floor(points.min(axis=0)).astype(int)
                xmax, ymax = np.ceil(points.max(axis=0)).astype(int)
                crop_width = round(max(
                    np.linalg.norm(points[1] - points[0]),
                    np.linalg.norm(points[2] - points[3]),
                ))
                crop_height = round(max(
                    np.linalg.norm(points[3] - points[0]),
                    np.linalg.norm(points[2] - points[1]),
                ))
                if crop_width < 2 or crop_height < 2 or xmin >= xmax or ymin >= ymax:
                    continue

                # Pillow's QUAD transform takes the corners in counter-clockwise order.
                quad = tuple(points[[0, 3, 2, 1]].ravel().tolist())
                regions.append(((xmin, ymin, xmax, ymax), quad, (crop_width, crop_height)))

            # Group nearby top edges into rows, then read each row from left to right.
            rows = []
            for region in sorted(regions, key=lambda region: region[0][1]):
                if not rows or region[0][1] - rows[-1][0][0][1] >= 10:
                    rows.append([])
                rows[-1].append(region)
            ordered_regions = [
                region for row in rows for region in sorted(row, key=lambda region: region[0][0])
            ]

            page_image = Image.fromarray(rgb)
            reading_order = 0
            for start in range(0, len(ordered_regions), batch_size):
                batch = ordered_regions[start : start + batch_size]
                # Rectify tilted crops and feed the original RGB pixels to VietOCR.
                crops = [
                    page_image.transform(size, Image.Transform.QUAD, quad, Image.Resampling.BICUBIC)
                    for _, quad, size in batch
                ]
                texts, scores = recognizer.predict_batch(crops, return_prob=True)
                for (bbox, _, _), text, score in zip(batch, texts, scores, strict=True):
                    if not text.strip():
                        continue

                    # The confidence belongs to recognition. Detection scores stay in Paddle.
                    confidence = float(score) if score is not None else None
                    if confidence is not None and not 0.0 <= confidence <= 1.0:
                        confidence = None
                    reading_order += 1
                    line_id = f"p{page_number}_l{reading_order}"
                    lines[line_id] = SourceLine(
                        id=line_id,
                        page=page_number,
                        text=text,
                        bbox=_normalize_bbox(bbox, width, height),
                        reading_order=reading_order,
                        ocr_confidence=confidence,
                    )

    return DocumentRepresentation(
        document_id=source.document_id,
        total_pages=total_pages,
        lines=lines,
    )

################################################################################################
###############  FULL PADDLE OCR PIPELINE WITH A VIETOCR RECOGNIZER  ###########################
################################################################################################

def extract_with_vietocr_in_paddleocr(source: DocumentInput) -> DocumentRepresentation:
    """Run the full PaddleOCR pipeline with VietOCR as its text recognizer.

    PaddleOCR detects, sorts, and rectifies text regions. The adapter reads
    Paddle's crops with VietOCR and returns one result per crop in input order.
    """
    import numpy as np
    import torch
    from PIL import Image
    from vietocr.tool.config import Cfg
    from vietocr.tool.predictor import Predictor

    if assets := os.getenv("VIETOCR_ASSETS"):
        directory = Path(assets)
        config = Cfg.load_config_from_file(directory / "base.yml")
        config.update(Cfg.load_config_from_file(directory / "vgg-seq2seq.yml"))
        config["weights"] = str(directory / "vgg-seq2seq.pth")
    else:
        config = Cfg.load_config_from_name("vgg_seq2seq")
    config["device"] = "cuda:0" if torch.cuda.is_available() else "cpu"
    config["cnn"]["pretrained"] = False
    config["predictor"]["beamsearch"] = False
    recognizer = Predictor(config)

    # Load PyTorch before Paddle to avoid the Windows DLL import-order issue.
    from paddleocr import PaddleOCR

    ocr = PaddleOCR(
        text_detection_model_name="PP-OCRv6_tiny_det",
        text_recognition_model_name="PP-OCRv6_tiny_rec",
        device=select_paddleocr_device(),
        enable_mkldnn=False,
        text_det_limit_side_len=1280,
        text_det_limit_type="max",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    # PaddleOCR 3.7 exposes the recognizer through the single-device PaddleX pipeline.
    pipeline = ocr.paddlex_pipeline._pipeline
    vis_font = pipeline.text_rec_model.vis_font

    def recognize_crops(crops, *, return_word_box=False):
        """Adapt Paddle's BGR crops and result format to VietOCR's batch API."""
        if return_word_box:
            raise ValueError("The VietOCR adapter provides line-level recognition only.")

        batch_size = 8
        for start in range(0, len(crops), batch_size):
            images = [
                Image.fromarray(crop[:, :, ::-1].copy())
                for crop in crops[start : start + batch_size]
            ]
            texts, scores = recognizer.predict_batch(images, return_prob=True)
            for _, text, score in zip(images, texts, scores, strict=True):
                # Paddle's recognition filter requires a numeric score.
                confidence = float(score) if score is not None else 0.0
                if not 0.0 <= confidence <= 1.0:
                    confidence = 0.0
                yield {"rec_text": text, "rec_score": confidence, "vis_font": vis_font}

    # Paddle continues to run its detection, crop, and result assembly unchanged.
    pipeline.text_rec_model = recognize_crops

    lines: dict[str, SourceLine] = {}
    with pymupdf.open(Path(source.source_path)) as pdf:
        total_pages = len(pdf)
        for page_number, page in enumerate(pdf, start=1):
            pixmap = page.get_pixmap(dpi=200, colorspace=pymupdf.csRGB, alpha=False)
            rgb = np.frombuffer(pixmap.samples_mv, dtype=np.uint8).reshape(
                pixmap.height, pixmap.width, 3
            )
            # Paddle keeps its own crop geometry and returns results in reading order.
            (result,) = ocr.predict(rgb[:, :, ::-1].copy(), return_word_box=False)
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
