"""Public functions for m2_semantic_retriever; processing method is TBD."""

from src.contract.models import DocumentRepresentation, TargetSchema, RetrievalResult


def retrieve_fields(
    document: DocumentRepresentation,
    schema: TargetSchema,
    *,
    top_k: int,
) -> RetrievalResult:
    raise NotImplementedError("M2: field-guided retrieval is not implemented yet.")
