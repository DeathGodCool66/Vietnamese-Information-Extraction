"""Run M1-M4 with layout block units, 2D tags, Qwen3-Reranker MaxP, and Weighted RRF."""

from functools import partial

from src.main import main as run_cli, run_pipeline
from src.modules.m2_semantic_retriever.block_qwen_rrf import retrieve_block_qwen_rrf

retrieve = retrieve_block_qwen_rrf
run = partial(run_pipeline, retrieve_fn=retrieve)


def main() -> None:
    run_cli(
        run_fn=run,
        description="Run the KIE pipeline with layout blocks, Qwen3-Reranker MaxP, and Weighted RRF.",
    )


if __name__ == "__main__":
    main()