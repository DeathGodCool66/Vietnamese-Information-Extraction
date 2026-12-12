"""Score field and sentence pairs with the multilingual MiniLM cross-encoder."""

from collections.abc import Sequence
from functools import cache

from sentence_transformers import CrossEncoder

from src.contract.models import DocumentRepresentation, FieldSpec, RetrievalUnit
from src.modules.m2_semantic_retriever.retriever import ScoreFunction


MODEL_NAME = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
BATCH_SIZE = 16


@cache
def get_cross_encoder() -> CrossEncoder:
    return CrossEncoder(MODEL_NAME)


def make_minilm_scorer(
    _document: DocumentRepresentation,
    _fields: Sequence[FieldSpec],
    units: Sequence[RetrievalUnit],
) -> ScoreFunction:
    """Batch score all sentences for a field on its first top-k lookup."""
    unit_indices = {unit.id: index for index, unit in enumerate(units)}

    @cache
    def scores_for_query(query: str) -> list[float]:
        pairs = [(query, unit.text) for unit in units]
        return get_cross_encoder().predict(
            pairs,
            batch_size=BATCH_SIZE,
            show_progress_bar=False,
        ).tolist()

    def score(field: FieldSpec, unit: RetrievalUnit) -> float:
        query = f"{field.name}: {field.description}"
        return scores_for_query(query)[unit_indices[unit.id]]

    return score
