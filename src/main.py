"""Pipeline runner. Run from the workspace: python -m src.main --help."""

import argparse
import json
from pathlib import Path

from src.contract.models import DocumentInput, TargetSchema, PipelineResult
from src.modules.m1_document_processing.processor import process_document
from src.modules.m2_semantic_retriever.retriever import retrieve_fields
from src.modules.m3_llm_extractor.extractor import extract_fields
from src.modules.m4_grounding_verifier.validator import validate_fields, to_final


def run_pipeline(
    source: DocumentInput,
    schema: TargetSchema,
    *,
    top_k: int,
) -> PipelineResult:
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k must be a positive integer")
    document = process_document(source)
    retrieval = retrieve_fields(document, schema, top_k=top_k)
    extraction = extract_fields(document, schema, retrieval)
    validation = validate_fields(document, schema, extraction)
    return PipelineResult(validation=validation, final=to_final(validation, schema))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the KIE pipeline (module implementations TBD).")
    # chỉ giữ lại tham số: input doc path, input schema path, pipeline config path, modules output directory, output final path
    # parser.add_argument("--input", type=Path, required=True)
    # parser.add_argument("--input-type", choices=["pdf", "image"], required=True)
    # parser.add_argument("--document-id", required=True)
    # parser.add_argument("--mode", choices=["digital", "scanned", "auto"], required=True)
    # parser.add_argument("--schema", type=Path, required=True)
    # parser.add_argument("--top-k", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be positive")    
    source = DocumentInput(
        document_id=args.document_id,
        source_path=str(args.input),
        source_type=args.input_type,
        mode=args.mode,
    )
    schema = TargetSchema.model_validate_json(args.schema.read_text(encoding="utf-8"))
    try:
        result = run_pipeline(source, schema, top_k=args.top_k)
    except NotImplementedError as exc:
        parser.exit(2, f"{exc}\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result.final, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
