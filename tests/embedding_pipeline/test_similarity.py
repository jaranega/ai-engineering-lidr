"""embedding-pipeline / Requirement: Similitud coseno con la stdlib."""

import pytest

from app.embedding_pipeline.similarity import cosine_similarity


def test_identical_and_orthogonal_vectors():
    """Scenario: Vectores iguales y ortogonales."""
    assert cosine_similarity([1, 2, 3], [1, 2, 3]) == pytest.approx(1.0, abs=1e-9)
    assert cosine_similarity([1, 0], [0, 1]) == pytest.approx(0.0, abs=1e-9)


def test_opposite_vectors():
    """Scenario: Vectores opuestos."""
    assert cosine_similarity([1, 1], [-1, -1]) == pytest.approx(-1.0, abs=1e-9)


@pytest.mark.parametrize(
    ("a", "b"),
    [([1, 2], [1, 2, 3]), ([0, 0], [1, 1]), ([1, 1], [0, 0]), ([], [])],
    ids=["length-mismatch", "zero-norm-a", "zero-norm-b", "empty"],
)
def test_invalid_input_raises_value_error(a, b):
    """Scenario: Entrada inválida."""
    with pytest.raises(ValueError):
        cosine_similarity(a, b)
