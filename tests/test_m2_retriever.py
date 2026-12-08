"""Regression tests for M2's interchangeable operations."""

import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.contract.models import DocumentRepresentation, FieldSpec, SourceLine, TargetSchema
from src.modules.m2_semantic_retriever import retriever


def make_document(*texts: str) -> DocumentRepresentation:
    lines = {}
    for order, text in enumerate(texts, start=1):
        line_id = f"p1_l{order}"
        lines[line_id] = SourceLine(
            id=line_id,
            page=1,
            text=text,
            bbox=[0.1, order / 10, 0.7, order / 10 + 0.02],
            reading_order=order,
            ocr_confidence=None,
        )
    return DocumentRepresentation(
        document_id="fixture",
        total_pages=1,
        lines=dict(reversed(list(lines.items()))),
    )


class RetrieverStrategyTests(unittest.TestCase):
    def test_baseline_compares_one_unit_per_line_with_fixed_top_k(self):
        document = make_document("First line", "Second line", "Third line")
        schema = TargetSchema(
            schema_id="baseline",
            fields=[
                FieldSpec(id="one", name="One", description="First field", type="string"),
                FieldSpec(id="two", name="Two", description="Second field", type="string"),
            ],
        )
        model = Mock()
        similarities = np.array([[0.4, 0.4, -0.3], [-0.3, -0.4, -0.5]])
        with (
            patch.object(retriever, "get_bi_encoder", return_value=model),
            patch.object(retriever, "segment_vietnamese_text", side_effect=lambda text: text),
            patch.object(retriever.util, "cos_sim", return_value=similarities),
        ):
            result = retriever.retrieve_fields(
                document,
                schema,
                top_k=2,
                build_units=retriever.build_line_units,
                make_scorer=retriever.make_cosine_scorer,
                top_k_fn=retriever.select_top_k,
            )

        self.assertEqual(
            [unit.line_ids for unit in result.retrieval_units.values()],
            [["p1_l1"], ["p1_l2"], ["p1_l3"]],
        )
        self.assertEqual(
            [[(item.unit_id, item.rank, item.score) for item in field.evidence]
             for field in result.results],
            [
                [("ru_p1_l1", 1, 0.4), ("ru_p1_l2", 2, 0.4)],
                [("ru_p1_l1", 1, -0.3), ("ru_p1_l2", 2, -0.4)],
            ],
        )
        self.assertEqual(model.encode.call_count, 2)

    def test_percentile_selection_keeps_ties_at_the_cutoff(self):
        document = make_document("one", "two", "three", "four", "five")
        units = retriever.build_line_units(document)
        field = FieldSpec(id="field", name="Field", description="Example", type="string")
        score = Mock(side_effect=[-3.0, 1.0, 0.0, 1.0, 2.0])

        selected = retriever.select_percentile_k(
            field, units, score_fn=score, top_k=1, percentile=50,
        )

        self.assertEqual(selected, [(4, 2.0), (1, 1.0), (3, 1.0)])
        self.assertEqual(score.call_count, len(units))

    def test_custom_scorer_still_uses_default_hybrid_selection(self):
        document = make_document(
            "\u0110i\u1ec1u 1. First",
            "\u0110i\u1ec1u 2. Second",
            "\u0110i\u1ec1u 3. Third",
        )
        schema = TargetSchema(
            schema_id="custom",
            fields=[
                FieldSpec(id="plain", name="Plain", description="Ordinary field", type="string"),
                FieldSpec(id="article_count", name="Count", description="Article count", type="number"),
            ],
        )
        score = Mock(side_effect=[0.17, 0.15, 0.19])
        make_scorer = Mock(return_value=score)

        result = retriever.retrieve_fields(
            document,
            schema,
            top_k=1,
            build_units=retriever.build_line_units,
            make_scorer=make_scorer,
        )

        make_scorer.assert_called_once()
        self.assertEqual([call.args[0].id for call in score.call_args_list], ["plain"] * 3)
        self.assertEqual(result.results[0].evidence, [])
        self.assertEqual(
            [item.unit_id for item in result.results[1].evidence],
            ["ru_p1_l1", "ru_p1_l2", "ru_p1_l3"],
        )
