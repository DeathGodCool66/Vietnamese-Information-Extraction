"""Check window coverage and top-k selection over distinct parent sentences."""

import unittest
from functools import partial
from unittest.mock import patch

from src.contract.models import DocumentRepresentation, FieldSpec, RetrievalUnit, TargetSchema
from src.modules.m2_semantic_retriever.retriever import retrieve_fields, select_top_k
from src.modules.m2_semantic_retriever.window_scorer import (
    _window_texts,
    make_sentence_window_scorer,
)


class SentenceWindowTests(unittest.TestCase):
    def test_short_text_and_trailing_words_are_covered(self):
        text = "one two"
        self.assertEqual(_window_texts(text, window_size=3, stride=2), [text])
        self.assertEqual(
            _window_texts("one two three four five six seven eight", window_size=3, stride=2),
            ["one two three", "three four five", "five six seven", "six seven eight"],
        )

    def test_top_k_uses_best_window_but_returns_distinct_whole_sentences(self):
        document = DocumentRepresentation(document_id="doc", total_pages=1, lines={})
        field = FieldSpec(id="f", name="Field", description="Field example", type="string")
        schema = TargetSchema(schema_id="s", fields=[field])
        parents = [
            RetrievalUnit(id="a", text="one two three four five", line_ids=["p1_l1"]),
            RetrievalUnit(id="b", text="six seven eight", line_ids=["p1_l2"]),
            RetrievalUnit(id="c", text="nine ten", line_ids=["p1_l3"]),
        ]
        scores = {
            "a:window:1": 0.89, "a:window:2": 0.92,
            "b:window:1": 0.85, "c:window:1": 0.66,
        }
        with patch(
            "src.modules.m2_semantic_retriever.window_scorer.make_cosine_scorer",
            return_value=lambda field, window: scores[window.id],
        ) as prepare_cosine:
            result = retrieve_fields(
                document,
                schema,
                top_k=2,
                build_units=lambda document: parents,
                make_scorer=partial(make_sentence_window_scorer, window_size=3, stride=2),
                top_k_fn=select_top_k,
            )

        prepare_cosine.assert_called_once()
        self.assertEqual(list(result.retrieval_units.values()), parents)
        self.assertEqual(
            [(item.unit_id, item.rank, item.score) for item in result.results[0].evidence],
            [("a", 1, 0.92), ("b", 2, 0.85)],
        )
