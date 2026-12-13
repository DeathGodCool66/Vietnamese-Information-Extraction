"""Run the KIE pipeline and export each stage as JSON."""

import argparse
import json
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from time import perf_counter
from typing import Protocol

import torch

from src.contract.models import (
    DocumentInput,
    DocumentRepresentation,
    ExtractionResult,
    PipelineResult,
    RetrievalResult,
    TargetSchema,
)
from src.modules.m1_document_processing.processor import process_document
from src.modules.m2_semantic_retriever.retriever import retrieve_fields
from src.modules.m3_llm_extractor.extractor import extract_fields
from src.modules.m3_llm_extractor.llm_client import token_usage_observer
from src.modules.m4_grounding_verifier.gemini import (
    DEFAULT_GEMINI_MODEL,
    create_gemini_client,
    make_gemini_corrector,
)
from src.modules.m4_grounding_verifier.validator import (
    CorrectionFunction,
    gemini_correct_fn,
    validate_and_correct_fields,
)

DEFAULT_TOP_K = 5


def sum_token_usage(calls: list[dict[str, int | None]], key: str) -> int | None:
    """Count failed requests as zero; never impute missing usage on a successful call."""
    if not calls:
        return None
    total = 0
    for call in calls:
        if call.get("succeeded") is False:
            continue
        value = call.get(key)
        if value is None:
            return None
        total += value
    return total


@dataclass
class PipelineMetrics:
    before_extraction: Callable[[], None] | None = None
    m1_seconds: float | None = None
    m2_seconds: float | None = None
    m3_seconds: float | None = None
    m4_seconds: float | None = None
    pipeline_seconds: float | None = None
    runner_wait_seconds: float = 0.0
    m3_usage: list[dict[str, int | None]] = field(default_factory=list)

    def record_m3_usage(
        self, prompt_tokens: int | None, total_tokens: int | None, succeeded: bool = True
    ) -> None:
        self.m3_usage.append({
            "prompt_tokens": prompt_tokens, "total_tokens": total_tokens, "succeeded": succeeded,
        })

    def sum_m3_usage(self, key: str) -> int | None:
        return sum_token_usage(self.m3_usage, key)


class RetrieveFunction(Protocol):
    def __call__(
        self, document: DocumentRepresentation, schema: TargetSchema, *, top_k: int
    ) -> RetrievalResult:
        ...


def _retrieval_output(schema: TargetSchema, retrieval: RetrievalResult) -> dict:
    """Add content to retrieval references for JSON export."""
    m2 = retrieval.model_dump(mode="json")

    field_specs = {field.id: field.model_dump(mode="json") for field in schema.fields}
    units = m2["retrieval_units"]

    for field in m2["results"]:
        field["field_spec"] = field_specs.get(field["field_id"])
        for candidate in field["evidence"]:
            candidate["unit_text"] = units[candidate["unit_id"]]["text"]

    return m2


def _write_json_outputs(outputs: list[tuple[Path, object]]) -> None:
    paths = [path.resolve() for path, _ in outputs]
    if len(paths) != len(set(paths)):
        raise ValueError("Final output and module outputs must use distinct paths.")
    for path, _ in outputs:
        if path.exists():
            raise FileExistsError(f"Output file already exists: {path}")

    payloads = [
        (path, json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
        for path, data in outputs
    ]
    created: list[Path] = []
    try:
        for path, payload in payloads:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                created.append(path)
                stream.write(payload)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def run_pipeline(
    source: DocumentInput,
    schema: TargetSchema,
    *,
    top_k: int = DEFAULT_TOP_K,
    modules_output_dir: Path | None = None,
    final_output: Path | None = None,
    correct_fn: CorrectionFunction | None = gemini_correct_fn,
    retrieve_fn: RetrieveFunction = retrieve_fields,
    process_fn: Callable[[DocumentInput], DocumentRepresentation] = process_document,
    extract_fn: Callable[[TargetSchema, RetrievalResult], ExtractionResult] = extract_fields,
    checkpoint_stages: bool = False,
    metrics: PipelineMetrics | None = None,
) -> PipelineResult:
    """Run M1–M4 and optionally write their results and the final output."""
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k must be a positive integer")

    if checkpoint_stages and modules_output_dir is None:
        raise ValueError("checkpoint_stages requires modules_output_dir")

    outputs: list[tuple[Path, object]] = []

    def record_stage(name: str, data: dict) -> None:
        if modules_output_dir is None:
            return
        output = (modules_output_dir / name, data)
        if checkpoint_stages:
            _write_json_outputs([output])
        else:
            outputs.append(output)

    started = pipeline_started = perf_counter()
    document = process_fn(source)
    if metrics is not None:
        metrics.m1_seconds = round(perf_counter() - started, 6)
    if modules_output_dir is not None:
        record_stage("m1.json", document.model_dump(mode="json"))

    measure_cuda = metrics is not None and torch.cuda.is_available()
    if measure_cuda:
        torch.cuda.synchronize()
    started = perf_counter()
    retrieval = retrieve_fn(document, schema, top_k=top_k)
    if measure_cuda:
        torch.cuda.synchronize()
    if metrics is not None:
        metrics.m2_seconds = round(perf_counter() - started, 6)
    if modules_output_dir is not None:
        record_stage("m2.json", _retrieval_output(schema, retrieval))

    if metrics is None:
        extraction = extract_fn(schema, retrieval)
    else:
        if metrics.before_extraction is not None:
            wait_started = perf_counter()
            metrics.before_extraction()
            metrics.runner_wait_seconds = perf_counter() - wait_started
        observer = token_usage_observer.set(metrics.record_m3_usage)
        started = perf_counter()
        try:
            extraction = extract_fn(schema, retrieval)
        finally:
            metrics.m3_seconds = round(perf_counter() - started, 6)
            token_usage_observer.reset(observer)
    if modules_output_dir is not None:
        record_stage("m3.json", extraction.model_dump(mode="json"))
    started = perf_counter()
    result = validate_and_correct_fields(retrieval, schema, extraction, correct_fn=correct_fn)
    if metrics is not None:
        finished = perf_counter()
        metrics.m4_seconds = round(finished - started, 6)
        metrics.pipeline_seconds = round(finished - pipeline_started - metrics.runner_wait_seconds, 6)
    if modules_output_dir is not None:
        record_stage("m4.json", result.model_dump(mode="json"))

    if final_output is not None:
        outputs.append((final_output, result.final))
    if outputs:
        _write_json_outputs(outputs)

    return result


def main(
    *,
    run_fn: Callable[..., PipelineResult] | None = None,
    retrieve_fn: RetrieveFunction = retrieve_fields,
    description: str = "Run the KIE pipeline and write JSON output.",
) -> None:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--schema", type=Path, required=True, help="Target schema JSON file.")
    parser.add_argument("--doc", type=Path, required=True, help="Input document.")
    parser.add_argument(
        "--modules-output-dir",
        type=Path,
        required=True,
        help="Directory for m1.json, m2.json, m3.json, and m4.json.",
    )
    parser.add_argument("--output", type=Path, required=True, help="Final IE result JSON file.")
    parser.add_argument(
        "--m4-gemini",
        nargs="?",
        const=DEFAULT_GEMINI_MODEL,
        metavar="MODEL",
        help=f"Select the M4 Gemini model (default: {DEFAULT_GEMINI_MODEL}).",
    )
    args = parser.parse_args()

    try:
        if not args.doc.is_file():
            raise FileNotFoundError(f"Input document not found: {args.doc}")
        source = DocumentInput(document_id=args.doc.stem, source_path=str(args.doc))
        schema = TargetSchema.model_validate_json(args.schema.read_text(encoding="utf-8-sig"))
        run = run_fn if run_fn is not None else partial(run_pipeline, retrieve_fn=retrieve_fn)
        with ExitStack() as stack:
            if args.m4_gemini is not None:
                client = stack.enter_context(create_gemini_client())
                run = partial(run, correct_fn=make_gemini_corrector(client, model=args.m4_gemini))
            run(
                source,
                schema,
                modules_output_dir=args.modules_output_dir,
                final_output=args.output,
            )
    except (OSError, ValueError, NotImplementedError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
