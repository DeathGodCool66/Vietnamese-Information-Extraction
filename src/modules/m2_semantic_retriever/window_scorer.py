"""Rank whole sentences by the best scoring window within each sentence."""

from collections.abc import Sequence

from src.contract.models import DocumentRepresentation, FieldSpec, RetrievalUnit
from src.modules.m2_semantic_retriever.retriever import (
    ScoreFunction,
    ScorerFactory,
    make_cosine_scorer,
)

WINDOW_SIZE = 12
WINDOW_STRIDE = 6


def _window_texts(text: str, window_size: int, stride: int) -> list[str]:
    words = text.split()
    if len(words) <= window_size:
        return [text]

    last_start = len(words) - window_size
    starts = list(range(0, last_start + 1, stride))
    if starts[-1] != last_start:
        starts.append(last_start)
    return [" ".join(words[start:start + window_size]) for start in starts]


def make_sentence_window_scorer(
    document: DocumentRepresentation,
    fields: Sequence[FieldSpec],
    units: Sequence[RetrievalUnit],
    *,
    window_size: int = WINDOW_SIZE,
    stride: int = WINDOW_STRIDE,
    make_window_scorer: ScorerFactory = make_cosine_scorer,
) -> ScoreFunction:
    """Batch-score the internal windows and rank each sentence by its best window."""
    if not 1 <= stride <= window_size:
        raise ValueError("Expected 1 <= stride <= window_size.")

    windows_by_sentence: dict[str, list[RetrievalUnit]] = {}
    all_windows: list[RetrievalUnit] = []
    for sentence in units:
        windows = [
            RetrievalUnit(
                id=f"{sentence.id}:window:{index}",
                text=text,
                line_ids=sentence.line_ids,
            )
            for index, text in enumerate(_window_texts(sentence.text, window_size, stride), start=1)
        ]
        windows_by_sentence[sentence.id] = windows
        all_windows.extend(windows)

    score_window = make_window_scorer(document, fields, all_windows)

    def score_sentence(field: FieldSpec, sentence: RetrievalUnit) -> float:
        return max(score_window(field, window) for window in windows_by_sentence[sentence.id])

    return score_sentence
