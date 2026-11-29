"""Run the KIE pipeline and export each stage as JSON."""

import argparse
import json
from contextlib import ExitStack
from pathlib import Path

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
from src.modules.m4_grounding_verifier.gemini import (
    DEFAULT_GEMINI_MODEL,
    MissingGeminiAPIKey,
    create_gemini_client,
    make_gemini_corrector,
)
from src.modules.m4_grounding_verifier.validator import (
    CorrectionFunction,
    gemini_correct_fn,
    validate_and_correct_fields,
)

DEFAULT_TOP_K = 5


def _module_outputs(
    schema: TargetSchema,
    document: DocumentRepresentation,
    retrieval: RetrievalResult,
    extraction: ExtractionResult,
    result: PipelineResult,
) -> dict[str, dict]:
    """Add missing content to retrieval references for JSON export."""
    m1 = document.model_dump(mode="json")
    m2 = retrieval.model_dump(mode="json")
    m3 = extraction.model_dump(mode="json")
    m4 = result.model_dump(mode="json")

    field_specs = {field.id: field.model_dump(mode="json") for field in schema.fields}
    units = m2["retrieval_units"]

    for field in m2["results"]:
        field["field_spec"] = field_specs.get(field["field_id"])
        for candidate in field["evidence"]:
            candidate["unit_text"] = units[candidate["unit_id"]]["text"]

    return {"m1.json": m1, "m2.json": m2, "m3.json": m3, "m4.json": m4}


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
) -> PipelineResult:
    """Run M1–M4 and optionally write their results and the final output."""
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k must be a positive integer")

    document = process_document(source)
    retrieval = retrieve_fields(document, schema, top_k=top_k)
    extraction = extract_fields(schema, retrieval)
    result = validate_and_correct_fields(retrieval, schema, extraction, correct_fn=correct_fn)

    outputs: list[tuple[Path, object]] = []
    if modules_output_dir is not None:
        snapshots = _module_outputs(schema, document, retrieval, extraction, result)
        outputs.extend((modules_output_dir / name, data) for name, data in snapshots.items())
    if final_output is not None:
        outputs.append((final_output, result.final))
    if outputs:
        _write_json_outputs(outputs)

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the KIE pipeline and write JSON output.")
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
        with ExitStack() as stack:
            correct_fn: CorrectionFunction | None = None
            try:
                client = stack.enter_context(create_gemini_client())
            except MissingGeminiAPIKey:
                if args.m4_gemini is not None:
                    raise
            else:
                model = DEFAULT_GEMINI_MODEL if args.m4_gemini is None else args.m4_gemini
                correct_fn = make_gemini_corrector(client, model=model)
            run_pipeline(
                source,
                schema,
                modules_output_dir=args.modules_output_dir,
                final_output=args.output,
                correct_fn=correct_fn,
            )
    except (OSError, ValueError, NotImplementedError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
