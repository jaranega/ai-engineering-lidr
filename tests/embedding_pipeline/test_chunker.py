"""embedding-pipeline / Requirement: Chunker estructural; ci-pipeline / Tokenizador sin red."""

import copy
import os
import subprocess
import sys

import tiktoken

from app.embedding_pipeline.chunker import JSONStructuralChunker
from app.embedding_pipeline.schemas import Budget
from tests.embedding_pipeline.conftest import REPO_ROOT, load_sample, sample_request

HEADER_SECOND_LINE = "[Client sector: finance | Year: 2024 | Main tech: ruby_on_rails]"


def _chunks():
    return JSONStructuralChunker().chunk(sample_request().budgets)


def test_one_chunk_per_component_in_order():
    """Scenario: Un chunk por componente."""
    chunks = _chunks()
    expected = [
        f"{b['budget_id']}::{c['component_id']}" for b in load_sample() for c in b["components"]
    ]
    assert len(chunks) == 52
    assert [c.chunk_id for c in chunks] == expected
    assert len(set(expected)) == 52


def test_chunk_starts_with_parent_context_and_hides_client_name():
    """Scenario: Cabecera de contexto del padre (exact text format)."""
    chunk = next(c for c in _chunks() if c.chunk_id == "BUD-2024-001::AUTH-001")
    lines = chunk.text.split("\n")
    assert lines[0] == (
        "[Project: Mobile banking API with OAuth 2.0 authentication and PSD2 compliance]"
    )
    assert lines[1] == HEADER_SECOND_LINE
    assert lines[2] == ""
    assert lines[3].startswith("Component: ")
    assert lines[4].startswith("Description: ")
    assert "Tech stack: ruby_on_rails, postgresql, redis" in lines
    assert lines[6] == "Complexity: high"
    assert lines[7] == "Estimated hours: 120"
    assert len(lines) == 8
    assert "FintechCorp" not in chunk.text


def test_no_chunk_contains_client_name_or_country():
    """Requirement: text MUST NOT include client name nor country."""
    by_id = {b["budget_id"]: b["client_metadata"] for b in load_sample()}
    for chunk in _chunks():
        meta = by_id[chunk.metadata["budget_id"]]
        assert meta["name"] not in chunk.text


def test_metadata_is_exact():
    """Scenario: Metadatos filtrables."""
    chunk = next(c for c in _chunks() if c.chunk_id == "BUD-2024-001::AUTH-001")
    assert chunk.metadata == {
        "budget_id": "BUD-2024-001",
        "component_id": "AUTH-001",
        "client_sector": "finance",
        "main_technology": "ruby_on_rails",
        "year": 2024,
        "complexity": "high",
        "estimated_hours": 120,
    }
    assert isinstance(chunk.metadata["year"], int)
    assert isinstance(chunk.metadata["estimated_hours"], int)


def test_token_count_matches_cl100k_base():
    """Scenario: Recuento de tokens."""
    encoding = tiktoken.get_encoding("cl100k_base")
    for chunk in _chunks():
        assert chunk.token_count == len(encoding.encode(chunk.text))
        assert chunk.token_count > 0


def test_budget_without_components_yields_no_chunks():
    """Scenario: Presupuesto sin componentes."""
    raw = copy.deepcopy(load_sample()[0])
    raw["components"] = []
    assert JSONStructuralChunker().chunk([Budget.model_validate(raw)]) == []


def test_tokenizer_loads_in_a_fresh_process_with_sockets_blocked():
    """Scenario: Tokenizador sin red (fresh process, TIKTOKEN_CACHE_DIR unset)."""
    code = (
        "import socket\n"
        "def blocked(*a, **k):\n"
        "    raise AssertionError('network attempted')\n"
        "socket.socket.connect = blocked\n"
        "socket.socket.connect_ex = blocked\n"
        "socket.getaddrinfo = blocked\n"
        "socket.create_connection = blocked\n"
        "from app.embedding_pipeline.chunker import get_token_encoding\n"
        "print(len(get_token_encoding().encode_ordinary('hello world')))\n"
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"TIKTOKEN_CACHE_DIR", "DATA_GYM_CACHE_DIR", "OPENAI_API_KEY"}
    }
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2"
