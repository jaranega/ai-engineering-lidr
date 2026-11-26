"""app-config: Configuración de la ingesta."""

from pathlib import Path

from app.config import Settings
from tests.conftest import make_settings
from tests.ingestion.support import CATALOG_FILE, REPO_ROOT, SEED_ROOT


def test_ingestion_defaults():
    """Requirement: Configuración de la ingesta / Scenario: Valores por defecto."""
    settings = make_settings()
    assert settings.catalog_path == Path("data/catalog/catalog.yaml")
    assert settings.ingestion_data_root == Path("data/seed")


def test_configured_catalog_path(monkeypatch):
    """Requirement: Configuración de la ingesta / Scenario: Ruta configurada."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("CATALOG_PATH", "/tmp/otro.yaml")
    monkeypatch.setenv("INGESTION_DATA_ROOT", "/tmp/datos")
    settings = Settings(_env_file=None)
    assert settings.catalog_path == Path("/tmp/otro.yaml")
    assert settings.ingestion_data_root == Path("/tmp/datos")


def test_nonexistent_paths_do_not_prevent_settings():
    """Requirement: Configuración de la ingesta (las rutas no tienen que existir)."""
    settings = make_settings(catalog_path="/no/existe.yaml", ingestion_data_root="/no/existe")
    assert not settings.catalog_path.exists()


def test_env_example_documents_both_variables():
    """Requirement: Configuración de la ingesta / Scenario: Variables documentadas."""
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "# CATALOG_PATH=data/catalog/catalog.yaml" in text
    assert "# INGESTION_DATA_ROOT=data/seed" in text


def test_pseudonymization_settings_are_not_part_of_settings():
    """Requirement: Configuración de la ingesta (nada de PII en `Settings`)."""
    fields = set(Settings.model_fields)
    assert not {
        f for f in fields if "salt" in f or "spacy" in f or "faker" in f or "pseudonym" in f
    }


def test_repository_defaults_resolve_from_the_repo_root():
    """Requirement: Configuración de la ingesta (los valores por defecto existen en el repo)."""
    assert CATALOG_FILE.is_file() and SEED_ROOT.is_dir()
