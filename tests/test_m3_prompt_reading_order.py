"""Verify reading order in both sections of the combined M3 prompt."""

import unittest

from src.contract.models import (
    CandidateEvidence,
    FieldRetrieval,
    FieldSpec,
    RetrievalResult,
    RetrievalUnit,
    TargetSchema,
)
from src.modules.m3_llm_extractor.prompt_builder import build_extraction_prompt


class PromptReadingOrderTests(unittest.TestCase):
    def test_sorts_ordered_candidates_before_stable_unordered_candidates(self):
        schema = TargetSchema(
            schema_id="schema",
            fields=[
                FieldSpec(id=key, name=key, description="Find the field.", type="string")
                for key in ("field1", "field2")
            ],
        )
        # Both unknown units use the legacy shape without reading_order.
        units = {
            "unknown_a": RetrievalUnit(id="unknown_a", text="Unknown A", line_ids=["l_a"]),
            "later": RetrievalUnit(id="later", text="Later text", line_ids=["l_2"], reading_order=2),
            "unknown_b": RetrievalUnit(id="unknown_b", text="Unknown B", line_ids=["l_b"]),
            "earlier": RetrievalUnit(id="earlier", text="Earlier text", line_ids=["l_1"], reading_order=1),
        }

        def evidence(*ids):
            return [
                CandidateEvidence(unit_id=unit_id, rank=rank, score=1.0 / rank)
                for rank, unit_id in enumerate(ids, start=1)
            ]

        retrieval = RetrievalResult(
            document_id="doc",
            schema_id=schema.schema_id,
            retrieval_units=units,
            results=[
                FieldRetrieval(field_id="field1", evidence=evidence("unknown_b", "later", "unknown_a", "earlier")),
                FieldRetrieval(field_id="field2", evidence=evidence("unknown_a", "earlier")),
            ],
        )
        before = retrieval.model_dump()
        prompt = build_extraction_prompt(schema, retrieval)
        context, fields = prompt.split("[TARGET_FIELDS]", 1)
        self.assertEqual(
            [line for line in context.splitlines() if line.startswith("[")],
            ["[CONTEXT_BLOCKS]", "[earlier]", "[later]", "[unknown_a]", "[unknown_b]"],
        )
        self.assertIn("[Kh\u1ed1i \u1ee9ng vi\u00ean t\u1eeb M2: earlier, later, unknown_b, unknown_a]", fields)
        self.assertIn("[Kh\u1ed1i \u1ee9ng vi\u00ean t\u1eeb M2: earlier, unknown_a]", fields)
        self.assertEqual(retrieval.model_dump(), before)
