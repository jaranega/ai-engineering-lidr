"""embedding-pipeline / Requirement: Modelo de presupuesto con componentes; Datos de ejemplo."""

import copy

import pytest
from pydantic import ValidationError

from app.embedding_pipeline.schemas import Budget, IngestRequest
from tests.embedding_pipeline.conftest import load_sample


def _first() -> dict:
    return copy.deepcopy(load_sample()[0])


def test_valid_budget_keeps_components_in_order():
    """Scenario: Presupuesto válido."""
    raw = _first()
    budget = Budget.model_validate(raw)
    assert [c.component_id for c in budget.components] == [
        c["component_id"] for c in raw["components"]
    ]


def test_sample_validates_as_ingest_request_with_15_budgets_and_52_components():
    """Scenario: Sample válido."""
    request = IngestRequest.model_validate({"budgets": load_sample()})
    assert len(request.budgets) == 15
    assert len({b.budget_id for b in request.budgets}) == 15
    assert sum(len(b.components) for b in request.budgets) == 52


def test_sector_outside_the_list_is_rejected():
    """Scenario: Sector fuera de la lista."""
    raw = _first()
    raw["client_metadata"]["sector"] = "retail"
    with pytest.raises(ValidationError):
        Budget.model_validate(raw)


def test_unknown_complexity_is_rejected():
    """Scenario: Complejidad desconocida."""
    raw = _first()
    raw["components"][0]["complexity"] = "extreme"
    with pytest.raises(ValidationError):
        Budget.model_validate(raw)


def test_duplicate_component_id_is_rejected_and_named():
    """Scenario: Componente repetido."""
    raw = _first()
    raw["components"][1]["component_id"] = raw["components"][0]["component_id"] = "AUTH-001"
    with pytest.raises(ValidationError, match="AUTH-001"):
        Budget.model_validate(raw)


@pytest.mark.parametrize("level", ["budget", "component", "client"])
def test_unknown_field_is_rejected(level):
    """Scenario: Campo desconocido (the three models forbid extras)."""
    raw = _first()
    target = {"budget": raw, "component": raw["components"][0], "client": raw["client_metadata"]}
    target[level]["owner"] = "someone"
    with pytest.raises(ValidationError):
        Budget.model_validate(raw)


def test_unknown_field_in_the_request_is_rejected():
    """IngestRequest rejects unknown fields."""
    with pytest.raises(ValidationError):
        IngestRequest.model_validate({"budgets": load_sample()[:1], "extra": 1})


@pytest.mark.parametrize("bad_id", ["BUD::1", "BUD 1", ""])
def test_budget_id_with_separator_space_or_empty_is_rejected(bad_id):
    """Scenario: Identificador con separador."""
    raw = _first()
    raw["budget_id"] = bad_id
    with pytest.raises(ValidationError):
        Budget.model_validate(raw)


@pytest.mark.parametrize("bad_id", ["AUTH 001", "A::B", ""])
def test_component_id_with_separator_space_or_empty_is_rejected(bad_id):
    """Scenario: Identificador con separador."""
    raw = _first()
    raw["components"][0]["component_id"] = bad_id
    with pytest.raises(ValidationError):
        Budget.model_validate(raw)


def test_duplicate_budget_id_in_a_request_is_rejected():
    """Endpoint requirement: budget_id unique within the request."""
    raw = _first()
    with pytest.raises(ValidationError, match=raw["budget_id"]):
        IngestRequest.model_validate({"budgets": [raw, copy.deepcopy(raw)]})


def test_empty_budgets_list_is_rejected():
    """Endpoint requirement: at least one budget."""
    with pytest.raises(ValidationError):
        IngestRequest.model_validate({"budgets": []})
