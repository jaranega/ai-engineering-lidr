"""The `Parser` protocol and the `ParseContext` passed to it (design D9).

A `Protocol`, not a base class: parsers share no implementation, and structural typing
lets a test (or a future XLSX parser) plug in without inheriting from anything, the same
pattern as `JobsRepository` and `MappingStore`.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar, Protocol, runtime_checkable

from app.ingestion.catalog.models import CatalogSource
from app.ingestion.documents.models import Document
from app.ingestion.loaders.filesystem import LoadedBlob


@dataclass(frozen=True)
class ParseContext:
    """What a parser needs beyond the blob. Built once per ingestion and reused for
    every blob, so all its documents share `source_version` and `ingested_at`."""

    source: CatalogSource
    source_version: str
    ingested_at: datetime


@runtime_checkable
class Parser(Protocol):
    supported_formats: ClassVar[set[str]]

    def parse(self, blob: LoadedBlob, context: ParseContext) -> Iterable[Document]: ...
