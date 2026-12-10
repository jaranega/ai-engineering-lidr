"""Embedding ingestion use case behind the HTTP API, and its process-wide factory (D7).

`EmbeddingPipeline.ingest` checks the embedder is available, chunks, rejects any chunk
over the model's input limit, embeds and builds the stats, in that order, so neither a
missing key nor an oversized chunk ever reaches the API. Vectors are returned, not
persisted. SDK errors become `EmbeddingFailedError` with the cause chain cut, so the
provider's message never reaches a trace or a client.

The router imports its errors from here (`EmbeddingsUnavailableError` is re-exported).
The factory is the only place in the package that reads `app.config`, apart from the CLI.
"""

from functools import lru_cache

import structlog

from app.config import get_settings
from app.embedding_pipeline.chunker import JSONStructuralChunker
from app.embedding_pipeline.embedder import (
    PROVIDER_ERRORS,
    Embedder,
    EmbeddingsUnavailableError,
    build_embedder,
    estimated_cost_usd,
)
from app.embedding_pipeline.schemas import (
    MAX_INPUT_TOKENS,
    Chunk,
    EmbeddedChunk,
    IngestRequest,
    IngestResponse,
    IngestStats,
)

__all__ = [
    "ChunkTooLongError",
    "EmbeddingFailedError",
    "EmbeddingPipeline",
    "EmbeddingsUnavailableError",
    "get_embedding_pipeline",
]

logger = structlog.get_logger(__name__)


class ChunkTooLongError(Exception):
    """A chunk exceeds the model's input limit; nothing was embedded."""

    def __init__(self, chunk_id: str, token_count: int, max_tokens: int = MAX_INPUT_TOKENS):
        super().__init__("chunk too long")
        self.chunk_id = chunk_id
        self.token_count = token_count
        self.max_tokens = max_tokens


class EmbeddingFailedError(Exception):
    """The embeddings API failed (retries included); carries only the type and status."""

    def __init__(self, error_type: str, status_code: int | None) -> None:
        super().__init__("embedding failed")
        self.error_type = error_type
        self.status_code = status_code


class EmbeddingPipeline:
    """Thread-safe: the chunker is stateless and the OpenAI client can be shared."""

    def __init__(self, *, chunker: JSONStructuralChunker, embedder: Embedder | None) -> None:
        self._chunker = chunker
        self._embedder = embedder

    def ingest(self, request: IngestRequest) -> IngestResponse:
        """Chunk and embed every budget of the request.

        Raises `EmbeddingsUnavailableError` (no key, before chunking),
        `ChunkTooLongError` (first chunk over `MAX_INPUT_TOKENS`, before any call) or
        `EmbeddingFailedError` (provider error).
        """
        if self._embedder is None:
            raise EmbeddingsUnavailableError()
        chunks = self._chunker.chunk(request.budgets)
        too_long = next((c for c in chunks if c.token_count > MAX_INPUT_TOKENS), None)
        if too_long is not None:
            raise ChunkTooLongError(too_long.chunk_id, too_long.token_count)
        embedded = self._embed(self._embedder, chunks) if chunks else []
        total_tokens = sum(chunk.token_count for chunk in chunks)
        return IngestResponse(
            chunks=embedded,
            stats=IngestStats(
                total_budgets=len(request.budgets),
                total_chunks=len(chunks),
                total_tokens=total_tokens,
                estimated_cost_usd=estimated_cost_usd(total_tokens),
            ),
        )

    @staticmethod
    def _embed(embedder: Embedder, chunks: list[Chunk]) -> list[EmbeddedChunk]:
        try:
            return embedder.embed_many(chunks)
        except PROVIDER_ERRORS as exc:
            error_type = type(exc).__name__
            status_code = getattr(exc, "status_code", None)
            # Type and status only: SDK messages may echo the request.
            logger.error("embedding_ingest_failed", error_type=error_type, status_code=status_code)
            raise EmbeddingFailedError(error_type, status_code) from None


@lru_cache
def get_embedding_pipeline() -> EmbeddingPipeline:
    """Pipeline built on first use, once per process (FastAPI dependency).

    Without `OPENAI_API_KEY` it logs `embeddings_disabled` once and keeps no embedder,
    so every ingestion answers 503 until the key is set and the process restarts.
    """
    try:
        embedder: Embedder | None = build_embedder(get_settings().api_key("openai"))
    except EmbeddingsUnavailableError:
        logger.info("embeddings_disabled", reason="no_openai_key")
        embedder = None
    return EmbeddingPipeline(chunker=JSONStructuralChunker(), embedder=embedder)
