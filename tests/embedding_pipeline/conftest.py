"""Fakes shared by the embedding pipeline suite: an OpenAI-like client and an embedder."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
import pytest

from app.embedding_pipeline.schemas import EMBEDDING_DIM, Chunk, EmbeddedChunk, IngestRequest

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_PATH = REPO_ROOT / "data" / "budgets_sample.json"
_REQUEST = httpx.Request("POST", "https://api.openai.com/v1/embeddings")


def load_sample() -> list[dict]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def sample_request() -> IngestRequest:
    return IngestRequest.model_validate({"budgets": load_sample()})


def rate_limit_error(message: str = "rate limited") -> openai.RateLimitError:
    response = httpx.Response(429, request=_REQUEST)
    return openai.RateLimitError(message, response=response, body=None)


def auth_error(message: str = "bad key") -> openai.AuthenticationError:
    response = httpx.Response(401, request=_REQUEST)
    return openai.AuthenticationError(message, response=response, body=None)


def connection_error(message: str = "connection lost") -> openai.APIConnectionError:
    return openai.APIConnectionError(message=message, request=_REQUEST)


def vector_for(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Deterministic vector that depends on the text length."""
    return [float(len(text) % 7 + 1)] * dim


class FakeOpenAIClient:
    """Object with `.embeddings.create(model, input, **kw)` like the OpenAI SDK client.

    `script` is a list of exceptions (raised) or None (answer) consumed one per call; once
    exhausted every call answers. Answers come back reversed to prove the embedder sorts by
    `index`.
    """

    def __init__(self, script: list[Exception | None] | None = None, *, always=None) -> None:
        self.calls: list[dict] = []
        self._script = list(script or [])
        self._always = always
        self.embeddings = SimpleNamespace(create=self._create)

    def _create(self, model: str, input: list[str], **kwargs):  # noqa: A002
        self.calls.append({"model": model, "input": list(input), **kwargs})
        if self._always is not None:
            raise self._always
        if self._script:
            outcome = self._script.pop(0)
            if outcome is not None:
                raise outcome
        data = [
            SimpleNamespace(index=i, embedding=vector_for(text)) for i, text in enumerate(input)
        ]
        return SimpleNamespace(data=list(reversed(data)))


class FakeEmbedder:
    """Embedder Protocol double that records calls and can raise."""

    def __init__(self, error: Exception | None = None, dim: int = EMBEDDING_DIM) -> None:
        self.error = error
        self.dim = dim
        self.many_calls: list[list[Chunk]] = []
        self.one_calls: list[str] = []

    def embed_one(self, text: str) -> list[float]:
        self.one_calls.append(text)
        if self.error:
            raise self.error
        return vector_for(text, self.dim)

    def embed_many(self, chunks: list[Chunk]) -> list[EmbeddedChunk]:
        self.many_calls.append(list(chunks))
        if self.error:
            raise self.error
        return [
            EmbeddedChunk(**c.model_dump(), embedding=vector_for(c.text, self.dim)) for c in chunks
        ]


@pytest.fixture
def sample_budgets() -> list[dict]:
    return load_sample()
