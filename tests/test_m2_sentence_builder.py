"""Check M2's sentence boundaries and source-line traceability."""

import unittest

from src.contract.models import DocumentRepresentation, SourceLine
from src.modules.m2_semantic_retriever.sentence_builder import build_sentence_units


def line(line_id, text, order, y, *, page=1, x0=0.1, x1=0.8):
    return SourceLine(
        id=line_id, page=page, text=text, bbox=[x0, y, x1, y + 0.02],
        reading_order=order, ocr_confidence=None,
    )


class SentenceBuilderTests(unittest.TestCase):
    def test_splits_at_punctuation_and_keeps_lines_for_wrapped_sentences(self):
        lines = [
            line("l1", "Điều 1. Nội dung như sau: Công việc tiếp tục", 1, 0.1),
            line("l2", "vào ngày mai. Kết thúc.", 2, 0.125),
        ]
        document = DocumentRepresentation(
            document_id="fixture", total_pages=1, lines={ln.id: ln for ln in reversed(lines)}
        )
        units = build_sentence_units(document)
        self.assertEqual([(unit.text, unit.line_ids) for unit in units], [
            ("Điều 1. Nội dung như sau:", ["l1"]),
            ("Công việc tiếp tục vào ngày mai.", ["l1", "l2"]),
            ("Kết thúc.", ["l2"]),
        ])

    def test_preserves_admin_labels_and_abbreviations_and_stops_at_page_break(self):
        lines = [
            line("l1", "Số: 123/QĐ-UBND", 1, 0.1),
            line("l2", "Địa điểm tại TP. Hà Nội, lúc 12:30 và hệ số 1.5", 2, 0.13),
            line("l3", "Trang tiếp theo.", 1, 0.1, page=2),
        ]
        document = DocumentRepresentation(
            document_id="fixture", total_pages=2, lines={ln.id: ln for ln in lines}
        )
        units = build_sentence_units(document)
        self.assertEqual([(unit.text, unit.line_ids) for unit in units], [
            ("Số: 123/QĐ-UBND", ["l1"]),
            ("Địa điểm tại TP. Hà Nội, lúc 12:30 và hệ số 1.5", ["l2"]),
            ("Trang tiếp theo.", ["l3"]),
        ])
