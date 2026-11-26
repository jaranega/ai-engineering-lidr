"""Shared helpers of the ingestion suites: repo paths, catalog builders and a service factory."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from app.ingestion.catalog.loader import load_catalog
from app.ingestion.jobs import InMemoryJobsRepository
from app.ingestion.loaders.filesystem import FileSystemLoader
from app.ingestion.parsers.registry import default_registry
from app.ingestion.service import IngestionService

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOG_FILE = REPO_ROOT / "data" / "catalog" / "catalog.yaml"
SEED_ROOT = REPO_ROOT / "data" / "seed"
BUDGETS_DIR = SEED_ROOT / "budgets"
TRANSCRIPTS_DIR = SEED_ROOT / "transcripts"
ACME = TRANSCRIPTS_DIR / "transcripcion_2025-01-15_acme.txt"
BETANORTE = TRANSCRIPTS_DIR / "transcripcion_2025-02-03_betanorte.txt"
LEGACY = TRANSCRIPTS_DIR / "transcripcion_2023-09-08_legacy.txt"

SECRET = "CONTENIDO-SECRETO-789"


def source_dict(**overrides: Any) -> dict[str, Any]:
    """A valid catalog source (`include`, JSON) as a plain mapping; overrides replace keys."""
    data: dict[str, Any] = {
        "name": "fuente_demo",
        "location": "demo",
        "format": "json",
        "quality": {"completeness": 3, "consistency": 3, "actuality": 3, "reliability": 3},
        "sensitivity": {"has_pii": False},
        "decision": "include",
    }
    data.update(overrides)
    return data


def catalog_dict(*sources: Mapping[str, Any], version: str = "9.9.9") -> dict[str, Any]:
    return {"version": version, "sources": [dict(s) for s in (sources or (source_dict(),))]}


def write_catalog(path: Path, catalog: Mapping[str, Any]) -> Path:
    path.write_text(yaml.safe_dump(dict(catalog), allow_unicode=True), encoding="utf-8")
    return path


def make_service(catalog_path: Path, data_root: Path) -> IngestionService:
    """An `IngestionService` over `catalog_path` and `data_root` (no settings involved)."""
    return IngestionService(
        catalog=load_catalog(catalog_path),
        loader=FileSystemLoader(data_root),
        registry=default_registry(),
        jobs=InMemoryJobsRepository(),
    )


def write_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def seed_records() -> list[dict[str, Any]]:
    """The six seed budgets as parsed from their JSON files (sorted by file name)."""
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(BUDGETS_DIR.glob("*.json"))]


def budget(**overrides: Any) -> dict[str, Any]:
    """A clean, valid raw budget record; overrides replace (or add) keys."""
    data: dict[str, Any] = {
        "budget_id": "BUDGET-2024-0100",
        "client_name": "Cliente Demo S.L.",
        "client_code": "CLI-0100",
        "currency": "EUR",
        "total_amount": 1000,
        "signed_at": "2024-05-02",
        "phases": [],
        "contact": "Alguien",
        "contact_email": "a@demo.es",
        "notes": "Notas",
    }
    data.update(overrides)
    return data


def load_script(name: str):
    """Import `scripts/<name>.py` as a module (the folder is not a package)."""
    import importlib.util

    path = REPO_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"scripts_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
