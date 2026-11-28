"""Document processing and routing for M1."""

import re
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import pymupdf

from src.contract.models import DocumentInput, DocumentRepresentation, SourceLine

from .digital_pdf import process_digital_pdf
from .scanned_pdf import extract_with_paddleocr, extract_with_vietocr_in_paddleocr, extract_with_vietocr


def detect_pdf_type(source_path: Path) -> Literal["digital", "scanned"]:
    """Classify a PDF using its text layer and displayed image coverage.

    Sample the first, second, middle, penultimate, and last pages, counting
    each page once. A page counts as scanned if it has fewer than 40
    non-whitespace characters or a single image covers at least 70% of it.
    Return "scanned" when at least half of the sampled pages meet either rule.
    """
    with pymupdf.open(source_path) as pdf:
        if pdf.needs_pass:
            raise ValueError("PDF is password-protected")
        if not pdf:
            raise ValueError("PDF has no pages")

        page_count = len(pdf)
        sample_indices = sorted(
            {
                0,
                min(1, page_count - 1),
                page_count // 2,
                max(0, page_count - 2),
                page_count - 1,
            }
        )
        scanned_pages = 0

        for page_index in sample_indices:
            page = pdf[page_index]
            text_chars = len(re.sub(r"\s+", "", page.get_text("text")))
            page_area = max(page.rect.width * page.rect.height, 1)
            max_image_coverage = 0.0

            for image in page.get_image_info():
                image_rect = pymupdf.Rect(image["bbox"]) & page.rect
                if not image_rect.is_empty:
                    max_image_coverage = max(
                        max_image_coverage, image_rect.get_area() / page_area
                    )

            if max_image_coverage >= 0.70 or text_chars < 40:
                scanned_pages += 1

        return (
            "scanned"
            if scanned_pages / len(sample_indices) >= 0.5
            else "digital"
        )


def postprocess_document(document: DocumentRepresentation) -> DocumentRepresentation:
    """Collapse whitespace, trim line text, and discard blank lines.

    Renumber reading_order from 1 on each page and preserve existing line IDs.
    Keep text at the page margins, including signer information and page numbers.
    """
    lines: dict[str, SourceLine] = {}
    page_orders: dict[int, int] = {}
    ordered_lines = sorted(
        document.lines.values(), key=lambda line: (line.page, line.reading_order)
    )
    for line in ordered_lines:
        text = " ".join(line.text.split())
        if not text:
            continue

        reading_order = page_orders.get(line.page, 0) + 1
        page_orders[line.page] = reading_order
        lines[line.id] = line.model_copy(
            update={"text": text, "reading_order": reading_order}
        )

    return DocumentRepresentation(
        document_id=document.document_id,
        total_pages=document.total_pages,
        lines=lines,
    )


def process_document(
    source: DocumentInput,
    *,
    scanned_pdf_processor: Callable[[DocumentInput], DocumentRepresentation] = extract_with_vietocr_in_paddleocr,
) -> DocumentRepresentation:
    """Route a PDF to text-layer extraction or the supplied scan extractor.

    Both extractors return a DocumentRepresentation for shared postprocessing.
    """
    pdf_type = detect_pdf_type(Path(source.source_path))
    if pdf_type == "digital":
        document = process_digital_pdf(source)
    else:
        document = scanned_pdf_processor(source)

    return postprocess_document(document)
