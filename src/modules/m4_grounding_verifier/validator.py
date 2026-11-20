"""Public functions for validation and correction."""

from src.contract.models import (
    ExtractedField,
    ExtractionResult,
    FieldSpec,
    FinalOutput,
    RetrievalResult,
    TargetSchema,
    ValidatedField,
    ValidationResult,
    PipelineResult,
)


def validate_field(
    extracted: ExtractedField,
    spec: FieldSpec,
) -> ValidatedField:
    """Validate one extracted field against its schema definition."""
    raise NotImplementedError("M4: field validation is not implemented yet.")


def correct_field(field: ValidatedField, spec: FieldSpec) -> ExtractedField:
    """Prepare a corrected extraction using the field definition and validation feedback."""
    raise NotImplementedError("M4: field correction is not implemented yet.")


def validate_and_correct_fields(
    retrieval: RetrievalResult,
    schema: TargetSchema,
    extraction: ExtractionResult,
) -> PipelineResult:
    """Coordinate rounds of validation and correction.
    Define fallbacks in case correction fails.

    """
    raise NotImplementedError("M4: validation and correction are not implemented yet.")