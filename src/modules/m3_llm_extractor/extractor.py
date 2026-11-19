"""Public functions for m3_llm_extractor; processing method is TBD."""

from src.contract.models import DocumentRepresentation, TargetSchema, RetrievalResult, ExtractionResult


def extract_fields(
    document: DocumentRepresentation,
    schema: TargetSchema,
    retrieval: RetrievalResult,
) -> ExtractionResult:
    raise NotImplementedError("M3: LLM extraction is not implemented yet.")
