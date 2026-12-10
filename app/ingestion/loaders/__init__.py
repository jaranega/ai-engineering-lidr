"""Loaders: enumerate a source and hand its raw bytes to the parsers."""

from app.ingestion.loaders.filesystem import FileSystemLoader, LoadedBlob

__all__ = ["FileSystemLoader", "LoadedBlob"]
