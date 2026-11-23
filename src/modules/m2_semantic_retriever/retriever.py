"""Field-guided semantic retrieval for M2."""

from collections.abc import Callable, Sequence

from src.contract.models import (
    CandidateEvidence,
    DocumentRepresentation,
    FieldRetrieval,
    FieldSpec,
    RetrievalResult,
    RetrievalUnit,
    TargetSchema,
)

ScoreFunction = Callable[[FieldSpec, RetrievalUnit], float]

########################################
#     Create retrieval units           #
########################################

def build_retrieval_units(document: DocumentRepresentation) -> list[RetrievalUnit]:
    """Build an ordered list of units that reference their source lines."""
    # TODO: Use one source line per unit as the baseline.
    raise NotImplementedError("M2: retrieval unit creation is not implemented yet.")


########################################
#     Scoring functions                #
########################################

def scorer(field: FieldSpec, unit: RetrievalUnit) -> float:
    """Return the similarity of one field and one retrieval unit."""
    # TODO: score similarity between field and unit.
    raise NotImplementedError("M2: scoring is not implemented yet.")


########################################
#     Select top-k units               #
########################################


def select_top_k(
    field: FieldSpec,
    units: Sequence[RetrievalUnit],
    *,
    score_fn: ScoreFunction,
    top_k: int,
    min_score: float | None = None,
) -> list[tuple[int, float]]:
    """Score each unit for the field and return up to top_k (unit index, score) pairs."""
    scores = [score_fn(field, unit) for unit in units]

    # TODO: Filter scores by min_score, then select the highest scores with their unit indices.
    raise NotImplementedError("M2: top-k selection is not implemented yet.")


########################################
#     Run M2 retrieval                 #
########################################


def retrieve_fields(
    document: DocumentRepresentation,
    schema: TargetSchema,
    *,
    top_k: int,
    min_score: float | None = None,
    score_fn: ScoreFunction = scorer,
) -> RetrievalResult:
    """Run M2 with a scorer where higher scores mean more relevant pairs."""

    # Create units from the M1 lines and reserve an evidence list for each field.
    units = build_retrieval_units(document)
    results = [FieldRetrieval(field_id=field.id, evidence=[]) for field in schema.fields]

    # Score and select the top candidates separately for each field.
    if units:
        for field, result in zip(schema.fields, results, strict=True):
            candidates = select_top_k(
                field,
                units,
                score_fn=score_fn,
                top_k=top_k,
                min_score=min_score,
            )
            # Store the selected unit IDs so M3 can look up their text.
            result.evidence = [
                CandidateEvidence(unit_id=units[index].id, rank=rank, score=score)
                for rank, (index, score) in enumerate(candidates, start=1)
            ]

    return RetrievalResult(
        document_id=document.document_id,
        schema_id=schema.schema_id,
        retrieval_units={unit.id: unit for unit in units},
        results=results,
    )
