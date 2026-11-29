import json
import os
import unittest
from unittest.mock import patch

import httpx
from google import genai

from src.contract.models import (
    CandidateEvidence,
    ExtractionResult,
    FieldRetrieval,
    FieldSpec,
    RetrievalResult,
    RetrievalUnit,
    TargetSchema,
)
from src.modules.m4_grounding_verifier import gemini
from src.modules.m4_grounding_verifier.gemini import create_gemini_client, make_gemini_corrector
from src.modules.m4_grounding_verifier.validator import validate_and_correct_fields, validate_field


class GeminiCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.spec = FieldSpec(id="pages", name="Pages", description="Page count", type="number")
        self.field = validate_field(None, self.spec)
        self.evidence = ("The document has 4 pages.", "The appendix has 2 pages.")
        self.schema = TargetSchema(schema_id="test", fields=[self.spec])
        self.extraction = ExtractionResult(document_id="doc", schema_id="test", fields=[])
        self.retrieval = RetrievalResult(
            document_id="doc",
            schema_id="test",
            retrieval_units={"u1": RetrievalUnit(id="u1", text=self.evidence[0], line_ids=["line1"])},
            results=[
                FieldRetrieval(field_id="pages", evidence=[CandidateEvidence(unit_id="u1", rank=1, score=None)]),
            ],
        )

    def client_with_transport(self, handler):
        http_client = httpx.Client(transport=httpx.MockTransport(handler))
        self.addCleanup(http_client.close)
        client_constructor = genai.Client

        def mock_transport_client(**kwargs):
            kwargs["http_options"].httpx_client = http_client
            return client_constructor(**kwargs)

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "offline-test-key"}),
            patch.object(genai, "Client", side_effect=mock_transport_client),
        ):
            return create_gemini_client()

    @staticmethod
    def response(text):
        return httpx.Response(
            200,
            json={
                "id": "offline-test",
                "status": "completed",
                "steps": [{"type": "model_output", "content": [{"type": "text", "text": text}]}],
            },
        )

    def test_each_callback_uses_only_its_selected_model(self):
        models = (gemini.DEFAULT_GEMINI_MODEL, "gemini-3.6-flash")
        requests = []

        def handle(request):
            self.assertTrue(request.url.path.endswith("/interactions"))
            requests.append(json.loads(request.content))
            return self.response('{"pages": 4}')

        with self.client_with_transport(handle) as client:
            correctors = [make_gemini_corrector(client, model=model) for model in models]
            for correct_fn in correctors:
                self.assertEqual(correct_fn(self.field, self.spec, self.evidence).value, 4)

        self.assertEqual([request["model"] for request in requests], list(models))
        for request in requests:
            prompt = json.loads(request["input"])
            self.assertEqual(prompt["evidence"], list(self.evidence))
            self.assertEqual(prompt["validation"]["messages"], self.field.messages)
            self.assertEqual(request["response_format"]["schema"]["required"], ["pages"])

    def test_quota_and_overload_consume_only_the_configured_m4_attempts(self):
        requests = []
        statuses = iter([429, 503])

        def handle(request):
            requests.append(json.loads(request.content)["model"])
            code = next(statuses)
            return httpx.Response(code, json={"error": {"code": code, "message": "Unavailable"}})

        selected_model = "gemini-3.8-flash"
        with self.client_with_transport(handle) as client, self.assertLogs(level="WARNING") as logs:
            result = validate_and_correct_fields(
                self.retrieval,
                self.schema,
                self.extraction,
                correct_fn=make_gemini_corrector(client, model=selected_model),
                max_rounds=2,
            )

        self.assertEqual(requests, [selected_model, selected_model])
        self.assertIn("HTTP 429", logs.output[0])
        self.assertIn("HTTP 503", logs.output[1])
        self.assertEqual(result.validation.fields[0].status, "missing")
        self.assertEqual(result.final, {"pages": None})

    def test_validator_uses_flash_lite_callback_by_default(self):
        models = []

        def handle(request):
            models.append(json.loads(request.content)["model"])
            return self.response('{"pages": 4}')

        with patch.object(gemini, "create_gemini_client", return_value=self.client_with_transport(handle)):
            result = validate_and_correct_fields(self.retrieval, self.schema, self.extraction)

        self.assertEqual(models, ["gemini-3.5-flash-lite"])
        self.assertEqual(result.final, {"pages": 4})

    def test_explicit_null_is_a_correction_and_invalid_responses_are_not(self):
        responses = iter(['{"pages":null}', '{"other":4}', '{"pages":true}', 'bad JSON'])
        with self.client_with_transport(lambda _: self.response(next(responses))) as client:
            correct_fn = make_gemini_corrector(client)
            self.assertIsNone(correct_fn(self.field, self.spec, ()))
            result = correct_fn(self.field, self.spec, self.evidence)
            self.assertEqual(result.field_id, "pages")
            self.assertIsNone(result.value)
            for _ in range(3):
                self.assertIsNone(correct_fn(self.field, self.spec, self.evidence))
