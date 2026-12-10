"""Versioned data-source catalog (design D5): Pydantic models plus a YAML file in git.

Re-exports the models only. `load_catalog` is imported from `catalog.loader`: if this
module imported `loader`, `python -m app.ingestion.catalog.loader` would load it twice
and `runpy` would emit a `RuntimeWarning`.
"""

from app.ingestion.catalog.models import (
    CatalogDecision,
    CatalogSource,
    DataCatalog,
    QualityScore,
    Sensitivity,
)

__all__ = [
    "CatalogDecision",
    "CatalogSource",
    "DataCatalog",
    "QualityScore",
    "Sensitivity",
]
