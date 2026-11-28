"""Document processing and routing for M1."""

import re
from pathlib import Path
from typing import Literal

from src.contract.models import DocumentInput, DocumentRepresentation, SourceLine
from src.modules.m1_document_processing.digital import (
    detect_pdf_type_from_text_layer,
    extract_digital_document,
    is_decorative_separator_line,
    is_digital_signature_stamp,
    is_isolated_page_number,
)


def detect_pdf_type(source_path: Path) -> Literal["digital", "scanned"]:
    """Classify the PDF to select its text extraction method."""
    return detect_pdf_type_from_text_layer(source_path)


def process_digital_pdf(source: DocumentInput) -> DocumentRepresentation:
    """Extract lines and their positions from a digital PDF's text layer."""
    return extract_digital_document(source)


def extract_scanned_text(source: DocumentInput) -> DocumentRepresentation:
    """Extract lines and their positions from a scanned PDF using OCR."""
    # TODO (Teammate): Plug OCR branch here and return DocumentRepresentation
    # with bbox normalized to [0.0, 1.0] and reading_order starting at 1 per page.
    raise NotImplementedError("M1: scanned PDF text extraction is not implemented yet.")


def postprocess_document(document: DocumentRepresentation) -> DocumentRepresentation:
    """Clean up extracted document lines from either digital or scanned branch."""
    sorted_lines = sorted(
        document.lines.values(),
        key=lambda ln: (ln.page, ln.reading_order, ln.bbox[1], ln.bbox[0]),
    )

    cleaned_lines: dict[str, SourceLine] = {}
    order_by_page: dict[int, int] = {}

    for line in sorted_lines:
        # 1. Normalize redundant whitespace and trim.
        clean_text = re.sub(r"\s+", " ", line.text).strip()
        # 2. Remove blank and decorative separator lines.
        if not clean_text or is_decorative_separator_line(clean_text):
            continue
        # 3. Trim lines outside main content (signature stamp header, isolated page numbers).
        if is_digital_signature_stamp(clean_text, line.bbox, line.page):
            continue
        if is_isolated_page_number(clean_text, line.bbox):
            continue

        # 4. Update reading_order contiguously per page after removals.
        next_order = order_by_page.get(line.page, 0) + 1
        order_by_page[line.page] = next_order
        new_id = f"p{line.page}_l{next_order}"

        cleaned_lines[new_id] = SourceLine(
            id=new_id,
            page=line.page,
            text=clean_text,
            bbox=line.bbox,
            reading_order=next_order,
            ocr_confidence=line.ocr_confidence,
        )

    return DocumentRepresentation(
        document_id=document.document_id,
        total_pages=document.total_pages,
        lines=cleaned_lines,
    )


def process_document(source: DocumentInput) -> DocumentRepresentation:
    """Select the extraction branch and postprocess its output."""
    pdf_type = detect_pdf_type(Path(source.source_path))
    if pdf_type == "digital":
        document = process_digital_pdf(source)
    else:
        document = extract_scanned_text(source)

    return postprocess_document(document)