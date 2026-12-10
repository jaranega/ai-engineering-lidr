"""CLI: cosine similarity between the embeddings of two texts (design D9).

Usage::

    uv run python -m app.embedding_pipeline.compare --text-a "..." --text-b "..."
    uv run python scripts/compare.py --text-a "..." --text-b "..."
    docker compose exec api python -m app.embedding_pipeline.compare --text-a ... --text-b ...

Prints both texts and `Cosine similarity: 0.xxxx` to stdout; logs go to stderr.
Exit codes: 0 on success; 2 on a usage error (argparse), an invalid configuration or a
missing `OPENAI_API_KEY`, always without a traceback or any value; 1 if the embeddings
API fails (only the error type and status are printed). Each run makes two real
embedding calls (billed): never run it from tests or CI without a fake `embedder`.
"""

import argparse
import sys
from collections.abc import Sequence

from pydantic import ValidationError

from app.config import configure_logging, format_config_error, get_settings
from app.embedding_pipeline.embedder import (
    PROVIDER_ERRORS,
    Embedder,
    EmbeddingsUnavailableError,
    build_embedder,
)
from app.embedding_pipeline.similarity import cosine_similarity


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.embedding_pipeline.compare",
        description="Cosine similarity between the embeddings of two texts "
        "(text-embedding-3-small).",
    )
    parser.add_argument("--text-a", required=True, help="first text")
    parser.add_argument("--text-b", required=True, help="second text")
    return parser


def _real_embedder() -> Embedder | int:
    """The OpenAI embedder from `Settings`, or the exit code after printing the error."""
    try:
        settings = get_settings()
    except ValidationError as exc:
        print(format_config_error(exc), file=sys.stderr)
        return 2
    configure_logging(settings)
    try:
        return build_embedder(settings.api_key("openai"))
    except EmbeddingsUnavailableError:
        print("error: OPENAI_API_KEY is not set", file=sys.stderr)
        return 2


def main(argv: Sequence[str] | None = None, *, embedder: Embedder | None = None) -> int:
    """Run the CLI; `embedder` replaces the real one (tests only).

    Usage errors (missing argument, blank text) exit through argparse with code 2.
    Without `embedder`, the configuration is read (and logging configured) only after
    the arguments are valid.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)
    text_a, text_b = args.text_a, args.text_b
    if not text_a.strip() or not text_b.strip():
        parser.error("--text-a and --text-b must not be blank")

    if embedder is None:
        built = _real_embedder()
        if isinstance(built, int):
            return built
        embedder = built

    try:
        vector_a = embedder.embed_one(text_a)
        vector_b = embedder.embed_one(text_b)
    except PROVIDER_ERRORS as exc:
        status = getattr(exc, "status_code", None)
        print(
            f"error: embedding request failed ({type(exc).__name__}, status {status})",
            file=sys.stderr,
        )
        return 1

    print(f"Text A: {text_a}")
    print(f"Text B: {text_b}")
    print(f"Cosine similarity: {cosine_similarity(vector_a, vector_b):.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
