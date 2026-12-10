"""Ingestion use case behind the HTTP API, and its process-wide factory (D5, D6).

`IngestionService` validates and creates the job (`start_run`, in the request), runs the
ingestion (`run`, the body of a `BackgroundTask`) and reads jobs (`get_job`). Documents
are counted and discarded: where they go is for S07 and S08 to decide.

The factory lives next to the service, like `get_session_store`, and is the only place in
`app/ingestion` that reads `app.config`. It loads the catalog once per process: a broken
catalog disables ingestion only (the POST answers 503 until a restart), never the
estimation API, and it is not reloaded. Any exception is caught, not just the expected
ones, so even a bug in the models cannot stop the app from starting; only its type is
logged, because `ValidationError` and `YAMLError` messages quote the file.
"""

from functools import lru_cache
from uuid import UUID

import structlog

from app.config import get_settings
from app.ingestion.catalog.loader import load_catalog
from app.ingestion.catalog.models import DataCatalog
from app.ingestion.jobs import InMemoryJobsRepository, Job, JobsRepository
from app.ingestion.loaders.filesystem import FileSystemLoader
from app.ingestion.orchestrator import IngestionRejected, check_includable, ingest_source
from app.ingestion.parsers.registry import ParserRegistry, default_registry

logger = structlog.get_logger(__name__)


class CatalogUnavailableError(RuntimeError):
    """The catalog could not be loaded at startup; ingestion stays off until a restart."""

    def __init__(self) -> None:
        super().__init__("catalog unavailable")


class IngestionService:
    """Thread-safe: the catalog is frozen, the loader, registry and parsers are
    stateless, and the jobs repository has its own lock."""

    def __init__(
        self,
        *,
        catalog: DataCatalog | None,
        loader: FileSystemLoader,
        registry: ParserRegistry,
        jobs: JobsRepository,
    ) -> None:
        self._catalog = catalog
        self._loader = loader
        self._registry = registry
        self._jobs = jobs

    @property
    def catalog(self) -> DataCatalog | None:
        """The catalog loaded at startup, or `None` if it failed."""
        return self._catalog

    def start_run(self, source_name: str) -> Job:
        """Create a `pending` job for an includable source.

        Raises `CatalogUnavailableError`, `UnknownSourceError` or
        `SourceNotIncludedError`; a rejection creates no job.
        """
        if self._catalog is None:
            raise CatalogUnavailableError()
        try:
            check_includable(self._catalog, source_name)
        except IngestionRejected as exc:
            logger.info("ingestion_rejected", source_name=source_name, reason=exc.reason)
            raise
        job = self._jobs.create(source_name)
        logger.info("ingestion_job_created", job_id=str(job.job_id), source_name=source_name)
        return job

    def run(self, job_id: UUID, source_name: str) -> None:
        """Run the ingestion of a job created by `start_run`. Never raises.

        An exception escaping a `BackgroundTask` is logged by uvicorn with its traceback,
        message and (with `rich`) local variables: the file content. The orchestrator has
        already failed the job and logged it; a rejection (the catalog does not change,
        so it should not happen) leaves the job untouched there, so it is failed here
        instead of staying `pending` forever.
        """
        try:
            if self._catalog is None:
                raise CatalogUnavailableError()
            ingest_source(
                catalog=self._catalog,
                source_name=source_name,
                loader=self._loader,
                registry=self._registry,
                jobs_repo=self._jobs,
                job_id=job_id,
            )
        except (IngestionRejected, CatalogUnavailableError) as exc:
            error_type = type(exc).__name__
            self._jobs.mark_failed(job_id, f"{error_type}: source cannot be ingested")
            logger.error(
                "ingestion_failed",
                job_id=str(job_id),
                source_name=source_name,
                error_type=error_type,
            )
        except Exception:  # already marked failed and logged by `ingest_source`
            return

    def get_job(self, job_id: UUID) -> Job | None:
        """The job, or `None` if it never existed, was evicted or the process restarted."""
        return self._jobs.get(job_id)


@lru_cache
def get_ingestion_service() -> IngestionService:
    """The ingestion service of the process (tests override or `cache_clear()` it).

    Logs `catalog_loaded` or `catalog_load_failed` once. Never raises because of the
    catalog; an invalid configuration still raises from `get_settings()`.
    """
    settings = get_settings()
    catalog: DataCatalog | None
    try:
        catalog = load_catalog(settings.catalog_path)
    except Exception as exc:  # any failure disables ingestion only
        logger.error("catalog_load_failed", error_type=type(exc).__name__)
        catalog = None
    else:
        logger.info(
            "catalog_loaded",
            version=catalog.version,
            sources_total=len(catalog.sources),
            sources_included=len(catalog.included_sources()),
        )
    return IngestionService(
        catalog=catalog,
        loader=FileSystemLoader(settings.ingestion_data_root),
        registry=default_registry(),
        jobs=InMemoryJobsRepository(),
    )
