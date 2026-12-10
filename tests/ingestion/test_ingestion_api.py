"""document-ingestion / API de ingesta, data-catalog / arranque y observability / eventos."""

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app.ingestion.service import get_ingestion_service
from app.main import app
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

RUNS = "/api/v1/ingestion/runs"
JOBS = "/api/v1/ingestion/jobs"


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch):
    """Factory of a started client whose ingestion service reads a catalog in `tmp_path`."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake-lifespan")
    stack: list[TestClient] = []

    def factory(catalog_path, data_root) -> TestClient:
        service = make_service(catalog_path, data_root)
        app.dependency_overrides[get_ingestion_service] = lambda: service
        client = TestClient(app)
        client.__enter__()
        stack.append(client)
        return client

    yield factory
    for client in stack:
        client.__exit__(None, None, None)
    app.dependency_overrides.clear()


@pytest.fixture
def seed_client(api) -> TestClient:
    return api(CATALOG_FILE, SEED_ROOT)


def test_post_runs_returns_202_and_the_job_completes(seed_client):
    """Requirement: API de ingesta / Scenario: Ingesta lanzada y completada."""
    response = seed_client.post(RUNS, json={"source_name": "presupuestos_json"})
    assert response.status_code == 202
    body = response.json()
    assert set(body) == {"job_id", "source_name", "status"}
    assert body["status"] == "pending" and body["source_name"] == "presupuestos_json"
    job = seed_client.get(f"{JOBS}/{body['job_id']}")
    assert job.status_code == 200
    view = job.json()
    assert set(view) == {
        "job_id",
        "source_name",
        "status",
        "documents_count",
        "error_message",
        "started_at",
        "finished_at",
    }
    assert (view["status"], view["documents_count"]) == ("completed", 6)
    assert view["error_message"] is None and view["finished_at"] is not None


def test_responses_never_include_document_text(seed_client):
    """Requirement: API de ingesta (las respuestas no incluyen el texto de los documentos)."""
    response = seed_client.post(RUNS, json={"source_name": "presupuestos_json"})
    job = seed_client.get(f"{JOBS}/{response.json()['job_id']}")
    for text in (response.text, job.text):
        assert "Acme" not in text and "Presupuesto" not in text and "CLI-0042" not in text


def test_unknown_source_is_404_and_creates_no_job(seed_client):
    """Requirement: API de ingesta / Scenario: Fuente desconocida."""
    response = seed_client.post(RUNS, json={"source_name": "no_existe"})
    assert response.status_code == 404
    assert response.json() == {"detail": {"reason": "unknown_source", "source_name": "no_existe"}}
    service = app.dependency_overrides[get_ingestion_service]()
    assert len(service._jobs._jobs) == 0


def test_excluded_source_is_400_with_the_catalog_reason(seed_client):
    """Requirement: API de ingesta / Scenario: Fuente excluida."""
    response = seed_client.post(RUNS, json={"source_name": "rate_card_xlsx"})
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["reason"] == "source_not_included" and detail["decision"] == "exclude"
    assert detail["source_name"] == "rate_card_xlsx"
    assert "actuality=1" in detail["decision_reason"]
    assert detail["decision_reason"] == detail["decision_reason"].strip()


def test_review_source_is_400_with_decision_review(seed_client):
    """Requirement: API de ingesta (400 con `decision` `review`)."""
    response = seed_client.post(RUNS, json={"source_name": "transcripciones_txt"})
    assert response.status_code == 400
    assert response.json()["detail"]["decision"] == "review"


def test_extra_field_is_422(seed_client):
    """Requirement: API de ingesta / Scenario: Campo adicional."""
    response = seed_client.post(RUNS, json={"source_name": "presupuestos_json", "force": True})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "body", [{}, {"source_name": ""}, {"source_name": "x" * 129}, {"source_name": 5}]
)
def test_invalid_body_is_422(seed_client, body):
    """Requirement: API de ingesta (`source_name` de 1 a 128 caracteres; 422 si no es válido)."""
    assert seed_client.post(RUNS, json=body).status_code == 422


def test_source_name_length_limits_are_inclusive(seed_client):
    """Requirement: API de ingesta (1 y 128 caracteres son válidos)."""
    assert seed_client.post(RUNS, json={"source_name": "x"}).status_code == 404
    assert seed_client.post(RUNS, json={"source_name": "x" * 128}).status_code == 404


def test_unknown_job_is_404(seed_client):
    """Requirement: API de ingesta / Scenario: Job inexistente."""
    response = seed_client.get(f"{JOBS}/{uuid4()}")
    assert response.status_code == 404 and response.json() == {"detail": "job not found"}


def test_job_id_that_is_not_a_uuid_is_422(seed_client):
    """Requirement: API de ingesta (GET 422 si `job_id` no es un UUID)."""
    assert seed_client.get(f"{JOBS}/no-es-uuid").status_code == 422


def test_failed_ingestion_returns_202_and_a_failed_job(api, tmp_path):
    """Requirement: API de ingesta / Scenario: Ingesta fallida."""
    path = write_catalog(tmp_path / "c.yaml", catalog_dict(source_dict(location="no_existe")))
    client = api(path, tmp_path)
    response = client.post(RUNS, json={"source_name": "fuente_demo"})
    assert response.status_code == 202
    view = client.get(f"{JOBS}/{response.json()['job_id']}").json()
    assert view["status"] == "failed" and view["finished_at"] is not None
    assert "FileNotFoundError" in view["error_message"]


def test_format_without_parser_over_http_is_failed_not_running(api, tmp_path):
    """Requirement: Orquestación / Scenario: Formato sin parser (por HTTP)."""
    path = write_catalog(
        tmp_path / "c.yaml", catalog_dict(source_dict(format="xlsx", location="r.xlsx"))
    )
    (tmp_path / "r.xlsx").write_bytes(b"x")
    client = api(path, tmp_path)
    job_id = client.post(RUNS, json={"source_name": "fuente_demo"}).json()["job_id"]
    view = client.get(f"{JOBS}/{job_id}").json()
    assert view["status"] == "failed" and "KeyError" in view["error_message"]


def test_catalog_unavailable_is_503_and_jobs_endpoint_still_works(api, monkeypatch):
    """Requirement: API de ingesta (503 con catálogo no disponible) y GET sigue funcionando."""
    from app.ingestion.jobs import InMemoryJobsRepository
    from app.ingestion.loaders import FileSystemLoader
    from app.ingestion.parsers import default_registry
    from app.ingestion.service import IngestionService

    service = IngestionService(
        catalog=None,
        loader=FileSystemLoader(SEED_ROOT),
        registry=default_registry(),
        jobs=InMemoryJobsRepository(),
    )
    app.dependency_overrides[get_ingestion_service] = lambda: service
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    with TestClient(app) as client:
        response = client.post(RUNS, json={"source_name": "presupuestos_json"})
        assert response.status_code == 503
        assert response.json() == {"detail": {"reason": "catalog_unavailable"}}
        assert client.get(f"{JOBS}/{uuid4()}").status_code == 404
    app.dependency_overrides.clear()


# --- Startup (real factory, no overrides) ---


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch):
    """Start the app with the real `get_ingestion_service`; returns `(logs, client_factory)`.

    `configure_logging` is neutralized so that `capture_logs` keeps its processors.
    """
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake-lifespan")
    monkeypatch.setattr("app.main.configure_logging", lambda settings: None)

    def run(catalog_path, data_root=SEED_ROOT, after=None):
        monkeypatch.setenv("CATALOG_PATH", str(catalog_path))
        monkeypatch.setenv("INGESTION_DATA_ROOT", str(data_root))
        with capture_logs() as logs, TestClient(app) as client:
            if after is not None:
                after(client)
        return logs

    return run


def test_startup_with_valid_catalog_logs_catalog_loaded(start):
    """Requirement: Validación en el arranque / Scenario: Arranque con catálogo válido."""
    logs = start(CATALOG_FILE)
    (loaded,) = [e for e in logs if e["event"] == "catalog_loaded"]
    assert (loaded["version"], loaded["sources_total"], loaded["sources_included"]) == (
        "1.0.0",
        3,
        1,
    )
    assert not [e for e in logs if e["event"] == "catalog_load_failed"]


def test_startup_with_valid_catalog_ingests_via_settings_paths(start):
    """Requirement: Configuración de la ingesta / Scenario: Ruta configurada."""
    seen = {}

    def after(client):
        job = client.post(RUNS, json={"source_name": "presupuestos_json"}).json()
        seen.update(client.get(f"{JOBS}/{job['job_id']}").json())

    start(CATALOG_FILE, after=after)
    assert (seen["status"], seen["documents_count"]) == ("completed", 6)


def test_startup_with_missing_catalog_starts_and_disables_ingestion(start, tmp_path):
    """Requirement: Validación en el arranque / Scenario: Arranque con catálogo roto."""
    result = {}

    def after(client):
        result["health"] = client.get("/health").status_code
        result["post"] = client.post(RUNS, json={"source_name": "presupuestos_json"})

    logs = start(tmp_path / "no_existe.yaml", after=after)
    (failed,) = [e for e in logs if e["event"] == "catalog_load_failed"]
    assert failed["error_type"] == "FileNotFoundError" and set(failed) >= {"error_type"}
    assert result["health"] == 200
    assert result["post"].status_code == 503


@pytest.mark.parametrize(
    ("content", "error_type"),
    [("version: [roto\n  - : :", "ParserError"), ("version: '1'\n", "ValidationError")],
)
def test_startup_with_invalid_catalog_logs_only_the_error_type(
    start, tmp_path, content, error_type
):
    """Requirement: Validación en el arranque (sin el contenido del fichero)."""
    path = tmp_path / "c.yaml"
    path.write_text(content, encoding="utf-8")
    logs = start(path)
    (failed,) = [e for e in logs if e["event"] == "catalog_load_failed"]
    assert failed["error_type"] == error_type
    assert "roto" not in repr(failed) and set(failed) <= {"event", "error_type", "log_level"}


def test_catalog_is_not_reloaded_after_fixing_the_file(start, tmp_path):
    """Requirement: Validación en el arranque / Scenario: Sin recarga en caliente."""
    path = tmp_path / "c.yaml"
    result = {}

    def after(client):
        first = client.post(RUNS, json={"source_name": "fuente_demo"}).status_code
        write_catalog(path, catalog_dict(source_dict(location="ahi")))  # fix without restart
        (tmp_path / "ahi").mkdir()
        write_json(tmp_path / "ahi" / "a.json", {"budget_id": "BUDGET-2024-0001"})
        result["codes"] = (
            first,
            client.post(RUNS, json={"source_name": "fuente_demo"}).status_code,
        )

    start(path, data_root=tmp_path, after=after)
    assert result["codes"] == (503, 503)
    # After a restart (new process-wide service) the fixed catalog applies.
    get_ingestion_service.cache_clear()
    result.clear()

    def after_restart(client):
        result["code"] = client.post(RUNS, json={"source_name": "fuente_demo"}).status_code

    start(path, data_root=tmp_path, after=after_restart)
    assert result["code"] == 202


# --- Observability ---


def test_completed_ingestion_logs_started_and_completed(api):
    """Requirement: Eventos / Scenario: Ingesta registrada."""
    client = api(CATALOG_FILE, SEED_ROOT)
    with capture_logs() as logs:
        job = client.post(RUNS, json={"source_name": "presupuestos_json"}).json()
    names = [e["event"] for e in logs]
    assert names == ["ingestion_job_created", "ingestion_started", "ingestion_completed"]
    created, started, completed = logs
    assert created["job_id"] == started["job_id"] == completed["job_id"] == job["job_id"]
    assert created["source_name"] == "presupuestos_json"
    assert started["format"] == "json" and completed["documents_count"] == 6
    assert isinstance(completed["latency_ms"], int)


def test_rejected_source_logs_ingestion_rejected(api):
    """Requirement: Eventos / Scenario: Fuente rechazada."""
    client = api(CATALOG_FILE, SEED_ROOT)
    with capture_logs() as logs:
        client.post(RUNS, json={"source_name": "rate_card_xlsx"})
        client.post(RUNS, json={"source_name": "no_existe"})
    rejected = [e for e in logs if e["event"] == "ingestion_rejected"]
    assert [(e["source_name"], e["reason"]) for e in rejected] == [
        ("rate_card_xlsx", "source_not_included"),
        ("no_existe", "unknown_source"),
    ]


def test_failed_ingestion_logs_error_type_only(api, tmp_path):
    """Requirement: Eventos (`ingestion_failed`: `job_id`, `source_name` y `error_type`)."""
    path = write_catalog(tmp_path / "c.yaml", catalog_dict(source_dict(location="nada")))
    client = api(path, tmp_path)
    with capture_logs() as logs:
        client.post(RUNS, json={"source_name": "fuente_demo"})
    (failed,) = [e for e in logs if e["event"] == "ingestion_failed"]
    assert failed["error_type"] == "FileNotFoundError"
    assert set(failed) == {"event", "log_level", "job_id", "source_name", "error_type"}


VALID = {"budget_id": "BUDGET-2024-0001", "client_name": "X", "notes": SECRET}
MALFORMED = f'{{"budget_id": "BUDGET-2024-0001", "notes": "{SECRET}" ¡roto!'


def secret_data(tmp_path, malformed: bool):
    data = tmp_path / "data"
    (data / "demo").mkdir(parents=True)
    if malformed:
        (data / "demo" / "a.json").write_text(MALFORMED, encoding="utf-8")
    else:
        write_json(data / "demo" / "a.json", VALID)
    return write_catalog(tmp_path / "c.yaml", catalog_dict(source_dict())), data


@pytest.mark.parametrize("malformed", [False, True], ids=["valid_json", "malformed_json"])
def test_marker_is_absent_from_structlog_events_and_the_get_response(api, tmp_path, malformed):
    """Requirement: Eventos / Scenario: Ingesta sin contenido en los logs (eventos y GET)."""
    catalog_path, data = secret_data(tmp_path, malformed)
    client = api(catalog_path, data)
    with capture_logs() as logs:
        post = client.post(RUNS, json={"source_name": "fuente_demo"})
        get = client.get(f"{JOBS}/{post.json()['job_id']}")
    assert SECRET not in repr(logs) and SECRET not in post.text and SECRET not in get.text
    assert get.json()["status"] == ("failed" if malformed else "completed")
    assert logs, "events must have been captured"


@pytest.mark.parametrize("malformed", [False, True], ids=["valid_json", "malformed_json"])
def test_marker_is_absent_from_rendered_logs_at_debug_level(
    monkeypatch, capsys, caplog, tmp_path, malformed
):
    """Requirement: Eventos / Scenario: Ingesta sin contenido (LOG_LEVEL=DEBUG, salida real)."""
    catalog_path, data = secret_data(tmp_path, malformed)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake-lifespan")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("CATALOG_PATH", str(catalog_path))
    monkeypatch.setenv("INGESTION_DATA_ROOT", str(data))
    with TestClient(app) as client:
        post = client.post(RUNS, json={"source_name": "fuente_demo"})
        get = client.get(f"{JOBS}/{post.json()['job_id']}")
    captured = capsys.readouterr()
    output = captured.out + captured.err + caplog.text
    assert "ingestion_started" in output  # real logging was active
    assert SECRET not in output and SECRET not in get.text
    assert json.loads(get.text)["job_id"] == post.json()["job_id"]
