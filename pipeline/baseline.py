"""Run M1-M4 with line units, cosine similarity, and fixed top-k selection."""

from functools import partial

from src.main import main as run_cli
from src.modules.m2_semantic_retriever.retriever import (
    build_line_units,
    make_cosine_scorer,
    retrieve_fields,
    select_top_k,
)


retrieve = partial(
    retrieve_fields,
    build_units=build_line_units,
    make_scorer=make_cosine_scorer,
    top_k_fn=select_top_k,
)


def main() -> None:
    run_cli(
        retrieve_fn=retrieve,
        description="Run the KIE pipeline with baseline M2 and write JSON output.",
    )


if __name__ == "__main__":
    main()
