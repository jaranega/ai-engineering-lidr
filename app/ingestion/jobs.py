"""Ingestion jobs: the `JobsRepository` interface and its in-memory implementation (D6).

A job moves `pending -> running -> completed | failed`: `IngestionService.start_run`
creates it, the background task moves it, and `GET /ingestion/jobs/{id}` reads it.

The in-memory repository is volatile (lost on restart, one per worker), like the
sessions. S08 swaps it for a Postgres one behind the same `Protocol`; only the factory
changes, never the router nor the orchestrator.
"""

import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from uuid import UUID

JobStatus = Literal["pending", "running", "completed", "failed"]

# Jobs kept per process; the oldest is evicted beyond it (about 0.5 KB each).
MAX_JOBS = 1000


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Job:
    job_id: UUID
    source_name: str
    status: JobStatus
    documents_count: int
    error_message: str | None
    started_at: datetime  # creation time (UTC), as in the live session
    finished_at: datetime | None


class JobsRepository(Protocol):
    def create(self, source_name: str) -> Job: ...

    def get(self, job_id: UUID) -> Job | None: ...

    def mark_running(self, job_id: UUID) -> None: ...

    def mark_completed(self, job_id: UUID, documents_count: int) -> None: ...

    def mark_failed(self, job_id: UUID, error_message: str) -> None: ...


class InMemoryJobsRepository:
    """Thread-safe, capped store of immutable `Job` snapshots.

    A `threading.Lock`, not asyncio: the sync endpoints and the background task run in
    Starlette's threadpool. Each transition replaces the job inside the lock, so `get`
    never sees a half-updated one. Beyond `max_jobs` the oldest job is evicted; if it
    was still running, its later transitions find an unknown id and are ignored.
    """

    def __init__(self, max_jobs: int = MAX_JOBS, clock: Callable[[], datetime] = utc_now) -> None:
        if max_jobs < 1:
            raise ValueError("max_jobs must be at least 1")
        self._max_jobs = max_jobs
        self._clock = clock
        self._jobs: OrderedDict[UUID, Job] = OrderedDict()
        self._lock = threading.Lock()

    def create(self, source_name: str) -> Job:
        job = Job(
            job_id=uuid.uuid4(),
            source_name=source_name,
            status="pending",
            documents_count=0,
            error_message=None,
            started_at=self._clock(),
            finished_at=None,
        )
        with self._lock:
            self._jobs[job.job_id] = job
            while len(self._jobs) > self._max_jobs:
                self._jobs.popitem(last=False)
        return job

    def get(self, job_id: UUID) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def mark_running(self, job_id: UUID) -> None:
        self._update(job_id, status="running")

    def mark_completed(self, job_id: UUID, documents_count: int) -> None:
        self._update(
            job_id, status="completed", documents_count=documents_count, finished_at=self._clock()
        )

    def mark_failed(self, job_id: UUID, error_message: str) -> None:
        self._update(
            job_id, status="failed", error_message=error_message, finished_at=self._clock()
        )

    def _update(self, job_id: UUID, **changes: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:  # unknown or evicted: ignored by design
                self._jobs[job_id] = replace(job, **changes)
