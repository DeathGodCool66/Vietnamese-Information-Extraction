"""Check that full-text retrieval gives M3 one complete, ordered context."""

import unittest

from src.contract.models import DocumentRepresentation, FieldSpec, SourceLine, TargetSchema
from src.modules.m2_semantic_retriever.retriever import retrieve_full_text
from src.modules.m3_llm_extractor.prompt_builder import build_extraction_prompt


class FullTextRetrieverTests(unittest.TestCase):
    def setUp(self):
        self.schema = TargetSchema(
            schema_id="test",
            fields=[
                FieldSpec(id=field_id, name=field_id, description="Find the field.", type="string")
                for field_id in ("first", "second")
            ],
        )

    def test_full_text_in_reading_order_appears_once_for_all_fields(self):
        lines = [
            SourceLine(
                id=line_id,
                page=page,
                reading_order=order,
                text=text,
                bbox=[0.0, 0.0, 1.0, 1.0],
                ocr_confidence=None,
            )
            for line_id, page, order, text in (
                ("p2_l1", 2, 1, "Page two"),
                ("p1_l2", 1, 2, "Second line"),
                ("p1_l1", 1, 1, "First line"),
            )
        ]
        document = DocumentRepresentation(
            document_id="doc",
            total_pages=2,
            lines={line.id: line for line in lines},
        )

        retrieval = retrieve_full_text(document, self.schema, top_k=1)
        unit, = retrieval.retrieval_units.values()
        self.assertEqual(unit.line_ids, ["p1_l1", "p1_l2", "p2_l1"])
        self.assertEqual(unit.text, "First line\nSecond line\nPage two")
        self.assertEqual(unit.reading_order, 1)
        for result in retrieval.results:
            candidate, = result.evidence
            self.assertEqual(candidate.unit_id, unit.id)
            self.assertEqual(candidate.rank, 1)
            self.assertIsNone(candidate.score)

        prompt = build_extraction_prompt(self.schema, retrieval)
        self.assertEqual(prompt.count(unit.text), 1)

    def test_empty_document_has_no_evidence(self):
        document = DocumentRepresentation(document_id="doc", total_pages=1, lines={})
        retrieval = retrieve_full_text(document, self.schema)

        self.assertEqual(retrieval.retrieval_units, {})
        self.assertEqual([result.evidence for result in retrieval.results], [[], []])
