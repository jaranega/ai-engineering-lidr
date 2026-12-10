"""The common `Document` contract: parsers produce it, every later step consumes it."""

from app.ingestion.documents.models import Document, DocumentMetadata

__all__ = ["Document", "DocumentMetadata"]
