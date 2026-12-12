"""Document processing and routing for M1."""

from collections.abc import Callable
from pathlib import Path
from typing import Literal

from src.contract.models import DocumentInput, DocumentRepresentation, SourceLine

from .digital import (
    detect_pdf_type_from_text_layer,
    is_decorative_separator_line,
    is_digital_signature_stamp,
    is_isolated_page_number,
)
from .digital_pdf import process_digital_pdf
from .scanned_pdf import extract_with_vietocr_in_paddleocr


def detect_pdf_type(source_path: Path) -> Literal["digital", "scanned"]:
    """Classify the PDF from image coverage and text across its pages."""
    return detect_pdf_type_from_text_layer(source_path)


def postprocess_document(document: DocumentRepresentation) -> DocumentRepresentation:
    """Clean extracted lines and renumber reading order while preserving line IDs."""
    ordered_lines = sorted(
        document.lines.values(),
        key=lambda line: (line.page, line.reading_order, line.bbox[1], line.bbox[0]),
    )
    lines: dict[str, SourceLine] = {}
    order_by_page: dict[int, int] = {}

    for line in ordered_lines:
        text = " ".join(line.text.split())
        if (
            not text
            or is_decorative_separator_line(text)
            or is_digital_signature_stamp(text, line.bbox, line.page)
            or is_isolated_page_number(text, line.bbox)
        ):
            continue

        reading_order = order_by_page.get(line.page, 0) + 1
        order_by_page[line.page] = reading_order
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
    scanned_pdf_processor: Callable[
        [DocumentInput], DocumentRepresentation
    ] = extract_with_vietocr_in_paddleocr,
) -> DocumentRepresentation:
    """Choose digital extraction or OCR, then clean the resulting lines."""
    pdf_type = detect_pdf_type(Path(source.source_path))
    if pdf_type == "digital":
        document = process_digital_pdf(source)
    else:
        document = scanned_pdf_processor(source)

    return postprocess_document(document)
