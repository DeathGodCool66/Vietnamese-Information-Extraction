import unittest
from unittest.mock import Mock

from src.contract.models import (
    CandidateEvidence,
    ExtractedField,
    ExtractionResult,
    FieldRetrieval,
    FieldSpec,
    RetrievalResult,
    RetrievalUnit,
    TargetSchema,
)
from src.modules.m4_grounding_verifier.validator import (
    validate_and_correct_fields,
    validate_field,
)


class M4ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.schema = TargetSchema(
            schema_id="decision",
            fields=[
                FieldSpec(id="number", name="Number", description="Document number", type="string"),
                FieldSpec(id="amount", name="Amount", description="Approved amount", type="number"),
                FieldSpec(id="pages", name="Pages", description="Total pages", type="number"),
                FieldSpec(id="signer", name="Signer", description="Name of signer", type="string"),
            ],
        )
        self.retrieval = RetrievalResult(
            document_id="doc-1",
            schema_id=self.schema.schema_id,
            retrieval_units={
                "u1": RetrievalUnit(id="u1", text="Approved amount: 12.5", line_ids=["l1"]),
                "u2": RetrievalUnit(id="u2", text="Previous amount: 10", line_ids=["l2"]),
                "u3": RetrievalUnit(id="u3", text="Total pages: 3", line_ids=["l3"]),
            },
            results=[
                FieldRetrieval(
                    field_id="amount",
                    evidence=[
                        CandidateEvidence(unit_id="u2", rank=2, score=None),
                        CandidateEvidence(unit_id="u1", rank=1, score=None),
                    ],
                ),
                FieldRetrieval(
                    field_id="pages",
                    evidence=[CandidateEvidence(unit_id="u3", rank=1, score=None)],
                ),
            ],
        )
        self.extraction = ExtractionResult(
            document_id=self.retrieval.document_id,
            schema_id=self.schema.schema_id,
            fields=[
                ExtractedField(field_id="extra", value="outside the schema"),
                ExtractedField(field_id="signer", value=None),
                ExtractedField(field_id="amount", value="12.5"),
                ExtractedField(field_id="number", value="123/QD"),
            ],
        )

    def test_validate_field_checks_schema_type(self):
        number_spec, amount_spec, *_ = self.schema.fields
        result = validate_field(ExtractedField(field_id="number", value=123), number_spec)
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.messages, ["Expected string, got int."])

        for value in (0, 12.5, None):
            with self.subTest(value=value):
                result = validate_field(ExtractedField(field_id="amount", value=value), amount_spec)
                self.assertEqual(result.status, "ok")
                self.assertEqual(result.value, value)
                self.assertEqual(result.messages, [])

    def test_validation_only_uses_schema_and_distinguishes_missing_from_explicit_null(self):
        result = validate_and_correct_fields(
            self.retrieval, self.schema, self.extraction, correct_fn=None,
        )

        fields = result.validation.fields
        self.assertEqual([field.field_id for field in fields], ["number", "amount", "pages", "signer"])
        self.assertEqual([field.status for field in fields], ["ok", "invalid", "missing", "ok"])
        self.assertEqual(fields[1].value, "12.5")
        self.assertEqual(fields[1].messages, ["Expected number, got str."])
        self.assertTrue(fields[2].messages)
        self.assertEqual(fields[3].messages, [])
        self.assertEqual(result.validation.status, "failed")
        self.assertEqual(result.validation.document_id, self.retrieval.document_id)
        self.assertEqual(result.validation.schema_id, self.schema.schema_id)
        self.assertEqual(list(result.final), [field.field_id for field in fields])
        self.assertEqual(result.final, {"number": "123/QD", "amount": None, "pages": None, "signer": None})

    def test_repairs_one_field_at_a_time_with_ranked_context(self):
        correct_fn = Mock(side_effect=[
            ExtractedField(field_id="amount", value=12.5),
            ExtractedField(field_id="pages", value=3),
        ])

        result = validate_and_correct_fields(
            self.retrieval, self.schema, self.extraction, correct_fn=correct_fn,
        )

        self.assertEqual(correct_fn.call_count, 2)
        (amount, amount_spec, amount_texts), (pages, pages_spec, pages_texts) = (
            call.args for call in correct_fn.call_args_list
        )
        self.assertEqual(amount_spec, self.schema.fields[1])
        self.assertEqual(amount.messages, ["Expected number, got str."])
        self.assertEqual(amount_texts, ("Approved amount: 12.5", "Previous amount: 10"))
        self.assertEqual(pages_spec, self.schema.fields[2])
        self.assertEqual(pages.status, "missing")
        self.assertTrue(pages.messages)
        self.assertEqual(pages_texts, ("Total pages: 3",))
        self.assertEqual(result.validation.status, "ok")
        self.assertEqual(result.final, {"number": "123/QD", "amount": 12.5, "pages": 3, "signer": None})

    def test_each_field_has_its_own_retry_limit_and_last_attempt_is_validated(self):
        correct_fn = Mock(side_effect=[
            ExtractedField(field_id="amount", value="still wrong"),
            ExtractedField(field_id="amount", value=12.5),
            ExtractedField(field_id="pages", value="3"),
            ExtractedField(field_id="pages", value=3),
        ])

        result = validate_and_correct_fields(
            self.retrieval, self.schema, self.extraction,
            correct_fn=correct_fn, max_rounds=2,
        )

        attempts = [call.args for call in correct_fn.call_args_list]
        self.assertEqual([spec.id for _, spec, _ in attempts], ["amount", "amount", "pages", "pages"])
        self.assertEqual(attempts[1][0].value, "still wrong")
        self.assertEqual(attempts[2][0].status, "missing")
        self.assertEqual(attempts[3][0].status, "invalid")
        self.assertEqual(attempts[3][0].messages, ["Expected number, got str."])
        self.assertEqual(attempts[3][2], attempts[2][2])
        self.assertEqual(result.validation.status, "ok")
        self.assertEqual(result.final, {"number": "123/QD", "amount": 12.5, "pages": 3, "signer": None})

    def test_exhausted_repairs_keep_validation_details_and_export_null(self):
        correct_fn = Mock(side_effect=[
            ExtractedField(field_id="amount", value="still wrong"),
            ExtractedField(field_id="number", value="unexpected replacement"),
        ])

        result = validate_and_correct_fields(
            self.retrieval, self.schema, self.extraction,
            correct_fn=correct_fn, max_rounds=1,
        )

        self.assertEqual(correct_fn.call_count, 2)
        amount, pages = result.validation.fields[1:3]
        self.assertEqual(amount.status, "invalid")
        self.assertEqual(amount.value, "still wrong")
        self.assertTrue(amount.messages)
        self.assertEqual(pages.status, "missing")
        self.assertTrue(pages.messages)
        self.assertEqual(result.validation.status, "failed")
        self.assertEqual(result.final["number"], "123/QD")
        self.assertIsNone(result.final["amount"])
        self.assertIsNone(result.final["pages"])

    def test_zero_round_limit_skips_configured_correction(self):
        correct_fn = Mock()

        result = validate_and_correct_fields(
            self.retrieval, self.schema, self.extraction,
            correct_fn=correct_fn, max_rounds=0,
        )

        correct_fn.assert_not_called()
        self.assertEqual(result.validation.status, "failed")
        self.assertIsNone(result.final["amount"])
        self.assertIsNone(result.final["pages"])
