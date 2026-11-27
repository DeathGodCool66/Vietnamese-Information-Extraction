"""Extract source lines from the text layer of a digital PDF."""

from collections.abc import Iterator
from pathlib import Path

import pymupdf

from src.contract.models import DocumentInput, DocumentRepresentation, SourceLine

from . import _normalize_bbox

_PdfWord = tuple[float, float, float, float, str, int, int, int]


def _reconstruct_lines_from_words(
    words: list[_PdfWord], page_width: float
) -> Iterator[tuple[str, pymupdf.Rect]]:
    """Yield each reconstructed line's text and enclosing rectangle.

    Visit words from top to bottom and group them within 5 points of the
    current row's mean vertical midpoint. Read each row from left to right
    and split it at gaps wider than 28 points or at an administrative
    heading boundary near the page center.
    """
    rows: list[list[_PdfWord]] = []
    row_center = 0.0
    for word in sorted(words, key=lambda word: (word[1] + word[3], word[0])):
        word_center = (word[1] + word[3]) / 2.0
        if not rows or word_center - row_center > 5.0:
            rows.append([word])
            row_center = word_center
        else:
            row = rows[-1]
            row.append(word)
            row_center += (word_center - row_center) / len(row)

    for row in rows:
        row.sort(key=lambda word: word[0])
        columns = [[row[0]]]
        for previous, word in zip(row, row[1:]):
            gap = word[0] - previous[2]
            # Administrative headings can have a narrower gap near the page center.
            crosses_header_midline = (
                previous[2] <= page_width * 0.45
                and word[0] >= page_width * 0.40
                and (gap > 14.0 or word[4] == "CỘNG")
            )
            if gap > 28.0 or crosses_header_midline:
                columns.append([])
            columns[-1].append(word)

        for column in columns:
            yield " ".join(word[4] for word in column), pymupdf.Rect(
                min(word[0] for word in column),
                min(word[1] for word in column),
                max(word[2] for word in column),
                max(word[3] for word in column),
            )


def process_digital_pdf(source: DocumentInput) -> DocumentRepresentation:
    """Build a DocumentRepresentation from the PDF's text layer.

    Reconstruct lines page by page and assign IDs such as p1_l1 in reading
    order. Normalize each bounding box to [0, 1] relative to the displayed
    page and set ocr_confidence to None. Include blank pages in total_pages.
    """
    lines: dict[str, SourceLine] = {}
    with pymupdf.open(Path(source.source_path)) as pdf:
        total_pages = len(pdf)
        for page_number, page in enumerate(pdf, start=1):
            page_rect = page.rect
            # Text coordinates ignore PDF page rotation. Map each bbox to the
            # displayed page before normalizing it.
            text_page_width = (page_rect * page.derotation_matrix).width
            rotation = page.rotation_matrix
            page_lines = _reconstruct_lines_from_words(
                page.get_text("words"), text_page_width
            )
            for reading_order, (text, bbox) in enumerate(page_lines, start=1):
                line_id = f"p{page_number}_l{reading_order}"
                lines[line_id] = SourceLine(
                    id=line_id,
                    page=page_number,
                    text=text,
                    bbox=_normalize_bbox(bbox * rotation, page_rect.width, page_rect.height),
                    reading_order=reading_order,
                    ocr_confidence=None,
                )

    return DocumentRepresentation(
        document_id=source.document_id,
        total_pages=total_pages,
        lines=lines,
    )
