"""Public functions for validation and correction."""

from collections.abc import Callable

from src.contract.models import (
    ExtractedField,
    ExtractionResult,
    FieldSpec,
    FinalOutput,
    PipelineResult,
    RetrievalResult,
    TargetSchema,
    ValidatedField,
    ValidationResult,
)


CorrectionFunction = Callable[
    [ValidatedField, FieldSpec, tuple[str, ...]],
    ExtractedField | None,
]


def validate_field(
    extracted: ExtractedField | None,
    spec: FieldSpec,
) -> ValidatedField:
    """Validate one extracted field against its schema definition."""
    if extracted is None:
        return ValidatedField(
            field_id=spec.id,
            value=None,
            status="missing",
            messages=["Field is missing from the extraction."],
        )

    value = extracted.value
    if spec.type == "string":
        matches_type = isinstance(value, str)
    else:
        matches_type = type(value) in (int, float)

    if value is None or matches_type:
        return ValidatedField(field_id=spec.id, value=value, status="ok", messages=[])

    return ValidatedField(
        field_id=spec.id,
        value=value,
        status="invalid",
        messages=[f"Expected {spec.type}, got {type(value).__name__}."],
    )


def correct_field(
    field: ValidatedField,
    spec: FieldSpec,
    unit_texts: tuple[str, ...] = (),
    *,
    correct_fn: CorrectionFunction | None = None,
) -> ExtractedField | None:
    """Request one correction and accept only a response for the requested field."""
    if correct_fn is None:
        return None

    corrected = correct_fn(field, spec, unit_texts)
    if corrected is not None and corrected.field_id == spec.id:
        return corrected
    return None


def validate_and_correct_fields(
    retrieval: RetrievalResult,
    schema: TargetSchema,
    extraction: ExtractionResult,
    *,
    correct_fn: CorrectionFunction | None = None,
    max_rounds: int = 2,
) -> PipelineResult:
    """Validate in schema order and retry each unresolved field independently.

    Each field gets up to max_rounds calls to correct_fn. A missing or unrelated
    correction response consumes an attempt and preserves the current validation.
    """
    if type(max_rounds) is not int or max_rounds < 0:
        raise ValueError("max_rounds must be a non-negative integer")

    extracted_by_id = {field.field_id: field for field in extraction.fields}
    evidence_by_id = {result.field_id: result.evidence for result in retrieval.results}
    validated_fields: list[ValidatedField] = []

    for spec in schema.fields:
        field = validate_field(extracted_by_id.get(spec.id), spec)
        if field.status != "ok" and correct_fn is not None and max_rounds > 0:
            candidates = sorted(evidence_by_id.get(spec.id, ()), key=lambda candidate: candidate.rank)
            unit_texts = tuple(retrieval.retrieval_units[candidate.unit_id].text for candidate in candidates)

            for _ in range(max_rounds):
                corrected = correct_field(field, spec, unit_texts, correct_fn=correct_fn)
                if corrected is None:
                    continue

                field = validate_field(corrected, spec)
                if field.status == "ok":
                    break

        validated_fields.append(field)

    validation = ValidationResult(
        document_id=retrieval.document_id,
        schema_id=schema.schema_id,
        status="ok" if all(field.status == "ok" for field in validated_fields) else "failed",
        fields=validated_fields,
    )
    final: FinalOutput = {
        field.field_id: field.value if field.status == "ok" else None
        for field in validated_fields
    }
    return PipelineResult(validation=validation, final=final)
