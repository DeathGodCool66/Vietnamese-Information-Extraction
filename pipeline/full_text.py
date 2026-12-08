"""Run M1-M4 with the whole document as the context for every field."""

from src.main import main as run_cli
from src.modules.m2_semantic_retriever.retriever import retrieve_full_text as retrieve


def main() -> None:
    run_cli(
        retrieve_fn=retrieve,
        description="Run the KIE pipeline with the full document as M3 context.",
    )


if __name__ == "__main__":
    main()
