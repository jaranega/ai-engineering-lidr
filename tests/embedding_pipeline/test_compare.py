"""embedding-pipeline / Requirement: CLI de similitud (fake embedder, no real calls)."""

import pytest

from app.embedding_pipeline.compare import main
from tests.embedding_pipeline.conftest import FakeEmbedder, auth_error, rate_limit_error


class VectorEmbedder(FakeEmbedder):
    def embed_one(self, text: str) -> list[float]:
        self.one_calls.append(text)
        return {"A": [1.0, 0.0], "B": [1.0, 1.0]}[text]


def test_prints_both_texts_and_similarity_and_exits_0(capsys):
    """Scenario: Comparación con embedder simulado."""
    code = main(["--text-a", "A", "--text-b", "B"], embedder=VectorEmbedder())
    out = capsys.readouterr().out
    assert code == 0
    assert "Cosine similarity: 0.7071" in out
    assert "A" in out and "B" in out


@pytest.mark.parametrize("argv", [["--text-a", "A"], ["--text-b", "B"], []])
def test_missing_argument_prints_usage_and_exits_non_zero(argv, capsys):
    """Scenario: Argumento ausente."""
    with pytest.raises(SystemExit) as exc:
        main(argv, embedder=VectorEmbedder())
    assert exc.value.code != 0
    assert "usage" in capsys.readouterr().err.lower()


def test_blank_text_is_a_usage_error():
    """Requirement: blank arguments are rejected (argparse exit)."""
    with pytest.raises(SystemExit) as exc:
        main(["--text-a", "  ", "--text-b", "B"], embedder=VectorEmbedder())
    assert exc.value.code != 0


def test_without_api_key_names_the_variable_and_exits_non_zero(capsys):
    """Scenario: Sin API key (no key in env: the autouse fixture removed it)."""
    code = main(["--text-a", "A", "--text-b", "B"])
    captured = capsys.readouterr()
    assert code != 0
    assert "OPENAI_API_KEY" in captured.err + captured.out
    assert "Traceback" not in captured.err + captured.out


@pytest.mark.parametrize("error", [rate_limit_error("SECRET-MSG"), auth_error("SECRET-MSG")])
def test_provider_error_exits_1_without_trace_nor_sdk_message(error, capsys):
    """Requirement: provider errors give a clear error, code 1, no SDK message."""
    code = main(["--text-a", "A", "--text-b", "B"], embedder=FakeEmbedder(error=error))
    captured = capsys.readouterr()
    assert code == 1
    assert "Traceback" not in captured.err
    assert "SECRET-MSG" not in captured.err + captured.out
    assert "Cosine similarity" not in captured.out
