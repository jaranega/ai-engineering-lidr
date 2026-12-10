"""Parser of the meeting transcripts (`.txt`), which come in two formats (design D9).

- **Tagged** (`[hh:mm(:ss)] Speaker: text`, 2024 onwards): one document per turn, with
  `speaker` and `timestamp` in `extra`. These are the utterances a topic-segmentation
  chunker works on. Lines without a tag are ignored, so a multi-line turn loses its
  continuation (accepted; the seed has none).
- **Legacy** (plain paragraphs, pre-2024): one document per blank-line separated block.
  It never invents a `speaker`.

A file is tagged when at least `TAGGED_MIN_LINES` lines match, so a stray bracketed time
in a legacy paragraph does not switch the mode. Bytes are decoded as `utf-8-sig`: still
UTF-8, but a BOM glued to the first tag would otherwise make that line not match.
"""

import re
from collections.abc import Iterable
from typing import Any, ClassVar

from app.ingestion.documents.models import Document, DocumentMetadata
from app.ingestion.loaders.filesystem import LoadedBlob
from app.ingestion.parsers.protocol import ParseContext

# [10:00:12] Laura Fernández: ...
TURN_PATTERN = re.compile(r"^\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*([^:]+?):\s*(.*)$")
TAGGED_MIN_LINES = 3
_BLOCK_SEPARATOR = re.compile(r"\n\s*\n")


def is_tagged(text: str) -> bool:
    matches = sum(1 for line in text.splitlines() if TURN_PATTERN.match(line.strip()))
    return matches >= TAGGED_MIN_LINES


class TranscriptTxtParser:
    supported_formats: ClassVar[set[str]] = {"txt"}

    def parse(self, blob: LoadedBlob, context: ParseContext) -> Iterable[Document]:
        text = blob.bytes_.decode("utf-8-sig", errors="replace")
        if is_tagged(text):
            return self._parse_tagged(text, blob, context)
        return self._parse_legacy(text, blob, context)

    def _parse_tagged(
        self, text: str, blob: LoadedBlob, context: ParseContext
    ) -> Iterable[Document]:
        prefix = f"{context.source.name}:{blob.relative_path}"
        # NNNN is the line index: stable while the file does not change, and it points
        # back to the original line.
        for index, line in enumerate(text.splitlines()):
            match = TURN_PATTERN.match(line.strip())
            if match is None:
                continue
            timestamp, speaker, content = (group.strip() for group in match.groups())
            if not content:
                continue
            yield Document(
                id=f"{prefix}:turn-{index:04d}",
                text=content,
                metadata=_metadata(
                    blob,
                    context,
                    {"speaker": speaker, "timestamp": timestamp, "format_mode": "tagged"},
                ),
            )

    def _parse_legacy(
        self, text: str, blob: LoadedBlob, context: ParseContext
    ) -> Iterable[Document]:
        prefix = f"{context.source.name}:{blob.relative_path}"
        blocks = (block.strip() for block in _BLOCK_SEPARATOR.split(text))
        for index, block in enumerate(b for b in blocks if b):
            yield Document(
                id=f"{prefix}:block-{index:04d}",
                text=block,
                metadata=_metadata(blob, context, {"format_mode": "legacy", "block_index": index}),
            )


def _metadata(blob: LoadedBlob, context: ParseContext, extra: dict[str, Any]) -> DocumentMetadata:
    source = context.source
    return DocumentMetadata(
        source_name=source.name,
        source_version=context.source_version,
        ingested_at=context.ingested_at,
        lineage=list(source.lineage),
        sensitivity_pii_flags=list(source.sensitivity.pii_flags),
        sensitivity_access_level=source.sensitivity.access_level,
        location=blob.relative_path,
        extra=extra,
    )
