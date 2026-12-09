"""document-ingestion: jobs in memory and the ingestion orchestrator."""

import os
import sys
import threading
from uuid import uuid4

import pytest
from structlog.testing import capture_logs

from app.ingestion.catalog.loader import load_catalog
from app.ingestion.jobs import MAX_JOBS, InMemoryJobsRepository, Job
from app.ingestion.loaders import FileSystemLoader
from app.ingestion.orchestrator import (
    IngestionRejected,
    SourceNotIncludedError,
    UnknownSourceError,
    failure_message,
    ingest_source,
)
from app.ingestion.parsers import default_registry
from app.ingestion.service import CatalogUnavailableError, IngestionService
from tests.ingestion.support import (
    CATALOG_FILE,
    SECRET,
    SEED_ROOT,
    catalog_dict,
    make_service,
    source_dict,
    write_catalog,
    write_json,
)

# --- Jobs ---


def test_job_lifecycle_pending_running_completed():
    """Requirement: Jobs en memoria / Scenario: Ciclo de vida."""
    repo = InMemoryJobsRepository()
    job = repo.create("fuente")
    assert (job.status, job.documents_count, job.finished_at) == ("pending", 0, None)
    assert job.error_message is None and job.started_at is not None
    repo.mark_running(job.job_id)
    assert repo.get(job.job_id).status == "running"
    repo.mark_completed(job.job_id, 6)
    done = repo.get(job.job_id)
    assert (done.status, done.documents_count) == ("completed", 6)
    assert done.finished_at is not None and done.error_message is None


def test_job_failed_transition_stores_message():
    """Requirement: Jobs en memoria (`mark_failed` guarda el mensaje y `finished_at`)."""
    repo = InMemoryJobsRepository()
    job = repo.create("fuente")
    repo.mark_failed(job.job_id, "KeyError: x")
    failed = repo.get(job.job_id)
    assert (failed.status, failed.error_message) == ("failed", "KeyError: x")
    assert failed.finished_at is not None


def test_job_is_immutable():
    """Requirement: Jobs en memoria (`Job` es inmutable)."""
    job = InMemoryJobsRepository().create("f")
    with pytest.raises(AttributeError):
        job.status = "completed"  # type: ignore[misc]


def test_repository_keeps_the_latest_1000_jobs():
    """Requirement: Jobs en memoria / Scenario: Tope de jobs."""
    repo = InMemoryJobsRepository()
    first = repo.create("f")
    for _ in range(MAX_JOBS - 1):
        repo.create("f")
    assert repo.get(first.job_id) is not None
    newest = repo.create("f")
    assert MAX_JOBS == 1000
    assert repo.get(first.job_id) is None
    assert repo.get(newest.job_id) is not None


def test_unknown_or_evicted_job_transitions_are_ignored():
    """Requirement: Jobs en memoria (ignora las transiciones de un `job_id` desconocido)."""
    repo = InMemoryJobsRepository(max_jobs=1)
    old = repo.create("f")
    repo.create("f")  # evicts `old`
    for action in (
        lambda: repo.mark_running(old.job_id),
        lambda: repo.mark_completed(old.job_id, 1),
        lambda: repo.mark_failed(old.job_id, "x"),
        lambda: repo.mark_running(uuid4()),
    ):
        action()
    assert repo.get(old.job_id) is None and repo.get(uuid4()) is None


def test_repository_is_thread_safe_under_concurrent_use():
    """Requirement: Jobs en memoria (segura entre hilos y con tope)."""
    repo = InMemoryJobsRepository(max_jobs=50)
    created: list[Job] = []
    errors: list[Exception] = []

    def worker() -> None:
        try:
            for _ in range(100):
                job = repo.create("f")
                created.append(job)
                repo.mark_running(job.job_id)
                repo.mark_completed(job.job_id, 1)
                repo.get(job.job_id)
        except Exception as exc:  # pragma: no cover - only on a real race
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(created) == 800
    survivors = [j for j in created if repo.get(j.job_id) is not None]
    assert len(survivors) == 50
    assert all(repo.get(j.job_id).status == "completed" for j in survivors)


# --- Orchestrator ---


@pytest.fixture
def catalog():
    return load_catalog(CATALOG_FILE)


def run(catalog, name, repo, job_id, root=SEED_ROOT):
    return ingest_source(
        catalog=catalog,
        source_name=name,
        loader=FileSystemLoader(root),
        registry=default_registry(),
        jobs_repo=repo,
        job_id=job_id,
    )


def test_ingest_seed_budgets_returns_six_documents_and_completes_the_job(catalog):
    """Requirement: Orquestación / Scenario: Ingesta correcta."""
    repo = InMemoryJobsRepository()
    job = repo.create("presupuestos_json")
    with capture_logs() as logs:
        docs = run(catalog, "presupuestos_json", repo, job.job_id)
    assert len(docs) == 6
    done = repo.get(job.job_id)
    assert (done.status, done.documents_count) == ("completed", 6)
    assert len({d.metadata.ingested_at for d in docs}) == 1
    names = [e["event"] for e in logs]
    assert names == ["ingestion_started", "ingestion_completed"]
    assert logs[0]["format"] == "json" and logs[1]["documents_count"] == 6
    assert "latency_ms" in logs[1] and logs[1]["job_id"] == str(job.job_id)


@pytest.mark.parametrize(
    ("name", "error"),
    [("transcripciones_txt", SourceNotIncludedError), ("no_existe", UnknownSourceError)],
)
def test_rejected_source_raises_without_touching_the_job(catalog, name, error):
    """Requirement: Orquestación / Scenario: Fuente en revisión."""
    repo = InMemoryJobsRepository()
    job = repo.create(name)
    with pytest.raises(error) as info:
        run(catalog, name, repo, job.job_id)
    assert isinstance(info.value, IngestionRejected)
    assert repo.get(job.job_id) == job  # unchanged: still pending


def test_rejection_carries_reason_and_catalog_decision(catalog):
    """Requirement: Orquestación (la familia `IngestionRejected` lleva el motivo)."""
    with pytest.raises(SourceNotIncludedError) as info:
        run(catalog, "rate_card_xlsx", InMemoryJobsRepository(), uuid4())
    assert info.value.reason == "source_not_included"
    assert info.value.decision == "exclude" and "actuality=1" in info.value.decision_reason
    assert UnknownSourceError.reason == "unknown_source"


def single_source_catalog(tmp_path, **overrides):
    path = write_catalog(tmp_path / "c.yaml", catalog_dict(source_dict(**overrides)))
    return load_catalog(path)


def test_corrupt_json_fails_the_job_without_content_or_file_names(tmp_path):
    """Requirement: Orquestación / Scenario: Fichero corrupto."""
    data = tmp_path / "data"
    write_json(data / "demo" / "a_nombre_secreto.json", {"budget_id": "BUDGET-2024-0001"})
    (data / "demo" / "b_nombre_secreto.json").write_text(
        f'{{"budget_id": "X", "notes": "{SECRET}" roto', encoding="utf-8"
    )
    catalog = single_source_catalog(tmp_path)
    repo = InMemoryJobsRepository()
    job = repo.create("fuente_demo")
    with capture_logs() as logs, pytest.raises(Exception) as info:  # noqa: B017
        run(catalog, "fuente_demo", repo, job.job_id, root=data)
    assert type(info.value).__name__ == "JSONDecodeError"
    failed = repo.get(job.job_id)
    assert failed.status == "failed" and failed.finished_at is not None
    assert failed.error_message == (
        "JSONDecodeError: could not parse json file #2 of the source (sorted order)"
    )
    for forbidden in (SECRET, "nombre_secreto", "b_nombre", str(data)):
        assert forbidden not in failed.error_message
        assert forbidden not in repr(logs)
    (event,) = [e for e in logs if e["event"] == "ingestion_failed"]
    assert event["error_type"] == "JSONDecodeError" and "exc_info" not in event


def test_format_without_parser_fails_the_job_with_key_error(tmp_path):
    """Requirement: Orquestación / Scenario: Formato sin parser."""
    catalog = single_source_catalog(tmp_path, format="xlsx", location="r.xlsx")
    repo = InMemoryJobsRepository()
    job = repo.create("fuente_demo")
    with pytest.raises(KeyError):
        run(catalog, "fuente_demo", repo, job.job_id, root=tmp_path)
    failed = repo.get(job.job_id)
    assert failed.status == "failed"  # never stuck in `running`
    assert failed.error_message == "KeyError: no parser registered for format 'xlsx'"


def test_missing_location_fails_with_file_not_found(tmp_path):
    """Requirement: API de ingesta / Scenario: Ingesta fallida (FileNotFoundError)."""
    catalog = single_source_catalog(tmp_path, location="no_existe")
    repo = InMemoryJobsRepository()
    job = repo.create("fuente_demo")
    with pytest.raises(FileNotFoundError):
        run(catalog, "fuente_demo", repo, job.job_id, root=tmp_path)
    assert repo.get(job.job_id).error_message == (
        "FileNotFoundError: source location 'no_existe' not found under the data root"
    )


def test_invalid_budget_shape_fails_with_value_error_and_no_content(tmp_path):
    """Design D7: a `ValueError` from the parser never echoes the file."""
    data = tmp_path / "data"
    write_json(data / "demo" / "a.json", {"budget_id": 5, "notes": SECRET})
    catalog = single_source_catalog(tmp_path)
    repo = InMemoryJobsRepository()
    job = repo.create("fuente_demo")
    with pytest.raises(ValueError):
        run(catalog, "fuente_demo", repo, job.job_id, root=data)
    message = repo.get(job.job_id).error_message
    assert message == "ValueError: could not parse json file #1 of the source (sorted order)"


def _skip_if_permissions_are_not_enforced() -> None:
    if sys.platform == "win32" or os.geteuid() == 0:
        pytest.skip("file permissions are not enforced (Windows or root)")


@pytest.fixture
def restore_permissions():
    """Paths registered here get their permissions back so `tmp_path` can be cleaned up."""
    paths = []
    yield paths.append
    for path in paths:
        path.chmod(0o755 if path.is_dir() else 0o644)


def test_unreadable_first_file_fails_as_a_read_error_not_a_location_error(
    tmp_path, restore_permissions
):
    """Requirement: Orquestación / Scenario: Primer fichero ilegible."""
    _skip_if_permissions_are_not_enforced()
    data = tmp_path / "data"
    first = write_json(data / "demo" / "a.json", {"budget_id": "BUDGET-2024-0001"})
    first.chmod(0o000)
    restore_permissions(first)
    catalog = single_source_catalog(tmp_path)
    repo = InMemoryJobsRepository()
    job = repo.create("fuente_demo")
    with pytest.raises(PermissionError):
        run(catalog, "fuente_demo", repo, job.job_id, root=data)
    failed = repo.get(job.job_id)
    assert failed.status == "failed"
    assert failed.error_message == (
        "PermissionError: could not read json file #1 of the source (sorted order)"
    )


def test_ordinal_counts_only_files_of_the_sources_format(tmp_path):
    """Requirement: Orquestación / Scenario: Ordinal por formato."""
    data = tmp_path / "data"
    (data / "demo").mkdir(parents=True)
    (data / "demo" / "a.md").write_text("# no es json", encoding="utf-8")
    write_json(data / "demo" / "b.json", {"budget_id": "BUDGET-2024-0001"})
    (data / "demo" / "c.json").write_text("{roto", encoding="utf-8")
    catalog = single_source_catalog(tmp_path)
    repo = InMemoryJobsRepository()
    job = repo.create("fuente_demo")
    with pytest.raises(Exception):  # noqa: B017
        run(catalog, "fuente_demo", repo, job.job_id, root=data)
    assert repo.get(job.job_id).error_message == (
        "JSONDecodeError: could not parse json file #2 of the source (sorted order)"
    )


def test_unlistable_folder_fails_as_a_list_error_not_as_an_empty_source(
    tmp_path, restore_permissions
):
    """Requirement: Orquestación / Scenario: Carpeta sin permisos (otro fallo al listar)."""
    _skip_if_permissions_are_not_enforced()
    data = tmp_path / "data"
    write_json(data / "demo" / "a.json", {"budget_id": "BUDGET-2024-0001"})
    (data / "demo").chmod(0o000)
    restore_permissions(data / "demo")
    catalog = single_source_catalog(tmp_path)
    repo = InMemoryJobsRepository()
    job = repo.create("fuente_demo")
    with pytest.raises(PermissionError):
        run(catalog, "fuente_demo", repo, job.job_id, root=data)
    failed = repo.get(job.job_id)
    assert (failed.status, failed.documents_count) == ("failed", 0)
    assert failed.error_message == "PermissionError: could not list source location 'demo'"


def test_failure_message_for_an_unexpected_phase_error_is_generic():
    """Requirement: Orquestación (tabla de mensajes: «Cualquier otro»)."""
    source = load_catalog(CATALOG_FILE).find("presupuestos_json")
    assert (
        failure_message(RuntimeError("x"), "setup", source, 0) == "RuntimeError: ingestion failed"
    )


# --- IngestionService.run ---


def test_service_run_never_raises_and_fails_the_job_on_rejection(tmp_path):
    """Requirement: Orquestación (`run` no propaga; un `IngestionRejected` marca `failed`)."""
    service = make_service(CATALOG_FILE, SEED_ROOT)
    job = service._jobs.create("rate_card_xlsx")  # bypass start_run to simulate a rejection
    with capture_logs() as logs:
        service.run(job.job_id, "rate_card_xlsx")
    failed = service.get_job(job.job_id)
    assert failed.status == "failed"
    assert failed.error_message.startswith("SourceNotIncludedError")
    assert [e["event"] for e in logs] == ["ingestion_failed"]


def test_service_run_swallows_parser_failures(tmp_path):
    """Requirement: Orquestación (`run` MUST NOT propagar excepciones)."""
    path = write_catalog(tmp_path / "c.yaml", catalog_dict(source_dict(location="faltan")))
    service = make_service(path, tmp_path)
    job = service.start_run("fuente_demo")
    service.run(job.job_id, "fuente_demo")  # must not raise
    assert service.get_job(job.job_id).status == "failed"


def test_service_start_run_rejections_create_no_job_and_log(tmp_path):
    """Requirement: Eventos / Scenario: Fuente rechazada (a nivel de servicio)."""
    service = make_service(CATALOG_FILE, SEED_ROOT)
    with capture_logs() as logs:
        with pytest.raises(UnknownSourceError):
            service.start_run("no_existe")
        with pytest.raises(SourceNotIncludedError):
            service.start_run("rate_card_xlsx")
    assert [(e["event"], e["reason"]) for e in logs] == [
        ("ingestion_rejected", "unknown_source"),
        ("ingestion_rejected", "source_not_included"),
    ]
    assert len(service._jobs._jobs) == 0


def test_service_without_catalog_raises_catalog_unavailable():
    """Requirement: Validación del catálogo (sin catálogo, la ingesta no está disponible)."""
    service = IngestionService(
        catalog=None,
        loader=FileSystemLoader(SEED_ROOT),
        registry=default_registry(),
        jobs=InMemoryJobsRepository(),
    )
    with pytest.raises(CatalogUnavailableError):
        service.start_run("presupuestos_json")
    job = service._jobs.create("presupuestos_json")
    service.run(job.job_id, "presupuestos_json")  # never raises
    assert service.get_job(job.job_id).status == "failed"
