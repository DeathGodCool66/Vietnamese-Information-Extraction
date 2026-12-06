"""Run M1-M4 with sentence units and multilingual MiniLM cross-encoder scores."""

from functools import partial

from src.main import main as run_cli
from src.modules.m2_semantic_retriever.minilm_scorer import make_minilm_scorer
from src.modules.m2_semantic_retriever.retriever import retrieve_fields, select_top_k
from src.modules.m2_semantic_retriever.sentence_builder import build_sentence_units


retrieve = partial(
    retrieve_fields,
    build_units=build_sentence_units,
    make_scorer=make_minilm_scorer,
    top_k_fn=select_top_k,
)


def main() -> None:
    run_cli(
        retrieve_fn=retrieve,
        description="Run the KIE pipeline with sentence units and MiniLM cross-encoder ranking.",
    )


if __name__ == "__main__":
    main()
