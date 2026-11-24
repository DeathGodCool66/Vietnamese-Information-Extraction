"""Document processing and routing for M1."""

import re
from pathlib import Path
from typing import Literal

import pymupdf

from src.contract.models import DocumentInput, DocumentRepresentation


def detect_pdf_type(source_path: Path) -> Literal["digital", "scanned"]:
    """Classify a PDF using its text layer and displayed image coverage."""
    # Sample up to five representative pages (first, second, middle, penultimate,
    # and last). Mark a page as scanned when a displayed image covers at least
    # 70 percent of it or it contains fewer than 40 non-whitespace characters.
    # Classify the PDF as scanned when at least 50 percent of the sampled pages
    # are scanned; otherwise classify it as digital.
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


def process_digital_pdf(source: DocumentInput) -> DocumentRepresentation:
    """Extract lines and their positions from a digital PDF's text layer."""
    raise NotImplementedError("M1: digital PDF processing is not implemented yet.")


def extract_scanned_text(source: DocumentInput) -> DocumentRepresentation:
    """Extract lines and their positions from a scanned PDF using OCR."""
    raise NotImplementedError("M1: scanned PDF text extraction is not implemented yet.")


def postprocess_document(document: DocumentRepresentation) -> DocumentRepresentation:
    """Clean up extracted document lines."""
    # TODO: Normalize redundant whitespace and trim each line.
    # TODO: Remove blank lines.
    # TODO: Trim lines outside the content under consideration.
    # TODO: Update reading_order after removing lines.
    raise NotImplementedError("M1: document postprocessing is not implemented yet.")


def process_document(source: DocumentInput) -> DocumentRepresentation:
    """Select the extraction branch and postprocess its output."""
    # Route digital PDFs to text-layer extraction and scanned PDFs to OCR.
    pdf_type = detect_pdf_type(Path(source.source_path))
    if pdf_type == "digital":
        document = process_digital_pdf(source)
    else:
        document = extract_scanned_text(source)

    # Apply the same cleanup to the lines from either branch.
    return postprocess_document(document)
