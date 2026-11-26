"""The `Document` contract every parser produces (design D9, spec `document-ingestion`).

Flat on purpose: one `DocumentMetadata` holds what every consumer needs (source, catalog
version, lineage, sensitivity and location), and everything format-specific goes in
`extra`. That keeps the contract uniform across formats without a subtype per source,
and gives the chunkers of S07 their utterances and sections with filterable metadata.

`id` is deterministic and stable across ingestions of the same source, so a later index
can invalidate the chunks of a re-ingested document (`chunk_id = {document.id}::...`).
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_name: str
    source_version: str  # the `DataCatalog.version` at ingestion time
    ingested_at: datetime  # shared by every document of one ingestion
    lineage: list[str] = Field(default_factory=list)
    sensitivity_pii_flags: list[str] = Field(default_factory=list)
    sensitivity_access_level: str = "internal"
    location: str = ""  # POSIX path relative to the data root
    extra: dict[str, Any] = Field(default_factory=dict)


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    text: str
    metadata: DocumentMetadata
