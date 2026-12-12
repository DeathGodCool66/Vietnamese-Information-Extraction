"""Run M1-M4 with the whole document as the context for every field."""

from functools import partial

from src.main import main as run_cli, run_pipeline
from src.modules.m2_semantic_retriever.retriever import retrieve_full_text as retrieve


run = partial(run_pipeline, retrieve_fn=retrieve)


def main() -> None:
    run_cli(
        run_fn=run,
        description="Run the KIE pipeline with the full document as M3 context.",
    )


if __name__ == "__main__":
    main()
