"""Public functions for m4_grounding_verifier; processing method is TBD."""

from src.contract.models import DocumentRepresentation, TargetSchema, ExtractionResult, ValidationResult, FinalOutput


def validate_fields(
    document: DocumentRepresentation,
    schema: TargetSchema,
    extraction: ExtractionResult,
) -> ValidationResult:
    raise NotImplementedError("M4: grounding and validation are not implemented yet.")


def to_final(
    validation: ValidationResult,
    schema: TargetSchema,
) -> FinalOutput:
    """Project validated fields to the dynamic target schema (TBD)."""
    raise NotImplementedError("Final output projection is not implemented yet.")
