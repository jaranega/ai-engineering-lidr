"""embedding-pipeline / Requirement: Embedder de OpenAI (fake client, injected sleep)."""

from unittest import mock

import openai
import pytest
from structlog.testing import capture_logs

from app.embedding_pipeline import embedder as embedder_module
from app.embedding_pipeline.embedder import (
    EmbeddingsUnavailableError,
    OpenAIEmbedder,
    build_embedder,
    estimated_cost_usd,
)
from app.embedding_pipeline.schemas import EMBEDDING_MODEL, Chunk
from tests.embedding_pipeline.conftest import (
    FakeOpenAIClient,
    auth_error,
    rate_limit_error,
    vector_for,
)


def make_chunks(n: int) -> list[Chunk]:
    return [
        Chunk(chunk_id=f"B::{i}", text=f"text number {'x' * i}", metadata={}, token_count=3)
        for i in range(n)
    ]


def make_embedder(client: FakeOpenAIClient) -> tuple[OpenAIEmbedder, list[float]]:
    waits: list[float] = []
    return OpenAIEmbedder(client, sleep=waits.append), waits


def test_batches_of_100_without_dimensions_keep_order():
    """Scenario: Lotes de 100."""
    client = FakeOpenAIClient()
    embedder, _ = make_embedder(client)
    chunks = make_chunks(250)
    with capture_logs() as logs:
        result = embedder.embed_many(chunks)
    assert [len(c["input"]) for c in client.calls] == [100, 100, 50]
    for call in client.calls:
        assert call["model"] == "text-embedding-3-small" == EMBEDDING_MODEL
        assert "dimensions" not in call
    assert [c.chunk_id for c in result] == [c.chunk_id for c in chunks]
    # the fake answers in reverse order: the embedder must sort by `index`
    assert [c.embedding for c in result] == [vector_for(c.text) for c in chunks]
    batches = [e for e in logs if e["event"] == "embedding_batch_done"]
    assert [e["chunks"] for e in batches] == [100, 100, 50]
    assert [e["tokens"] for e in batches] == [300, 300, 150]
    assert all(e["model"] == EMBEDDING_MODEL and "latency_ms" in e for e in batches)


def test_rate_limit_twice_then_success_waits_1_and_2_seconds():
    """Scenario: Reintento por límite de peticiones."""
    client = FakeOpenAIClient([rate_limit_error(), rate_limit_error(), None])
    embedder, waits = make_embedder(client)
    with capture_logs() as logs:
        result = embedder.embed_many(make_chunks(3))
    assert len(result) == 3
    assert waits == [1, 2]
    assert len(client.calls) == 3
    limited = [e for e in logs if e["event"] == "embedding_rate_limited"]
    assert [(e["attempt"], e["retry_in_s"]) for e in limited] == [(1, 1), (2, 2)]


def test_rate_limit_exhausted_makes_4_attempts_and_propagates():
    """Scenario: Reintentos agotados."""
    client = FakeOpenAIClient(always=rate_limit_error())
    embedder, waits = make_embedder(client)
    with pytest.raises(openai.RateLimitError):
        embedder.embed_many(make_chunks(2))
    assert len(client.calls) == 4
    assert waits == [1, 2, 4]


def test_authentication_error_is_not_retried():
    """Scenario: Otro error sin reintento."""
    client = FakeOpenAIClient([auth_error()])
    embedder, waits = make_embedder(client)
    with pytest.raises(openai.AuthenticationError):
        embedder.embed_many(make_chunks(2))
    assert len(client.calls) == 1
    assert waits == []


def test_empty_list_makes_no_call():
    """Scenario: Lista vacía."""
    client = FakeOpenAIClient()
    embedder, _ = make_embedder(client)
    assert embedder.embed_many([]) == []
    assert client.calls == []


def test_embed_one_returns_a_single_vector():
    """Requirement: embed_one(text) -> list[float]."""
    client = FakeOpenAIClient()
    embedder, _ = make_embedder(client)
    assert embedder.embed_one("hello") == vector_for("hello")
    assert client.calls[0]["input"] == ["hello"]


def test_estimated_cost_of_one_million_tokens():
    """Scenario: Coste estimado."""
    assert embedder_module.PRICE_PER_MILLION_TOKENS_USD == 0.02
    assert estimated_cost_usd(1_000_000) == pytest.approx(0.02)
    assert estimated_cost_usd(0) == 0.0


def test_build_embedder_without_key_raises_unavailable():
    """Requirement: no key means embeddings unavailable."""
    with pytest.raises(EmbeddingsUnavailableError):
        build_embedder(None)
    with pytest.raises(EmbeddingsUnavailableError):
        build_embedder("")


def test_build_embedder_creates_client_with_timeout_and_no_sdk_retries():
    """Requirement: client with a timeout and max_retries=0 (no network on construction)."""
    with mock.patch.object(embedder_module.openai, "OpenAI") as client_cls:
        built = build_embedder("sk-fake")
    kwargs = client_cls.call_args.kwargs
    assert kwargs["max_retries"] == 0
    assert kwargs["timeout"] and kwargs["timeout"] > 0
    assert isinstance(built, OpenAIEmbedder)
