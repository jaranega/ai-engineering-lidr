"""Parser of the budget JSON files: one markdown `Document` per file (design D9).

Budgets are rendered to structured markdown, not `json.dumps`: serializing JSON to plain
text loses its hierarchy, while the `##` sections (Cliente, Total, Fases, Notas) are
anchors a section-based chunker can cut without parsing again. Values go in as they come
(`eur`, `TBD`): cleaning is not wired into ingestion. The markdown is Spanish, like the
documents themselves.
"""

import json
from collections.abc import Iterable, Mapping
from typing import Any, ClassVar

from app.ingestion.documents.models import Document, DocumentMetadata
from app.ingestion.loaders.filesystem import LoadedBlob
from app.ingestion.parsers.protocol import ParseContext

# Fixed text: the message must never echo the file content (design D7).
INVALID_BUDGET_MESSAGE = "budget JSON must be an object with a string 'budget_id'"

EXTRA_FIELDS = ("budget_id", "client_code", "currency", "total_amount", "signed_at")


class BudgetJsonParser:
    supported_formats: ClassVar[set[str]] = {"json"}

    def parse(self, blob: LoadedBlob, context: ParseContext) -> Iterable[Document]:
        payload = json.loads(blob.bytes_)
        if not isinstance(payload, dict) or not isinstance(payload.get("budget_id"), str):
            raise ValueError(INVALID_BUDGET_MESSAGE)
        source = context.source
        yield Document(
            # The path disambiguates versions of the same budget (`-v1`, `-v2`).
            id=f"{source.name}:{payload['budget_id']}:{blob.relative_path}",
            text=render_budget_markdown(payload),
            metadata=DocumentMetadata(
                source_name=source.name,
                source_version=context.source_version,
                ingested_at=context.ingested_at,
                lineage=list(source.lineage),
                sensitivity_pii_flags=list(source.sensitivity.pii_flags),
                sensitivity_access_level=source.sensitivity.access_level,
                location=blob.relative_path,
                extra={key: payload.get(key) for key in EXTRA_FIELDS},
            ),
        )


def _show(value: Any, missing: str) -> str:
    return missing if value is None else str(value)


def render_budget_markdown(payload: Mapping[str, Any]) -> str:
    """One H1 with the budget id, then one H2 per semantic block."""
    currency = _show(payload.get("currency"), "?")
    lines = [
        f"# Presupuesto {payload['budget_id']}",
        "",
        "## Cliente",
        f"- Nombre: {_show(payload.get('client_name'), '-')}",
        f"- Código interno: {_show(payload.get('client_code'), '-')}",
    ]
    if payload.get("contact"):
        lines.append(f"- Contacto: {payload['contact']}")
    if payload.get("contact_email"):
        lines.append(f"- Email: {payload['contact_email']}")
    lines += [
        "",
        "## Total",
        f"- Importe: {_show(payload.get('total_amount'), '?')} {currency}",
        f"- Firmado: {_show(payload.get('signed_at'), '-')}",
        "",
        "## Fases",
    ]
    phases = payload.get("phases") or []
    if not phases:
        lines.append("- (sin fases declaradas)")
    for phase in phases:
        lines.append(
            f"- **{_show(phase.get('name'), '?')}** — {_show(phase.get('weeks'), '?')} semanas · "
            f"{_show(phase.get('amount'), '?')} {currency}"
        )
    if payload.get("notes"):
        lines += ["", "## Notas", str(payload["notes"])]
    return "\n".join(lines) + "\n"
