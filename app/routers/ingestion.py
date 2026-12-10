"""Document ingestion endpoints: HTTP validation and error mapping only."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app.ingestion.orchestrator import SourceNotIncludedError, UnknownSourceError
from app.ingestion.service import (
    CatalogUnavailableError,
    IngestionService,
    get_ingestion_service,
)
from app.schemas import IngestionJobView, IngestionRunRequest, IngestionRunResponse

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


@router.post(
    "/runs",
    status_code=202,
    summary="Start the ingestion of a catalog source",
    response_model=IngestionRunResponse,
    responses={
        400: {"description": "The source decision is not `include`."},
        404: {"description": "The source is not in the catalog."},
        503: {"description": "The catalog could not be loaded."},
    },
)
def start_run(
    body: IngestionRunRequest,
    background_tasks: BackgroundTasks,
    service: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> IngestionRunResponse:
    try:
        job = service.start_run(body.source_name)
    except CatalogUnavailableError:
        raise HTTPException(503, detail={"reason": "catalog_unavailable"}) from None
    except UnknownSourceError as exc:
        raise HTTPException(
            404, detail={"reason": exc.reason, "source_name": exc.source_name}
        ) from None
    except SourceNotIncludedError as exc:
        raise HTTPException(
            400,
            detail={
                "reason": exc.reason,
                "source_name": exc.source_name,
                "decision": exc.decision.value,
                "decision_reason": exc.decision_reason,
            },
        ) from None
    background_tasks.add_task(service.run, job.job_id, job.source_name)
    return IngestionRunResponse(job_id=job.job_id, source_name=job.source_name, status=job.status)


@router.get(
    "/jobs/{job_id}",
    summary="Status of an ingestion job",
    response_model=IngestionJobView,
    responses={404: {"description": "Unknown, evicted or lost job."}},
)
def get_job(
    job_id: UUID,
    service: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> IngestionJobView:
    job = service.get_job(job_id)
    if job is None:
        raise HTTPException(404, detail="job not found")
    return IngestionJobView(
        job_id=job.job_id,
        source_name=job.source_name,
        status=job.status,
        documents_count=job.documents_count,
        error_message=job.error_message,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )
