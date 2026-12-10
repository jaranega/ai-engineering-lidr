"""Orchestrator: catalog + loader + parser into one synchronous ingestion (D6, D7, D13).

`check_includable` is the single "can this source be ingested" rule. The service applies
it before creating a job (so 404 and 400 never create one) and `ingest_source` applies it
again as a guard, without touching the job.

Unlike the live session, `registry.get` runs inside the `try`: an `include` source whose
format has no parser ends `failed` (`KeyError`), not `running` forever.

Errors never carry content (design D7). The job's `error_message` is built here from what
the orchestrator knows (the phase, the catalog's location and format, and the file
ordinal), never from `str(exc)`: Pydantic, `json` and friends echo their input, and
`JSONDecodeError.doc` holds the whole document. Never a file path either: budget file
names are `BUDGET_ID`s (a catalog `pii_flag`) and `GET /jobs` has no authentication.

The run goes through four phases: `setup` (parser lookup) → `list` (the loader lists the
location without reading) → `load` and `parse`, file by file. Listing first tells a
missing or unlistable location apart from an unreadable first file. The ordinal counts the
source's files of its format in the loader's alphabetical order, and the message names the
format (`json file #2`), so it is enough to find the file locally.

Logs carry `error_type` only, never `exc_info` (it would print the message and, with
`rich`, the locals).
"""

import time
from datetime import UTC, datetime
from typing import ClassVar, Literal
from uuid import UUID

import structlog

from app.ingestion.catalog.models import CatalogDecision, CatalogSource, DataCatalog
from app.ingestion.documents.models import Document
from app.ingestion.jobs import JobsRepository
from app.ingestion.loaders.filesystem import FileSystemLoader
from app.ingestion.parsers.protocol import ParseContext
from app.ingestion.parsers.registry import ParserRegistry

logger = structlog.get_logger(__name__)

RejectionReason = Literal["unknown_source", "source_not_included"]
_Phase = Literal["setup", "list", "load", "parse"]


class IngestionRejected(Exception):
    """The source cannot be ingested: unknown, or its decision is not `include`.

    The message is fixed; the data travels in attributes (`source_name` is client input
    and is logged only as the `ingestion_rejected` field).
    """

    reason: ClassVar[RejectionReason]

    def __init__(self, source_name: str, message: str) -> None:
        super().__init__(message)
        self.source_name = source_name


class UnknownSourceError(IngestionRejected):
    reason = "unknown_source"

    def __init__(self, source_name: str) -> None:
        super().__init__(source_name, "source not found in the catalog")


class SourceNotIncludedError(IngestionRejected):
    reason = "source_not_included"

    def __init__(self, source: CatalogSource) -> None:
        super().__init__(source.name, "source decision is not 'include'")
        self.decision: CatalogDecision = source.decision
        self.decision_reason: str = source.decision_reason


def check_includable(catalog: DataCatalog, source_name: str) -> CatalogSource:
    """The catalog source named `source_name` if it can be ingested.

    Raises `UnknownSourceError` or `SourceNotIncludedError`.
    """
    source = catalog.find(source_name)
    if source is None:
        raise UnknownSourceError(source_name)
    if source.decision is not CatalogDecision.INCLUDE:
        raise SourceNotIncludedError(source)
    return source


def failure_message(exc: Exception, phase: _Phase, source: CatalogSource, ordinal: int) -> str:
    """`"<ExceptionType>: <fixed text>"` for a failed job (design D7 table, fix change D5).

    Only the catalog (repository code) and counters go into the text. `ordinal` is the
    1-based position, among the listed files of the source's format, of the file being
    read (`load`) or parsed (`parse`); it is ignored in the other phases.
    """
    error_type = type(exc).__name__
    if phase == "setup" and isinstance(exc, KeyError):
        detail = f"no parser registered for format '{source.format}'"
    elif phase == "list" and isinstance(exc, FileNotFoundError):
        detail = f"source location '{source.location}' not found under the data root"
    elif phase == "list":
        detail = f"could not list source location '{source.location}'"
    elif phase == "load":
        detail = f"could not read {source.format} file #{ordinal} of the source (sorted order)"
    elif phase == "parse":
        detail = f"could not parse {source.format} file #{ordinal} of the source (sorted order)"
    else:
        detail = "ingestion failed"
    return f"{error_type}: {detail}"


def ingest_source(
    *,
    catalog: DataCatalog,
    source_name: str,
    loader: FileSystemLoader,
    registry: ParserRegistry,
    jobs_repo: JobsRepository,
    job_id: UUID,
) -> list[Document]:
    """Ingest one `include` source synchronously and return its documents.

    Raises `IngestionRejected` without touching the job if the source cannot be ingested.
    Any other failure marks the job `failed` (design D7 message), logs `ingestion_failed`
    and re-raises.
    """
    source = check_includable(catalog, source_name)
    jobs_repo.mark_running(job_id)
    log = logger.bind(job_id=str(job_id), source_name=source_name)
    log.info("ingestion_started", format=source.format)
    start = time.perf_counter()

    documents: list[Document] = []
    phase: _Phase = "setup"
    ordinal = 0
    try:
        parser = registry.get(source.format)
        context = ParseContext(
            source=source, source_version=catalog.version, ingested_at=datetime.now(UTC)
        )
        phase = "list"
        relative_paths = loader.list_files(source.location, {source.format})
        for relative_path in relative_paths:
            ordinal += 1  # read by `failure_message` if this file fails
            phase = "load"
            blob = loader.read(relative_path)
            phase = "parse"
            documents.extend(parser.parse(blob, context))
    except Exception as exc:
        jobs_repo.mark_failed(job_id, failure_message(exc, phase, source, ordinal))
        log.error("ingestion_failed", error_type=type(exc).__name__)
        raise

    jobs_repo.mark_completed(job_id, len(documents))
    log.info(
        "ingestion_completed",
        documents_count=len(documents),
        latency_ms=int((time.perf_counter() - start) * 1000),
    )
    return documents
