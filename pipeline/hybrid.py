"""Run M1-M4 with layout units and hybrid M2 retrieval."""

from functools import partial

from src.main import main as run_cli, run_pipeline
from src.modules.m2_semantic_retriever.retriever import (
    build_retrieval_units,
    make_hybrid_scorer,
    retrieve_fields,
    select_hybrid_top_k,
)


retrieve = partial(
    retrieve_fields,
    build_units=build_retrieval_units,
    make_scorer=make_hybrid_scorer,
    top_k_fn=select_hybrid_top_k,
)


run = partial(run_pipeline, retrieve_fn=retrieve)


def main() -> None:
    run_cli(
        run_fn=run,
        description="Run the KIE pipeline with hybrid M2 and write JSON output.",
    )


if __name__ == "__main__":
    main()
