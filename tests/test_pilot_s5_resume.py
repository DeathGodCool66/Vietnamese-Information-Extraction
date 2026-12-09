import contextlib
import io
import sys
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pipeline import pilot_s5
from src.contract.models import DocumentRepresentation, FieldSpec, TargetSchema


class PilotResumeTests(unittest.TestCase):
    def test_retries_failed_pairs_and_keeps_completed_pairs_on_resume(self):
        with TemporaryDirectory() as temporary:
            output = Path(temporary)
            case = pilot_s5.Case("C001", output / "sample.pdf", "digital", output / "labels.json")
            field = FieldSpec(id="document_number", name="Số ký hiệu", description="Số của văn bản", type="string")
            schema = TargetSchema(schema_id="S5", fields=[field])
            document = DocumentRepresentation(document_id="sample", total_pages=1, lines={})
            calls = Counter()

            def run(*args, modules_output_dir, **kwargs):
                variant = modules_output_dir.name
                calls[variant] += 1
                for name in pilot_s5.ARTIFACTS:
                    if variant == "hybrid" and calls[variant] == 1 and name == "m3.json":
                        raise RuntimeError("temporary provider failure")
                    pilot_s5.write_json(modules_output_dir / name, {})

            with (
                patch.object(pilot_s5, "process_document", return_value=document) as process,
                patch.object(pilot_s5, "run_pipeline", side_effect=run),
                patch.object(pilot_s5, "sleep"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                variants = ("baseline", "hybrid")
                self.assertEqual(pilot_s5.run_cases(output, schema, [case], variants, max_attempts=3), 0)
                self.assertEqual(pilot_s5.run_cases(output, schema, [case], variants, max_attempts=3), 0)

            self.assertEqual(calls, {"baseline": 1, "hybrid": 2})
            process.assert_called_once()
            failed = output / "attempts" / case.id / "hybrid" / "1"
            self.assertEqual(pilot_s5.read_json(failed / "run.json")["failed_stage"], "m3.json")
            self.assertTrue((failed / "m2.json").is_file())
            self.assertTrue(all(pilot_s5.completed(output / case.id / variant) for variant in variants))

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
