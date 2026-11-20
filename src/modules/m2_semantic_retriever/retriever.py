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

Vector = Sequence[float]
ScoreFunction = Callable[[Vector, Sequence[Vector]], Sequence[float]]

########################################
#     Create retrieval units           #
########################################

def build_retrieval_units(document: DocumentRepresentation) -> list[RetrievalUnit]:
    """Build an ordered list of units that reference their source lines."""
    # TODO: Use one source line per unit as the baseline.
    raise NotImplementedError("M2: retrieval unit creation is not implemented yet.")


########################################
#     Embed fields and units           #
########################################

def embed_fields_and_units(
    fields: Sequence[FieldSpec],
    units: Sequence[RetrievalUnit],
) -> tuple[Sequence[Vector], Sequence[Vector]]:
    """Return field vectors and unit vectors, each in its input order."""
    # TODO: Segment Vietnamese text and encode both groups with the same model.
    raise NotImplementedError("M2: embedding is not implemented yet.")


########################################
#     Scoring  functions               #
########################################

def cosine_scores(field_vector: Vector, unit_vectors: Sequence[Vector]) -> Sequence[float]:
    """Return one cosine similarity per unit, in unit order."""
    # TODO: Compute cosine similarity for one field against all units.
    raise NotImplementedError("M2: cosine scoring is not implemented yet.")


########################################
#     Select top-k units               #
########################################


def select_top_k(
    field_vector: Vector,
    unit_vectors: Sequence[Vector],
    *,
    score_fn: ScoreFunction,
    top_k: int,
    min_score: float | None = None,
) -> list[tuple[int, float]]:
    """Score the units and return up to top_k (unit index, score) pairs."""
    scores = score_fn(field_vector, unit_vectors)
    if len(scores) != len(unit_vectors):
        raise ValueError("M2: expected one score per retrieval unit.")

    # TODO: Filter by min_score when provided, then select the highest scores.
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
    score_fn: ScoreFunction = cosine_scores,
) -> RetrievalResult:
    """Run M2 with a scorer that returns one score per unit; higher is better."""
    
    # Create units from the M1 lines and reserve an evidence list for each field.
    units = build_retrieval_units(document)
    results = [FieldRetrieval(field_id=field.id, evidence=[]) for field in schema.fields]

    # Embed once and reuse the unit vectors for every field.
    if units:
        field_vectors, unit_vectors = embed_fields_and_units(schema.fields, units)
        if len(unit_vectors) != len(units):
            raise ValueError("M2: expected one vector per retrieval unit.")

        # Score and select the top candidates separately for each field.
        for result, field_vector in zip(results, field_vectors, strict=True):
            candidates = select_top_k(
                field_vector,
                unit_vectors,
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
