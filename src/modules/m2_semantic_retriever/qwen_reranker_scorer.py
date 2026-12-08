"""Score field and sentence pairs with Qwen3 Reranker on CUDA."""

from collections.abc import Sequence
from functools import cache

import torch
from sentence_transformers import CrossEncoder

from src.contract.models import DocumentRepresentation, FieldSpec, RetrievalUnit
from src.modules.m2_semantic_retriever.retriever import ScoreFunction


MODEL_NAME = "Qwen/Qwen3-Reranker-0.6B"
BATCH_SIZE = 16
INSTRUCTION = (
    "Given a target field from a Vietnamese administrative document, "
    "judge whether the candidate passage contains evidence for extracting that field."
)


@cache
def get_qwen_reranker() -> CrossEncoder:
    """Load the reranker on CUDA once per process."""
    if not torch.cuda.is_available():
        raise RuntimeError("Qwen3 reranking requires a CUDA-enabled PyTorch installation.")
    model = CrossEncoder(
        MODEL_NAME,
        device="cuda",
        model_kwargs={"dtype": torch.bfloat16},
    )
    if model.device.type != "cuda":
        raise RuntimeError("Qwen3 reranker did not load on CUDA.")
    return model


def make_qwen_reranker_scorer(
    _document: DocumentRepresentation,
    _fields: Sequence[FieldSpec],
    units: Sequence[RetrievalUnit],
    *,
    instruction: str = INSTRUCTION,
) -> ScoreFunction:
    """Score each field against all units, then reuse the scores in top-k."""
    unit_indices = {unit.id: index for index, unit in enumerate(units)}

    @cache
    def scores_for_query(query: str) -> list[float]:
        pairs = [(query, unit.text) for unit in units]
        return get_qwen_reranker().predict(
            pairs,
            prompt=instruction,
            batch_size=BATCH_SIZE,
            show_progress_bar=False,
        ).tolist()

    def score(field: FieldSpec, unit: RetrievalUnit) -> float:
        query = f"{field.name}: {field.description}"
        return scores_for_query(query)[unit_indices[unit.id]]

    return score
