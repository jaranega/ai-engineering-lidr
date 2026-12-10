"""data-catalog: model, repository catalog, loader and CLIs."""

import subprocess
import sys

import pytest
import yaml
from pydantic import ValidationError

from app.ingestion.catalog import DataCatalog
from app.ingestion.catalog import inspect as inspect_cli
from app.ingestion.catalog.loader import USAGE, load_catalog
from app.ingestion.catalog.loader import main as loader_main
from tests.ingestion.support import (
    CATALOG_FILE,
    REPO_ROOT,
    SEED_ROOT,
    catalog_dict,
    source_dict,
    write_catalog,
)

REASON = "motivo"


def three_sources() -> dict:
    return catalog_dict(
        source_dict(name="a_incluida"),
        source_dict(name="b_revision", decision="review", decision_reason=REASON),
        source_dict(name="c_excluida", decision="exclude", decision_reason=REASON),
    )


def test_valid_catalog_exposes_only_included_sources():
    """Requirement: Modelo del catálogo / Scenario: Catálogo válido."""
    catalog = DataCatalog.model_validate(three_sources())
    assert [s.name for s in catalog.included_sources()] == ["a_incluida"]
    assert catalog.find("b_revision").decision == "review"
    assert catalog.description == ""


def test_find_returns_none_for_an_unknown_source():
    """Requirement: Modelo del catálogo (`find` devuelve None si no existe)."""
    assert DataCatalog.model_validate(three_sources()).find("nope") is None


@pytest.mark.parametrize("decision", ["review", "exclude"])
def test_non_include_decision_without_reason_fails(decision):
    """Requirement: Modelo del catálogo / Scenario: Exclusión sin motivo."""
    data = catalog_dict(source_dict(decision=decision))
    with pytest.raises(ValidationError, match="requires a non-empty decision_reason"):
        DataCatalog.model_validate(data)


def test_whitespace_only_reason_counts_as_empty():
    """Requirement: Modelo del catálogo (motivo no vacío tras strip)."""
    data = catalog_dict(source_dict(decision="exclude", decision_reason="  \n "))
    with pytest.raises(ValidationError, match="decision_reason"):
        DataCatalog.model_validate(data)


def test_duplicate_source_name_fails_naming_it():
    """Requirement: Modelo del catálogo / Scenario: Nombre duplicado."""
    data = catalog_dict(source_dict(name="repetida"), source_dict(name="repetida"))
    with pytest.raises(ValidationError, match="repetida"):
        DataCatalog.model_validate(data)


@pytest.mark.parametrize("name", ["Presupuestos-JSON", "con espacio", "ñandú", "", "UPPER"])
def test_non_snake_case_name_fails(name):
    """Requirement: Modelo del catálogo / Scenario: Nombre que no es snake_case."""
    with pytest.raises(ValidationError):
        DataCatalog.model_validate(catalog_dict(source_dict(name=name)))


@pytest.mark.parametrize(
    "location",
    ["/srv/data/budgets", "C:\\data", "\\\\server\\share", "C:data", "/"],
    ids=["posix", "windows_drive", "unc", "drive_relative", "root"],
)
def test_absolute_location_fails_saying_it_must_be_relative(location):
    """Requirement: Modelo del catálogo / Scenario: Ubicación absoluta."""
    with pytest.raises(ValidationError, match="relative"):
        DataCatalog.model_validate(catalog_dict(source_dict(location=location)))


@pytest.mark.parametrize("location", ["budgets", "a/b.json", "../x", "solo.xlsx"])
def test_relative_location_is_accepted_including_parent_references(location):
    """Requirement: Modelo del catálogo (`location` relativa; `..` se admite)."""
    catalog = DataCatalog.model_validate(catalog_dict(source_dict(location=location)))
    assert catalog.sources[0].location == location


def test_quality_out_of_range_fails():
    """Requirement: Modelo del catálogo / Scenario: Calidad fuera de rango."""
    quality = {"completeness": 6, "consistency": 3, "actuality": 3, "reliability": 3}
    with pytest.raises(ValidationError):
        DataCatalog.model_validate(catalog_dict(source_dict(quality=quality)))


def test_unknown_field_fails_at_every_level():
    """Requirement: Modelo del catálogo / Scenario: campo desconocido."""
    for data in (
        {**catalog_dict(), "extra": 1},
        catalog_dict(source_dict(extra=1)),
        catalog_dict(source_dict(sensitivity={"has_pii": False, "extra": 1})),
    ):
        with pytest.raises(ValidationError):
            DataCatalog.model_validate(data)


def test_invalid_format_and_access_level_fail():
    """Requirement: Modelo del catálogo (format y access_level son Literal)."""
    with pytest.raises(ValidationError):
        DataCatalog.model_validate(catalog_dict(source_dict(format="parquet")))
    with pytest.raises(ValidationError):
        DataCatalog.model_validate(
            catalog_dict(source_dict(sensitivity={"has_pii": False, "access_level": "secret"}))
        )


def test_defaults_and_frozen_models():
    """Requirement: Modelo del catálogo (valores por defecto, modelos congelados)."""
    source = DataCatalog.model_validate(catalog_dict()).sources[0]
    assert source.owners == [] and source.lineage == [] and source.last_audited is None
    assert source.sensitivity.access_level == "internal" and source.sensitivity.pii_flags == []
    with pytest.raises(ValidationError):
        source.name = "otro"


def test_repository_catalog_is_valid_with_three_sources():
    """Requirement: Catálogo del proyecto / Scenario: Catálogo del repositorio válido."""
    catalog = load_catalog(CATALOG_FILE)
    assert [s.name for s in catalog.sources] == [
        "presupuestos_json",
        "transcripciones_txt",
        "rate_card_xlsx",
    ]
    assert [s.name for s in catalog.included_sources()] == ["presupuestos_json"]
    budgets = catalog.find("presupuestos_json")
    assert (budgets.location, budgets.format) == ("budgets", "json")
    assert budgets.sensitivity.has_pii and budgets.sensitivity.access_level == "confidential"
    assert catalog.find("transcripciones_txt").decision == "review"
    rate_card = catalog.find("rate_card_xlsx")
    assert (rate_card.location, rate_card.format, rate_card.decision) == (
        "rate_card_2024.xlsx",
        "xlsx",
        "exclude",
    )
    assert rate_card.quality.actuality == 1


def test_folded_reason_is_stripped():
    """Design D5: YAML folded blocks end in a newline that must not reach the 400 detail."""
    reason = load_catalog(CATALOG_FILE).find("rate_card_xlsx").decision_reason
    assert reason == reason.strip() and reason


def test_load_catalog_missing_file_raises(tmp_path):
    """Requirement: Carga del catálogo (fichero inexistente lanza excepción)."""
    with pytest.raises(FileNotFoundError):
        load_catalog(tmp_path / "no_existe.yaml")


def test_load_catalog_malformed_yaml_raises(tmp_path):
    """Requirement: Carga del catálogo / Scenario: YAML mal formado."""
    path = tmp_path / "roto.yaml"
    path.write_text("version: [sin cerrar\n  - : :", encoding="utf-8")
    with pytest.raises(yaml.YAMLError):
        load_catalog(path)


@pytest.mark.parametrize("content", ["", "- una\n- lista\n", "version: '1'\n"])
def test_load_catalog_empty_or_wrong_shape_raises_validation_error(tmp_path, content):
    """Requirement: Carga del catálogo (catálogo inválido lanza excepción)."""
    path = tmp_path / "malo.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValidationError):
        load_catalog(path)


def test_loader_cli_on_the_project_catalog(capsys):
    """Requirement: Carga del catálogo / Scenario: CLI sobre el catálogo del proyecto."""
    assert loader_main([str(CATALOG_FILE)]) == 0
    out = capsys.readouterr().out
    assert "1.0.0" in out
    assert "Sources total: 3" in out
    assert "presupuestos_json (json)" in out
    assert "transcripciones_txt" not in out


def test_loader_cli_without_arguments_prints_usage_and_exits_2(capsys):
    """Requirement: Carga del catálogo (sin argumentos imprime el uso y sale con código != 0)."""
    assert loader_main([]) == 2
    assert USAGE in capsys.readouterr().err


def test_loader_cli_with_an_invalid_catalog_exits_1(tmp_path, capsys):
    """Requirement: Carga del catálogo (catálogo inválido: código distinto de 0, sin traceback)."""
    path = write_catalog(tmp_path / "c.yaml", catalog_dict(source_dict(decision="exclude")))
    assert loader_main([str(path)]) == 1
    err = capsys.readouterr().err
    assert "invalid catalog" in err and "Traceback" not in err
    assert loader_main([str(tmp_path / "no_existe.yaml")]) == 1


def test_loader_cli_runs_with_python_dash_m_without_runpy_warning():
    """Design D14: `python -m` run detects the `runpy` double-import warning."""
    result = subprocess.run(
        [sys.executable, "-m", "app.ingestion.catalog.loader", str(CATALOG_FILE)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "RuntimeWarning" not in result.stderr
    assert "presupuestos_json (json)" in result.stdout


def test_inspect_cli_on_the_seed_data(capsys):
    """Requirement: Inspección de hechos / Scenario: Inspección de los datos semilla."""
    assert inspect_cli.main([str(SEED_ROOT)]) == 0
    rows = {line.split()[0]: line for line in capsys.readouterr().out.splitlines()[1:]}
    assert "6 files" in rows["budgets"] and "formats=json" in rows["budgets"]
    assert "3 files" in rows["transcripts"] and "formats=txt" in rows["transcripts"]
    assert "(root)" in rows and "formats=xlsx" in rows["(root)"]
    assert "1 files" in rows["(root)"]


def test_inspect_cli_ignores_hidden_files_and_reports_facts_only(tmp_path, capsys):
    """Requirement: Inspección de hechos (ignora ocultos; no puntúa ni escribe el catálogo)."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.JSON").write_text("{}")
    (tmp_path / "sub" / ".DS_Store").write_text("x")
    (tmp_path / ".gitkeep").write_text("")
    (tmp_path / "suelto.csv").write_text("a,b")
    before = sorted(p.name for p in tmp_path.rglob("*"))
    assert inspect_cli.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "1 files" in out and "formats=json" in out and "formats=csv" in out
    assert "DS_Store" not in out and "quality" not in out.lower()
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


def test_inspect_cli_missing_folder_exits_nonzero(tmp_path, capsys):
    """Requirement: Inspección de hechos / Scenario: Carpeta inexistente."""
    assert inspect_cli.main([str(tmp_path / "nada")]) == 1
    assert "error" in capsys.readouterr().err
    assert inspect_cli.main([]) == 2


def test_inspect_cli_runs_with_python_dash_m_without_runpy_warning():
    """Design D14: `python -m` of the inspect CLI emits no `runpy` warning."""
    result = subprocess.run(
        [sys.executable, "-m", "app.ingestion.catalog.inspect", str(SEED_ROOT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "RuntimeWarning" not in result.stderr
