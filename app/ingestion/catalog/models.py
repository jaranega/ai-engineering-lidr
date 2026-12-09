"""Pydantic models of the data-source catalog (design D5, spec `data-catalog`).

The catalog is the contract between what exists and what ingestion trusts. Each source
carries an explicit decision: `include` (ingested), `review` (known issues, waiting for an
owner's sign-off: kept, not ingested) or `exclude`. Anything but `include` needs a reason,
so leaving a source out is a defensible call, not a silent omission.

All models are frozen and reject unknown fields: one catalog instance is shared by every
request and background thread of the process, and a typo in the YAML must fail loudly.
"""

import re
from datetime import datetime
from enum import StrEnum
from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Source names travel in URLs and logs: ASCII only (`str.islower()` would accept `ñ`).
SOURCE_NAME_PATTERN = re.compile(r"[a-z0-9_]+")

_CATALOG_CONFIG = ConfigDict(extra="forbid", frozen=True)

AccessLevel = Literal["public", "internal", "confidential"]
SourceFormat = Literal["json", "txt", "xlsx", "docx", "pdf", "csv"]


def _strip_text(value: object) -> object:
    """Strip free-text fields: YAML folded blocks (`>`) end in a newline that would
    otherwise reach the HTTP 400 `decision_reason`. Non-strings are left to validation."""
    return value.strip() if isinstance(value, str) else value


class CatalogDecision(StrEnum):
    INCLUDE = "include"
    REVIEW = "review"
    EXCLUDE = "exclude"


class QualityScore(BaseModel):
    """Per-dimension score on a 1-5 scale, anchored in measured facts (see `inspect`)."""

    model_config = _CATALOG_CONFIG

    completeness: int = Field(ge=1, le=5)
    consistency: int = Field(ge=1, le=5)
    actuality: int = Field(ge=1, le=5)
    reliability: int = Field(ge=1, le=5)


class Sensitivity(BaseModel):
    """Whether a source holds PII and which kinds; travels into every `Document`."""

    model_config = _CATALOG_CONFIG

    has_pii: bool
    pii_flags: list[str] = Field(default_factory=list)
    access_level: AccessLevel = "internal"


class CatalogSource(BaseModel):
    """One audited source. `location` is relative to `INGESTION_DATA_ROOT`.

    An absolute `location` (POSIX or Windows) is rejected: it would not move between
    machines. `..` is allowed, because the catalog is reviewed code.
    """

    model_config = _CATALOG_CONFIG

    name: str
    description: str = ""
    location: str
    owners: list[str] = Field(default_factory=list)
    format: SourceFormat
    volume_estimate: str = ""
    refresh_declared: str = ""  # what the owner says
    refresh_observed: str = ""  # what the inspection measured
    quality: QualityScore
    sensitivity: Sensitivity
    lineage: list[str] = Field(default_factory=list)
    decision: CatalogDecision
    decision_reason: str = ""
    last_audited: datetime | None = None

    _strip_free_text = field_validator(
        "description",
        "volume_estimate",
        "refresh_declared",
        "refresh_observed",
        "decision_reason",
        mode="before",
    )(_strip_text)

    @field_validator("name")
    @classmethod
    def _name_is_snake_case(cls, value: str) -> str:
        if not SOURCE_NAME_PATTERN.fullmatch(value):
            raise ValueError(
                "source name must be lowercase ASCII snake_case (a-z, 0-9 and _): "
                "it identifies the source in the ingestion API"
            )
        return value

    @field_validator("location")
    @classmethod
    def _location_is_relative(cls, value: str) -> str:
        # `anchor` covers Windows drives (`C:\data`) and UNC shares (`\\server\share`).
        if PurePosixPath(value).is_absolute() or PureWindowsPath(value).anchor:
            raise ValueError(
                "source location must be a path relative to INGESTION_DATA_ROOT, "
                "not an absolute path"
            )
        return value

    @model_validator(mode="after")
    def _non_include_requires_reason(self) -> Self:
        if self.decision is not CatalogDecision.INCLUDE and not self.decision_reason:
            raise ValueError(f"decision '{self.decision}' requires a non-empty decision_reason")
        return self


class DataCatalog(BaseModel):
    """The whole catalog, versioned in git next to the code."""

    model_config = _CATALOG_CONFIG

    version: str
    description: str = ""
    sources: list[CatalogSource]

    _strip_description = field_validator("description", mode="before")(_strip_text)

    @field_validator("sources")
    @classmethod
    def _names_are_unique(cls, sources: list[CatalogSource]) -> list[CatalogSource]:
        seen: set[str] = set()
        for source in sources:
            if source.name in seen:
                raise ValueError(f"duplicate source name in catalog: {source.name}")
            seen.add(source.name)
        return sources

    def included_sources(self) -> list[CatalogSource]:
        return [s for s in self.sources if s.decision is CatalogDecision.INCLUDE]

    def find(self, name: str) -> CatalogSource | None:
        return next((s for s in self.sources if s.name == name), None)
