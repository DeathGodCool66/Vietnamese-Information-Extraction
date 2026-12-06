"""Shared input/output models. Cross-object contract checks remain TODO."""

from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, model_validator

NonEmpty: TypeAlias = Annotated[str, Field(min_length=1)]
PositiveInt: TypeAlias = Annotated[int, Field(ge=1)]
BBox: TypeAlias = Annotated[list[float], Field(min_length=4, max_length=4)]
Confidence: TypeAlias = Annotated[float, Field(ge=0.0, le=1.0)]
FieldType: TypeAlias = Literal["string", "number"]
Value: TypeAlias = StrictStr | StrictInt | StrictFloat | None
FinalOutput: TypeAlias = dict[str, Value]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class FieldSpec(ContractModel):
    id: NonEmpty
    name: NonEmpty
    description: NonEmpty
    type: FieldType


class TargetSchema(ContractModel):
    schema_id: NonEmpty
    fields: list[FieldSpec] = Field(min_length=1)


class DocumentInput(ContractModel):
    document_id: NonEmpty
    source_path: NonEmpty


class SourceLine(ContractModel):
    id: NonEmpty
    page: PositiveInt
    text: NonEmpty
    bbox: BBox
    reading_order: PositiveInt
    ocr_confidence: Confidence | None


class DocumentRepresentation(ContractModel):
    document_id: NonEmpty
    total_pages: PositiveInt
    lines: dict[NonEmpty, SourceLine]

    @model_validator(mode="after")
    def check_mapping_ids(self) -> "DocumentRepresentation":
        for key, line in self.lines.items():
            if key != line.id:
                raise ValueError(f"Mapping key {key!r} differs from id {line.id!r}")
        return self


class RetrievalUnit(ContractModel):
    id: NonEmpty
    text: NonEmpty
    line_ids: list[NonEmpty] = Field(min_length=1)
    reading_order: PositiveInt | None = None  # Document-wide order of the unit's start.


class CandidateEvidence(ContractModel):
    unit_id: NonEmpty
    rank: PositiveInt
    score: float | None


class FieldRetrieval(ContractModel):
    field_id: NonEmpty
    evidence: list[CandidateEvidence]


class RetrievalResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    retrieval_units: dict[NonEmpty, RetrievalUnit]
    results: list[FieldRetrieval]

    @model_validator(mode="after")
    def check_retrieval_units(self) -> "RetrievalResult":
        for key, unit in self.retrieval_units.items():
            if key != unit.id:
                raise ValueError(f"Mapping key {key!r} differs from id {unit.id!r}")
        for result in self.results:
            for candidate in result.evidence:
                if candidate.unit_id not in self.retrieval_units:
                    raise ValueError(f"Unknown retrieval unit id {candidate.unit_id!r}")
        return self


class ExtractedField(ContractModel):
    field_id: NonEmpty
    value: Value
    # evidence_ids: list[NonEmpty]


class ExtractionResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    fields: list[ExtractedField]


class ValidatedField(ContractModel):
    field_id: NonEmpty
    value: Value
    # evidence_ids: list[NonEmpty]
    status: Literal["ok", "invalid", "missing", "unvalidated"]
    messages: list[str]


class ValidationResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    status: Literal["ok", "failed"]
    fields: list[ValidatedField]


class PipelineResult(ContractModel):
    validation: ValidationResult
    final: FinalOutput
