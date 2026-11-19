"""Shared input/output models. Cross-object contract checks remain TODO."""

from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, model_validator

NonEmpty: TypeAlias = Annotated[str, Field(min_length=1)]
PositiveInt: TypeAlias = Annotated[int, Field(ge=1)]
BBox: TypeAlias = Annotated[list[float], Field(min_length=4, max_length=4)]
Confidence: TypeAlias = Annotated[float, Field(ge=0.0, le=1.0)]
FieldType: TypeAlias = Literal["string", "date", "number"]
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
    source_type: Literal["pdf", "image"]
    mode: Literal["auto", "digital", "scanned"]


class SourceLine(ContractModel):
    id: NonEmpty
    page: PositiveInt
    text: NonEmpty
    bbox: BBox
    reading_order: PositiveInt
    ocr_confidence: Confidence | None


class RetrievalUnit(ContractModel):
    id: NonEmpty
    text: NonEmpty
    line_ids: list[NonEmpty] = Field(min_length=1)
    ocr_confidence: Confidence | None   # Always None
    

class DocumentRepresentation(ContractModel):
    document_id: NonEmpty
    total_pages: PositiveInt
    lines: dict[NonEmpty, SourceLine]
    retrieval_units: dict[NonEmpty, RetrievalUnit]

    @model_validator(mode="after")
    def check_mapping_ids(self) -> "DocumentRepresentation":
        for collection in (self.lines, self.retrieval_units):
            for key, item in collection.items():
                if key != item.id:
                    raise ValueError(f"Mapping key {key!r} differs from id {item.id!r}")
        return self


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
    results: list[FieldRetrieval]


class ExtractedField(ContractModel):
    field_id: NonEmpty
    raw_value: str | None
    value: Value
    # evidence_ids: list[NonEmpty]


class ExtractionResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    fields: list[ExtractedField]


class ValidatedField(ContractModel):
    field_id: NonEmpty
    value: Value
    evidence_ids: list[NonEmpty]
    status: Literal["accepted", "not_found", "rejected", "unverified"]
    messages: list[str]


class ValidationResult(ContractModel):
    document_id: NonEmpty
    schema_id: NonEmpty
    fields: list[ValidatedField]


class PipelineResult(ContractModel):
    validation: ValidationResult
    final: FinalOutput
