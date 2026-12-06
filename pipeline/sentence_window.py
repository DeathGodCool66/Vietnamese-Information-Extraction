"""Run M1-M4 with window scoring and whole-sentence context for M3."""

from functools import partial

from src.main import main as run_cli
from src.modules.m2_semantic_retriever.retriever import retrieve_fields, select_top_k
from src.modules.m2_semantic_retriever.sentence_builder import build_sentence_units
from src.modules.m2_semantic_retriever.window_scorer import make_sentence_window_scorer


retrieve = partial(
    retrieve_fields,
    build_units=build_sentence_units,
    make_scorer=make_sentence_window_scorer,
    top_k_fn=select_top_k,
)


def main() -> None:
    run_cli(
        retrieve_fn=retrieve,
        description="Run the KIE pipeline with sentence windows for M2 scoring.",
    )


if __name__ == "__main__":
    main()
