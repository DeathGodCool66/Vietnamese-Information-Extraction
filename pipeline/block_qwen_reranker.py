"""Run M1-M4 with layout block units, 2D tags, Qwen3-Reranker MaxP, and Weighted RRF."""

from src.main import main as run_cli
from src.modules.m2_semantic_retriever.block_qwen_rrf import retrieve_block_qwen_rrf

retrieve = retrieve_block_qwen_rrf


def main() -> None:
    run_cli(
        retrieve_fn=retrieve,
        description="Run the KIE pipeline with layout blocks, Qwen3-Reranker MaxP, and Weighted RRF.",
    )


if __name__ == "__main__":
    main()