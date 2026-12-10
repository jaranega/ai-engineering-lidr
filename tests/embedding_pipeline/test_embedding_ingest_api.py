"""embedding-pipeline / Requirement: Endpoint de ingesta de embeddings.

Named `test_embedding_ingest_api.py` (not `test_api.py`): the test folders have no
`__init__.py`, so `tests/test_api.py` would clash on the module basename.
"""

import copy
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app.embedding_pipeline.chunker import JSONStructuralChunker
from app.embedding_pipeline.embedder import OpenAIEmbedder
from app.embedding_pipeline.schemas import EMBEDDING_DIM
from app.embedding_pipeline.service import EmbeddingPipeline, get_embedding_pipeline
from app.main import app
from tests.embedding_pipeline.conftest import (
    FakeEmbedder,
    FakeOpenAIClient,
    connection_error,
    load_sample,
    rate_limit_error,
)

URL = "/api/v1/embeddings/ingest"


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """TestClient whose lifespan has a dummy key; no pipeline override yet."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake-lifespan")
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def use_embedder(embedder) -> None:
    pipeline = EmbeddingPipeline(chunker=JSONStructuralChunker(), embedder=embedder)
    app.dependency_overrides[get_embedding_pipeline] = lambda: pipeline


def one_budget(**overrides) -> dict:
    return {**copy.deepcopy(load_sample()[0]), **overrides}


def test_ingest_sample_returns_52_chunks_with_exact_stats(api):
    """Scenario: Ingesta del sample."""
    embedder = FakeEmbedder()
    use_embedder(embedder)
    response = api.post(URL, json={"budgets": load_sample()})
    assert response.status_code == 200
    body = response.json()
    assert len(body["chunks"]) == 52
    assert all(len(c["embedding"]) == EMBEDDING_DIM == 1536 for c in body["chunks"])
    tokens = sum(c["token_count"] for c in body["chunks"])
    assert body["stats"]["total_budgets"] == 15
    assert body["stats"]["total_chunks"] == 52
    assert body["stats"]["total_tokens"] == tokens
    assert body["stats"]["estimated_cost_usd"] == pytest.approx(tokens / 1_000_000 * 0.02)


def test_budget_without_components_returns_empty_result_without_calling_the_api(api):
    """Scenario: Presupuestos sin componentes."""
    embedder = FakeEmbedder()
    use_embedder(embedder)
    response = api.post(URL, json={"budgets": [one_budget(components=[])]})
    assert response.status_code == 200
    assert response.json() == {
        "chunks": [],
        "stats": {
            "total_budgets": 1,
            "total_chunks": 0,
            "total_tokens": 0,
            "estimated_cost_usd": 0.0,
        },
    }
    assert embedder.many_calls == []


def _bad_sector() -> dict:
    budget = one_budget()
    budget["client_metadata"]["sector"] = "retail"
    return {"budgets": [budget]}


@pytest.mark.parametrize(
    "body",
    [
        {"budgets": []},
        {"budgets": [one_budget(), one_budget()]},
        _bad_sector(),
    ],
    ids=["empty-list", "duplicate-budget-id", "unknown-sector"],
)
def test_invalid_request_returns_422_without_calling_the_api(api, body):
    """Scenario: Petición inválida."""
    embedder = FakeEmbedder()
    use_embedder(embedder)
    response = api.post(URL, json=body)
    assert response.status_code == 422
    assert embedder.many_calls == []


def _too_long_budget() -> dict:
    budget = one_budget()
    budget["components"][1]["description"] = "alpha " * 9000
    return budget


def test_chunk_too_long_returns_422_without_calling_the_api(api):
    """Scenario: Chunk demasiado largo."""
    embedder = FakeEmbedder()
    use_embedder(embedder)
    budget = _too_long_budget()
    response = api.post(URL, json={"budgets": [budget]})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["reason"] == "chunk_too_long"
    assert detail["chunk_id"] == f"{budget['budget_id']}::{budget['components'][1]['component_id']}"
    assert detail["token_count"] > 8191
    assert detail["max_tokens"] == 8191
    assert embedder.many_calls == []


@pytest.fixture
def anthropic_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRIMARY_MODEL", "claude-haiku-4-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_without_openai_key_returns_503_twice_and_logs_disabled_once(anthropic_primary):
    """Scenario: Sin API key (503, `embeddings_disabled` once, /health still 200)."""
    with TestClient(app) as test_client:
        try:
            with capture_logs() as logs:
                first = test_client.post(URL, json={"budgets": [one_budget()]})
                second = test_client.post(URL, json={"budgets": [one_budget()]})
                health = test_client.get("/health")
        finally:
            app.dependency_overrides.clear()
    for response in (first, second):
        assert response.status_code == 503
        assert response.json() == {"detail": {"reason": "embeddings_unavailable"}}
    disabled = [e for e in logs if e["event"] == "embeddings_disabled"]
    assert len(disabled) == 1
    assert disabled[0]["reason"] == "no_openai_key"
    assert health.status_code == 200


def test_503_takes_precedence_over_chunk_too_long(anthropic_primary):
    """Requirement: the key is checked before chunking."""
    with TestClient(app) as test_client:
        try:
            response = test_client.post(URL, json={"budgets": [_too_long_budget()]})
        finally:
            app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json()["detail"] == {"reason": "embeddings_unavailable"}


def test_provider_down_returns_generic_500_and_logs_without_sdk_message(api):
    """Scenario: Proveedor caído."""
    use_embedder(FakeEmbedder(error=connection_error("SECRET-SDK-MESSAGE")))
    with capture_logs() as logs:
        response = api.post(URL, json={"budgets": [one_budget()]})
    assert response.status_code == 500
    assert response.json() == {
        "detail": {"reason": "embedding_failed", "message": "Embedding generation failed."}
    }
    assert "SECRET-SDK-MESSAGE" not in response.text
    failed = [e for e in logs if e["event"] == "embedding_ingest_failed"]
    assert len(failed) == 1
    assert failed[0]["error_type"] == "APIConnectionError"
    assert "SECRET-SDK-MESSAGE" not in repr(logs)


def test_persistent_rate_limit_returns_500_embedding_failed(api):
    """Scenario: Límite de peticiones persistente."""
    waits: list[float] = []
    client = FakeOpenAIClient(always=rate_limit_error())
    use_embedder(OpenAIEmbedder(client, sleep=waits.append))
    with capture_logs() as logs:
        response = api.post(URL, json={"budgets": [one_budget()]})
    assert response.status_code == 500
    assert response.json()["detail"]["reason"] == "embedding_failed"
    assert waits == [1, 2, 4]
    failed = [e for e in logs if e["event"] == "embedding_ingest_failed"]
    assert failed[0]["error_type"] == "RateLimitError"
    assert failed[0]["status_code"] == 429


def test_route_is_documented_under_the_embeddings_tag(api):
    """Requirement: the endpoint appears in /docs with the `embeddings` tag."""
    spec = api.get("/openapi.json").json()
    assert spec["paths"][URL]["post"]["tags"] == ["embeddings"]
