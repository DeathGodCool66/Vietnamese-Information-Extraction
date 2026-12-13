import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from scripts.test_s5 import token_usage_for_document
from src.main import PipelineMetrics
from src.modules.m3_llm_extractor import llm_client


class TokenUsageTests(unittest.TestCase):
    def summarize(self, calls, status="ok", interrupted=False):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            if interrupted:
                (root / "attempts" / "variant" / "case" / "1").mkdir(parents=True)
            return token_usage_for_document(
                root, "variant", "case", {"status": status, "m3_usage": calls}
            )

    def test_failed_request_then_success(self):
        metrics = PipelineMetrics()
        token = llm_client.token_usage_observer.set(metrics.record_m3_usage)
        self.addCleanup(llm_client.token_usage_observer.reset, token)
        usage = SimpleNamespace(prompt_token_count=1728, total_token_count=1814)
        with patch.object(llm_client.genai, "Client") as client, patch.object(llm_client.time, "sleep"):
            generate = client.return_value.__enter__.return_value.models.generate_content
            generate.side_effect = [
                llm_client.APIError(503, {"error": {"message": "Unavailable"}}),
                SimpleNamespace(text="{}", usage_metadata=usage),
            ]
            self.assertEqual(llm_client.call_llm_flash_lite("prompt", api_key="mock"), "{}")
        self.assertEqual([c["succeeded"] for c in metrics.m3_usage], [False, True])
        self.assertEqual(metrics.sum_m3_usage("prompt_tokens"), 1728)
        self.assertEqual(metrics.sum_m3_usage("total_tokens"), 1814)
        self.assertEqual(self.summarize(metrics.m3_usage)["m3_calls"], 2)

    def test_legacy_completed_run(self):
        calls = [{"prompt_tokens": None, "total_tokens": None},
                 {"prompt_tokens": 1728, "total_tokens": 1814}]
        result = self.summarize(calls)
        self.assertEqual((result["m3_prompt_tokens"], result["m3_total_tokens"]), (1728, 1814))
        self.assertIsNone(self.summarize(calls, status="failed")["m3_total_tokens"])
        self.assertIsNone(self.summarize(calls, interrupted=True)["m3_prompt_tokens"])
        self.assertIsNone(self.summarize([])["m3_total_tokens"])

    def test_missing_successful_usage_stays_unknown(self):
        metrics = PipelineMetrics()
        metrics.record_m3_usage(None, None, False)
        self.assertEqual(metrics.sum_m3_usage("total_tokens"), 0)
        metrics.record_m3_usage(10, None, True)
        metrics.record_m3_usage(20, 30, True)
        self.assertEqual(metrics.sum_m3_usage("prompt_tokens"), 30)
        self.assertIsNone(metrics.sum_m3_usage("total_tokens"))
        result = self.summarize(metrics.m3_usage)
        self.assertIsNone(result["m3_total_tokens"])
        self.assertEqual(result["m3_prompt_tokens"], 30)
        self.assertEqual(result["m3_calls_without_total_tokens"], 1)
