"""Run MiniLM window scoring with a per-field percentile cutoff."""

from functools import partial

from pipeline.sentence_window_minilm import retrieve as retrieve_window_minilm
from src.main import main as run_cli, run_pipeline
from src.modules.m2_semantic_retriever.retriever import select_percentile_k


DEFAULT_PERCENTILE = 75
retrieve = partial(
    retrieve_window_minilm,
    top_k_fn=partial(select_percentile_k, percentile=DEFAULT_PERCENTILE),
)


run = partial(run_pipeline, retrieve_fn=retrieve)


def main() -> None:
    run_cli(
        run_fn=run,
        description="Run KIE with MiniLM window scores and a percentile cutoff per field.",
    )


if __name__ == "__main__":
    main()
