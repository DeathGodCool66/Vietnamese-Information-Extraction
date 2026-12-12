"""Build sentence-sized units from Vietnamese administrative PDF lines."""

import re

from src.contract.models import DocumentRepresentation, RetrievalUnit, SourceLine

_BOUNDARY = re.compile(r"[.:](?=\s|$)")
_ADMIN_LABEL = re.compile(
    r"^(?:số(?:\s+(?:và\s+)?ký hiệu)?|người ký|ký bởi|ngày ký|thời gian ký|email)\s*:",
    re.IGNORECASE,
)
_NUMBERED_START = re.compile(r"^(?:điều|khoản|mục|chương|phần)\s+\d+\b", re.IGNORECASE)
_NUMBERED_PREFIX = re.compile(
    r"(?:(?:điều|khoản|mục|chương|phần)\s+)?\d+(?:\.\d+)*\.",
    re.IGNORECASE,
)
_ABBREVIATION = re.compile(r"\b(?:tp|ts|ths|pgs|gs|bs|q|p)\.$", re.IGNORECASE)


def _starts_new_block(previous: SourceLine, current: SourceLine) -> bool:
    if current.page != previous.page:
        return True

    previous_height = previous.bbox[3] - previous.bbox[1]
    current_height = current.bbox[3] - current.bbox[1]
    height = max(previous_height, current_height)
    vertical_gap = current.bbox[1] - previous.bbox[3]
    same_row = abs(current.bbox[1] - previous.bbox[1]) <= height * 0.5
    different_column = current.bbox[0] > previous.bbox[2] + 0.02
    return vertical_gap > max(height * 1.2, 0.015) or (same_row and different_column)


def build_sentence_units(document: DocumentRepresentation) -> list[RetrievalUnit]:
    """Split on sentence punctuation while retaining the contributing M1 line IDs."""
    units: list[RetrievalUnit] = []
    fragments: list[str] = []
    line_ids: list[str] = []

    def append(text: str, line_id: str) -> None:
        if text := text.strip():
            fragments.append(text)
            if not line_ids or line_ids[-1] != line_id:
                line_ids.append(line_id)

    def flush() -> None:
        if fragments:
            order = len(units) + 1
            units.append(RetrievalUnit(
                id=f"sentence_{order}",
                text=" ".join(fragments),
                line_ids=list(line_ids),
                reading_order=order,
            ))
            fragments.clear()
            line_ids.clear()

    previous = None
    for line in sorted(document.lines.values(), key=lambda line: (line.page, line.reading_order)):
        text = line.text.strip()
        admin_label = _ADMIN_LABEL.match(text)
        if admin_label or _NUMBERED_START.match(text) or (previous and _starts_new_block(previous, line)):
            flush()

        start = 0
        for match in _BOUNDARY.finditer(text):
            end = match.end()
            prefix = text[start:end].strip()
            if match.group() == ":" and admin_label and end == admin_label.end():
                continue
            if match.group() == "." and (
                _NUMBERED_PREFIX.fullmatch(prefix) or _ABBREVIATION.search(prefix)
            ):
                continue
            append(text[start:end], line.id)
            flush()
            start = end

        append(text[start:], line.id)
        if admin_label and text[admin_label.end():].strip():
            flush()
        previous = line

    flush()
    return units
