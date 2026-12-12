import contextlib
import io
import sys
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pipeline import pilot_s5
from src.contract.models import FieldSpec, TargetSchema


class PilotResumeTests(unittest.TestCase):
    def test_retries_failed_pairs_and_keeps_completed_pairs_on_resume(self):
        with TemporaryDirectory() as temporary:
            output = Path(temporary)
            case = pilot_s5.Case("C001", output / "sample.pdf", "digital", output / "labels.json")
            field = FieldSpec(id="document_number", name="Số ký hiệu", description="Số của văn bản", type="string")
            schema = TargetSchema(schema_id="S5", fields=[field])
            calls = Counter()

            def run(*args, modules_output_dir, **kwargs):
                variant = modules_output_dir.parent.name
                self.assertEqual(modules_output_dir.name, case.id)
                self.assertEqual(set(kwargs), {"final_output", "checkpoint_stages", "metrics"})
                calls[variant] += 1
                for name in pilot_s5.ARTIFACTS:
                    if variant == "hybrid" and calls[variant] == 1 and name == "m3.json":
                        raise RuntimeError("temporary provider failure")
                    pilot_s5.write_json(modules_output_dir / name, {})

            with (
                patch.dict(pilot_s5.PIPELINES, {"baseline": run, "hybrid": run}),
                patch.object(pilot_s5, "sleep"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                variants = ("baseline", "hybrid")
                self.assertEqual(pilot_s5.run_cases(output, schema, [case], variants, max_attempts=3), 0)
                self.assertEqual(pilot_s5.run_cases(output, schema, [case], variants, max_attempts=3), 0)

            self.assertEqual(calls, {"baseline": 1, "hybrid": 2})
            failed = output / "attempts" / "hybrid" / case.id / "1"
            self.assertEqual(pilot_s5.read_json(failed / "run.json")["failed_stage"], "m3.json")
            self.assertTrue((failed / "m2.json").is_file())
            self.assertTrue(all(pilot_s5.completed(output / variant / case.id) for variant in variants))

    def test_resume_accepts_an_additional_pipeline_with_the_same_inputs(self):
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            dataset = base / "dataset"
            (dataset / "schemas").mkdir(parents=True)
            (dataset / "schemas" / "S5.json").write_text("{}", encoding="utf-8")
            pdf = dataset / "sample.pdf"
            pdf.write_bytes(b"sample")
            case = pilot_s5.Case("C001", pdf, "digital", dataset / "labels.json")
            output = base / "results"
            output.mkdir()

            with (
                patch.dict(pilot_s5.os.environ, {"GEMINI_API_KEY": "test-key"}),
                patch.object(pilot_s5.torch.cuda, "is_available", return_value=False),
                patch.object(pilot_s5, "get_device_name", return_value="cpu"),
                patch.object(pilot_s5, "select_paddleocr_device", return_value="cpu"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                pilot_s5.ensure_run_settings(output, dataset, [case], ("hybrid",))
                pilot_s5.ensure_run_settings(output, dataset, [case], ("hybrid", "block_qwen_reranker"))
                setup = pilot_s5.read_json(output / "setup.json")
                self.assertEqual(setup["variants"], ["hybrid", "block_qwen_reranker"])

                pdf.write_bytes(b"different PDF")
                with self.assertRaisesRegex(ValueError, "different inputs"):
                    pilot_s5.ensure_run_settings(output, dataset, [case], ("hybrid", "block_qwen_reranker"))

    def test_require_complete_defers_analysis_until_all_pairs_finish(self):
        with TemporaryDirectory() as temporary:
            output = Path(temporary) / "results"
            argv = ["pilot_s5", "--dataset", temporary, "--output-dir", str(output), "--require-complete"]
            with (
                patch.object(sys, "argv", argv),
                patch.object(pilot_s5, "load_cases", return_value=(None, [])),
                patch.object(pilot_s5, "ensure_run_settings"),
                patch.object(pilot_s5, "run_cases", return_value=1),
                patch.object(pilot_s5, "write_analysis") as analyze,
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as stopped,
            ):
                pilot_s5.main()
            self.assertEqual(stopped.exception.code, 1)
            analyze.assert_not_called()
