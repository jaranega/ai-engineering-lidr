"""OpenAI embeddings with batching and rate-limit retries (design D6).

The only module of the package that imports `openai`: embeddings call the SDK directly,
not LiteLLM, and have no fallback, because vectors from different models are not
comparable (and Anthropic has no embeddings API).

The client is built with its own timeout and `max_retries=0`, so the only retries are
the ones below (1, 2 and 4 s on `RateLimitError`); any other SDK error propagates at
once. SDK errors are propagated, not translated: callers catch `PROVIDER_ERRORS` without
importing `openai`. Logs carry counts, latency and the model only: never texts, vectors,
the key nor SDK error messages.
"""

import time
from collections.abc import Callable
from typing import Protocol

import openai
import structlog

from app.embedding_pipeline.schemas import EMBEDDING_MODEL, Chunk, EmbeddedChunk

logger = structlog.get_logger(__name__)

# Errors raised by the provider SDK, for callers that must not import `openai`.
PROVIDER_ERRORS: tuple[type[Exception], ...] = (openai.OpenAIError,)

EMBEDDING_TIMEOUT_S = 30
BATCH_SIZE = 100
RETRY_DELAYS_S = (1, 2, 4)
# List price of text-embedding-3-small (USD per 1M input tokens), checked on 2026-12-10
# against the official model page. It changes over time: check it before trusting the
# estimate.
PRICE_PER_MILLION_TOKENS_USD = 0.02


class EmbeddingsUnavailableError(RuntimeError):
    """No `OPENAI_API_KEY`: embeddings are disabled until the key is set and a restart."""

    def __init__(self) -> None:
        super().__init__("OPENAI_API_KEY is not set")


class Embedder(Protocol):
    def embed_one(self, text: str) -> list[float]: ...

    def embed_many(self, chunks: list[Chunk]) -> list[EmbeddedChunk]: ...


class OpenAIEmbedder:
    """`text-embedding-3-small` at its native dimension, in batches of up to 100 texts."""

    def __init__(
        self,
        client: openai.OpenAI,
        *,
        sleep: Callable[[float], None] = time.sleep,
        batch_size: int = BATCH_SIZE,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        self._client = client
        self._sleep = sleep
        self._batch_size = batch_size

    def embed_one(self, text: str) -> list[float]:
        """Embed one text (same retries; no `embedding_batch_done`, it is not a batch)."""
        return self._create([text])[0]

    def embed_many(self, chunks: list[Chunk]) -> list[EmbeddedChunk]:
        """Embed every chunk, keeping their order; an empty list makes no call."""
        embedded: list[EmbeddedChunk] = []
        for start in range(0, len(chunks), self._batch_size):
            batch = chunks[start : start + self._batch_size]
            began = time.perf_counter()
            vectors = self._create([chunk.text for chunk in batch])
            # Latency includes retry waits: it is what the caller experiences.
            logger.info(
                "embedding_batch_done",
                chunks=len(batch),
                tokens=sum(chunk.token_count for chunk in batch),
                latency_ms=int((time.perf_counter() - began) * 1000),
                model=EMBEDDING_MODEL,
            )
            embedded.extend(
                EmbeddedChunk(**chunk.model_dump(), embedding=vector)
                for chunk, vector in zip(batch, vectors, strict=True)
            )
        return embedded

    def _create(self, texts: list[str]) -> list[list[float]]:
        """One embeddings call, retried on `RateLimitError` after 1, 2 and 4 s.

        The fourth failure propagates the last `RateLimitError`; any other error
        propagates without retrying. Vectors are returned in input order (by `index`).
        """
        attempts = len(RETRY_DELAYS_S) + 1
        for attempt in range(1, attempts + 1):
            try:
                response = self._client.embeddings.create(model=EMBEDDING_MODEL, input=texts)
            except openai.RateLimitError:
                if attempt == attempts:
                    raise
                delay = RETRY_DELAYS_S[attempt - 1]
                logger.warning("embedding_rate_limited", attempt=attempt, retry_in_s=delay)
                self._sleep(delay)
                continue
            items = sorted(response.data, key=lambda item: item.index)
            return [list(item.embedding) for item in items]
        raise AssertionError("unreachable")  # pragma: no cover


def build_embedder(api_key: str | None) -> OpenAIEmbedder:
    """Real embedder with a short-timeout, no-retry client; built without network.

    Raises `EmbeddingsUnavailableError` if there is no key.
    """
    if not api_key:
        raise EmbeddingsUnavailableError()
    client = openai.OpenAI(api_key=api_key, timeout=EMBEDDING_TIMEOUT_S, max_retries=0)
    return OpenAIEmbedder(client)


def estimated_cost_usd(tokens: int) -> float:
    """Estimated cost of embedding `tokens` input tokens at the list price."""
    return tokens / 1_000_000 * PRICE_PER_MILLION_TOKENS_USD
