"""Document processing and routing for M1."""

from pathlib import Path
from typing import Literal

from src.contract.models import DocumentInput, DocumentRepresentation


def detect_pdf_type(source_path: Path) -> Literal["digital", "scanned"]:
    """Classify the PDF to select its text extraction method."""
    raise NotImplementedError("M1: PDF type detection is not implemented yet.")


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
