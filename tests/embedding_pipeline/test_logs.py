"""embedding-pipeline / Embedder and endpoint: events never carry texts, vectors, key or SDK
messages (ci-pipeline / Estructura y cobertura: eventos sin contenido)."""

import copy

import pytest
from structlog.testing import capture_logs

from app.embedding_pipeline.chunker import JSONStructuralChunker
from app.embedding_pipeline.embedder import OpenAIEmbedder
from app.embedding_pipeline.schemas import IngestRequest
from app.embedding_pipeline.service import (
    EmbeddingFailedError,
    EmbeddingPipeline,
    get_embedding_pipeline,
)
from tests.embedding_pipeline.conftest import (
    FakeOpenAIClient,
    load_sample,
    rate_limit_error,
    vector_for,
)

TEXT_SECRET = "TEXT-SECRET-4711"
ERROR_SECRET = "ERROR-SECRET-0815"
KEY_SECRET = "sk-key-secret-1234"


def _request() -> IngestRequest:
    raw = copy.deepcopy(load_sample()[0])
    raw["project_summary"] = f"Project {TEXT_SECRET}"
    raw["components"][0]["description"] = f"Component {TEXT_SECRET}"
    return IngestRequest.model_validate({"budgets": [raw]})


def _assert_clean(logs: list[dict]) -> None:
    assert logs, "expected pipeline events"
    dump = repr(logs)
    assert TEXT_SECRET not in dump
    assert ERROR_SECRET not in dump
    assert KEY_SECRET not in dump
    assert repr(vector_for("x")[:3]) not in dump


def test_success_and_rate_limit_events_carry_no_content():
    """Events of a retried, successful ingestion."""
    client = FakeOpenAIClient([rate_limit_error(ERROR_SECRET), None])
    pipeline = EmbeddingPipeline(
        chunker=JSONStructuralChunker(), embedder=OpenAIEmbedder(client, sleep=lambda s: None)
    )
    with capture_logs() as logs:
        pipeline.ingest(_request())
    names = {e["event"] for e in logs}
    assert {"embedding_rate_limited", "embedding_batch_done"} <= names
    _assert_clean(logs)


def test_failure_event_carries_no_content_nor_sdk_message():
    """Events of a failed ingestion (error message contains a marker)."""
    client = FakeOpenAIClient(always=rate_limit_error(ERROR_SECRET))
    pipeline = EmbeddingPipeline(
        chunker=JSONStructuralChunker(), embedder=OpenAIEmbedder(client, sleep=lambda s: None)
    )
    with capture_logs() as logs, pytest.raises(EmbeddingFailedError) as exc:
        pipeline.ingest(_request())
    _assert_clean(logs)
    assert ERROR_SECRET not in repr(exc.value)
    assert exc.value.__cause__ is None
    assert exc.value.__suppress_context__


def test_disabled_event_carries_no_key(monkeypatch):
    """`embeddings_disabled` event has the reason only."""
    monkeypatch.setenv("PRIMARY_MODEL", "claude-haiku-4-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY_SECRET)
    with capture_logs() as logs:
        get_embedding_pipeline()
    assert [e["event"] for e in logs] == ["embeddings_disabled"]
    assert KEY_SECRET not in repr(logs)
