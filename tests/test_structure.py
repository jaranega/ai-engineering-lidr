"""Project structure required by the exercise (`ci-pipeline` spec)."""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import CONFIG_ENV_VARS

REPO_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_FILES = [
    "app/__init__.py",
    "app/main.py",
    "app/config.py",
    "app/routers/__init__.py",
    "app/routers/estimations.py",
    "app/services/__init__.py",
    "app/services/llm_service.py",
    "app/context/__init__.py",
    "app/context/examples.py",
    "app/domain.py",
    "app/prompts/__init__.py",
    "app/prompts/loader.py",
    "app/prompts/language.py",
    "app/prompts/estimation/v3/system.j2",
    "app/prompts/estimation/v3/user.j2",
    "app/prompts/estimation/v3/examples.j2",
    "app/prompts/estimation/v4/system.j2",
    "app/prompts/estimation/v4/user.j2",
    "app/prompts/estimation/v4/examples.j2",
    "app/prompts/estimation/v4/project_metadata.j2",
    "app/prompts/estimation/v5/system.j2",
    "app/prompts/estimation/v5/user.j2",
    "app/prompts/estimation/v5/examples.j2",
    "app/prompts/estimation/v5/project_metadata.j2",
    "app/prompts/estimation/v5/conversation_summary.j2",
    "app/prompts/estimation/v5/audience.j2",
    "app/prompts/estimation/v6/system.j2",
    "app/prompts/estimation/v6/user.j2",
    "app/prompts/estimation/v6/examples.j2",
    "app/prompts/estimation/v6/project_metadata.j2",
    "app/prompts/estimation/v6/conversation_summary.j2",
    "app/prompts/estimation/v6/audience.j2",
    "app/prompts/critic/v1/system.j2",
    "app/prompts/critic/v1/user.j2",
    "app/services/critic.py",
    "app/services/boss.py",
    "app/services/errors.py",
    "evals/__init__.py",
    "evals/dataset.py",
    "evals/metrics.py",
    "evals/run.py",
    "evals/golden_dataset.json",
    "evals/stress/__init__.py",
    "evals/stress/scenarios.py",
    "evals/stress/metrics.py",
    "evals/stress/run.py",
    "evals/stress/report.py",
    "evals/stress/fixtures/build_pdfs.py",
    "app/prompts/conversation_summary/v1/system.j2",
    "app/prompts/conversation_summary/v1/user.j2",
    "app/prompts/anchor_classifier/v1/system.j2",
    "app/prompts/anchor_classifier/v1/user.j2",
    "app/routers/sessions.py",
    "app/ingestion/__init__.py",
    "app/ingestion/architecture.py",
    "app/ingestion/orchestrator.py",
    "app/ingestion/jobs.py",
    "app/ingestion/service.py",
    "app/ingestion/catalog/__init__.py",
    "app/ingestion/catalog/models.py",
    "app/ingestion/catalog/loader.py",
    "app/ingestion/catalog/inspect.py",
    "app/ingestion/documents/__init__.py",
    "app/ingestion/documents/models.py",
    "app/ingestion/loaders/__init__.py",
    "app/ingestion/loaders/filesystem.py",
    "app/ingestion/parsers/__init__.py",
    "app/ingestion/parsers/protocol.py",
    "app/ingestion/parsers/registry.py",
    "app/ingestion/parsers/budget_json.py",
    "app/ingestion/parsers/transcript_txt.py",
    "app/ingestion/cleaning/__init__.py",
    "app/ingestion/cleaning/budget_records.py",
    "app/ingestion/cleaning/schemas.py",
    "app/ingestion/cleaning/policy.py",
    "app/ingestion/pii/__init__.py",
    "app/ingestion/pii/analyzer.py",
    "app/ingestion/pii/recognizers.py",
    "app/ingestion/pii/pseudonymizer.py",
    "app/ingestion/pii/mapping_store.py",
    "app/routers/ingestion.py",
    "data/catalog/catalog.yaml",
    "scripts/demo_cleaning_s06.py",
    "scripts/demo_pii_s06.py",
    "app/services/session_service.py",
    "app/services/memory.py",
    "app/sessions/__init__.py",
    "app/sessions/models.py",
    "app/sessions/store.py",
    "app/sessions/metadata.py",
    "app/sessions/tier.py",
    "app/sessions/compression/__init__.py",
    "app/sessions/compression/anchors.py",
    "app/sessions/compression/policy.py",
    "app/attachments/__init__.py",
    "app/attachments/extractor.py",
    "app/estimation/__init__.py",
    "app/estimation/schema.py",
    "app/estimation/compute.py",
    "app/estimation/render.py",
    "app/estimation/examples.py",
    "app/guardrails/__init__.py",
    "app/guardrails/input.py",
    "app/services/moderation.py",
    "app/services/cache.py",
    "app/schemas.py",
    "streamlit_app.py",
    ".env.example",
    ".gitignore",
    "pyproject.toml",
    "README.md",
    "Dockerfile",
    ".dockerignore",
    "docker-compose.yml",
    "app/embedding_pipeline/__init__.py",
    "app/embedding_pipeline/schemas.py",
    "app/embedding_pipeline/chunker.py",
    "app/embedding_pipeline/embedder.py",
    "app/embedding_pipeline/similarity.py",
    "app/embedding_pipeline/service.py",
    "app/embedding_pipeline/compare.py",
    "app/embedding_pipeline/SANITY_CHECK.md",
    "app/routers/embeddings.py",
    "scripts/compare.py",
    "data/budgets_sample.json",
]


@pytest.mark.parametrize("relative_path", REQUIRED_FILES)
def test_required_file_exists(relative_path):
    """Requirement: Validación de la estructura / Scenarios: fichero, Streamlit, Docker."""
    assert (REPO_ROOT / relative_path).is_file(), f"Missing required file: {relative_path}"


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


# Only app/services (and app/config.py, which resolves models offline) may use these.
FORBIDDEN_OUTSIDE_SERVICES = {"litellm", "redis", "openai", "anthropic"}


@pytest.mark.parametrize(
    "relative_path",
    [
        "app/main.py",
        "app/schemas.py",
        "app/routers/__init__.py",
        "app/routers/estimations.py",
        "app/context/__init__.py",
        "app/context/examples.py",
        "app/domain.py",
        "app/prompts/__init__.py",
        "app/prompts/loader.py",
        "app/prompts/language.py",
        "app/estimation/__init__.py",
        "app/estimation/schema.py",
        "app/estimation/compute.py",
        "app/estimation/render.py",
        "app/estimation/examples.py",
        "app/guardrails/__init__.py",
        "app/guardrails/input.py",
        "app/routers/sessions.py",
        "app/sessions/__init__.py",
        "app/sessions/models.py",
        "app/sessions/store.py",
        "app/sessions/metadata.py",
        "app/attachments/__init__.py",
        "app/attachments/extractor.py",
        "streamlit_app.py",
    ],
)
def test_layers_outside_services_do_not_import_llm_or_cache_libraries(relative_path):
    """Design D2: routers, schemas, UI and context never import litellm, redis or LLM SDKs."""
    assert not _imported_roots(REPO_ROOT / relative_path) & FORBIDDEN_OUTSIDE_SERVICES


def test_only_services_and_config_import_litellm_and_redis():
    """Tasks 2.8 / 5.7: `litellm` and `redis` stay inside `app/services` and `app/config.py`."""
    allowed = {"app/config.py": set(), "app/embedding_pipeline/embedder.py": {"openai"}}
    offenders = []
    for path in (REPO_ROOT / "app").rglob("*.py"):
        relative = path.relative_to(REPO_ROOT).as_posix()
        if relative == "app/config.py" or relative.startswith("app/services/"):
            continue
        if _imported_roots(path) & FORBIDDEN_OUTSIDE_SERVICES - allowed.get(relative, set()):
            offenders.append(relative)
    assert offenders == []


def test_openai_and_anthropic_sdks_are_not_used_anywhere_in_the_app():
    """Design D1: the SDK adapters were removed; the app never imports the vendor SDKs.

    Exceptions: `app/services/moderation.py`, which builds the OpenAI client with a short
    timeout that `litellm.moderation` accepts as `client` (structured output design D8), and
    `app/embedding_pipeline/embedder.py`, which calls the OpenAI embeddings API directly
    (llm-provider / Scenario: Excepción acotada de los embeddings).
    """
    allowed = {
        "app/services/moderation.py": {"openai"},
        "app/embedding_pipeline/embedder.py": {"openai"},
    }
    offenders = []
    for path in [*(REPO_ROOT / "app").rglob("*.py"), REPO_ROOT / "streamlit_app.py"]:
        relative = path.relative_to(REPO_ROOT).as_posix()
        used = _imported_roots(path) & {"openai", "anthropic"}
        if used - allowed.get(relative, set()):
            offenders.append(relative)
    assert offenders == []


def test_instructor_is_only_imported_by_the_services_layer():
    """Design D6: Instructor stays in `app/services` (the schema never depends on it)."""
    offenders = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "app").rglob("*.py")
        if "instructor" in _imported_roots(path)
        and not path.relative_to(REPO_ROOT).as_posix().startswith("app/services/")
    ]
    assert offenders == []


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
    return modules


@pytest.mark.parametrize(
    "package", ["app/estimation", "app/guardrails"], ids=["estimation", "guardrails"]
)
def test_estimation_and_guardrails_never_import_services_or_prompts(package):
    """Tasks 5.4: `estimation` and `guardrails` have no cycles with `services` / `prompts`."""
    for path in (REPO_ROOT / package).glob("*.py"):
        modules = _imported_modules(path)
        assert not {
            m for m in modules if m.startswith(("app.services", "app.prompts", "app.routers"))
        }, path.name


def test_estimation_package_depends_only_on_domain_context_and_itself():
    """Design D4: layer rules of `app/estimation`."""
    for path in (REPO_ROOT / "app/estimation").glob("*.py"):
        internal = {m for m in _imported_modules(path) if m == "app" or m.startswith("app.")}
        assert all(
            m.startswith(("app.domain", "app.context", "app.estimation")) for m in internal
        ), (path.name, internal)


def test_guardrails_input_imports_nothing_from_the_app():
    """Design D8: `app/guardrails/input.py` is pure stdlib."""
    internal = {
        m
        for m in _imported_modules(REPO_ROOT / "app/guardrails/input.py")
        if m == "app" or m.startswith("app.")
    }
    assert internal == set()


def test_prompts_folder_has_v3_to_v6_with_their_templates():
    """prompt-templates / Scenario: Estructura de las versiones (v3, v4, v5 y v6)."""
    base = REPO_ROOT / "app/prompts/estimation"
    folders = {p.name for p in base.iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert folders == {"v3", "v4", "v5", "v6"}
    assert {p.name for p in (base / "v3").iterdir()} == {"system.j2", "user.j2", "examples.j2"}
    assert {p.name for p in (base / "v4").iterdir()} == {
        "system.j2",
        "user.j2",
        "examples.j2",
        "project_metadata.j2",
    }
    assert {p.name for p in (base / "v5").iterdir()} == {
        "system.j2",
        "user.j2",
        "examples.j2",
        "project_metadata.j2",
        "conversation_summary.j2",
        "audience.j2",
    }
    assert {p.name for p in (base / "v6").iterdir()} == {p.name for p in (base / "v5").iterdir()}


@pytest.mark.parametrize("package", ["app/sessions", "app/attachments"])
def test_sessions_and_attachments_do_not_import_services_llm_or_instructor(package):
    """ci-pipeline / Scenario: Capas sin dependencias del LLM."""
    paths = list((REPO_ROOT / package).rglob("*.py"))  # includes sessions/compression
    assert paths
    for path in paths:
        modules = _imported_modules(path)
        assert not {m for m in modules if m.startswith(("app.services", "app.prompts"))}, path.name
        assert not _imported_roots(path) & {"litellm", "instructor", "fastapi"}, path.name


def test_session_memory_modules_are_part_of_the_layer_check():
    """ci-pipeline / Scenario: Capas sin dependencias del LLM (compression y tier)."""
    names = {p.name for p in (REPO_ROOT / "app/sessions").rglob("*.py")}
    assert {"tier.py", "anchors.py", "policy.py"} <= names


def test_memory_prompt_folders_only_contain_v1_with_system_and_user():
    """prompt-templates / Scenario: Carpetas de los prompts de memoria."""
    for name in ("conversation_summary", "anchor_classifier"):
        base = REPO_ROOT / "app/prompts" / name
        dirs = {p.name for p in base.iterdir() if p.is_dir() and p.name != "__pycache__"}
        assert dirs == {"v1"}
        assert {p.name for p in (base / "v1").iterdir()} == {"system.j2", "user.j2"}


def test_attachments_package_never_imports_fastapi_nor_services():
    """attachments / Requirement: Tipos admitidos (la extracción no importa FastAPI)."""
    for path in (REPO_ROOT / "app/attachments").glob("*.py"):
        assert "fastapi" not in _imported_roots(path)
        assert not {m for m in _imported_modules(path) if m.startswith("app.services")}


def test_session_prompt_versions_are_a_single_list_matching_the_folders():
    """prompt-templates / Scenario: Versiones publicadas."""
    from app.prompts.loader import PUBLISHED_PROMPT_VERSIONS

    base = REPO_ROOT / "app/prompts/estimation"
    folders = {p.name for p in base.iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert folders == set(PUBLISHED_PROMPT_VERSIONS)


def test_retired_prompt_versions_and_thinking_are_gone():
    """Specs REMOVED: Versión v2 y Razonamiento extendido."""
    from app import schemas
    from app.services.llm_service import GenerationOptions, LLMCallOptions

    base = REPO_ROOT / "app/prompts/estimation"
    assert not (base / "v1").exists() and not (base / "v2").exists()
    assert "thinking_budget" not in GenerationOptions.__dataclass_fields__
    assert "thinking_budget" not in LLMCallOptions.__dataclass_fields__
    assert "thinking_budget" not in schemas.EstimationRequest.model_fields


def test_provider_adapters_of_the_sdks_are_gone():
    """Spec REMOVED: Selección de proveedor por configuración (adaptadores de SDK retirados)."""
    from app.services import llm_service

    assert not hasattr(llm_service, "OpenAIProvider")
    assert not hasattr(llm_service, "AnthropicProvider")
    assert not hasattr(llm_service, "build_provider_by_name")


def test_streamlit_app_imports_nothing_from_the_service_nor_llm_libraries():
    """estimation-form-ui / Scenario: Sin dependencias del servicio."""
    roots = _imported_roots(REPO_ROOT / "streamlit_app.py")
    assert not roots & {"app", "litellm", "redis", "openai", "anthropic"}


def test_dockerignore_is_an_allowlist():
    """container-runtime / Requirement: Contexto de build en lista blanca."""
    lines = [
        line.strip()
        for line in (REPO_ROOT / ".dockerignore").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert lines[0] == "*"
    allowed = {line.removeprefix("!") for line in lines if line.startswith("!")}
    assert allowed == {"pyproject.toml", "uv.lock", "app/", "data/"}
    assert "**/__pycache__" in lines


def test_dockerfile_follows_the_image_requirements():
    """container-runtime / Requirement: Imagen Docker de la API (estática, sin construir)."""
    text = (REPO_ROOT / "Dockerfile").read_text()
    assert "--locked" in text and "--no-default-groups" in text
    assert "USER " in text and "USER root" not in text
    assert "EXPOSE 8000" in text
    assert "HEALTHCHECK" in text and "/health" in text
    assert "uvicorn" in text and "app.main:app" in text
    uv_images = [line for line in text.splitlines() if "astral-sh/uv:" in line]
    assert uv_images and all(":latest" not in line for line in uv_images)
    assert "streamlit" not in text
    assert ".env" not in text.replace(".env.example", "")


def test_compose_has_api_and_redis_with_local_ports_and_no_streamlit():
    """container-runtime / Requirement: docker-compose con Redis (estático, sin Docker)."""
    text = (REPO_ROOT / "docker-compose.yml").read_text()
    assert "streamlit" not in text.lower()
    assert "env_file" in text and "redis://redis:6379/0" in text
    assert "service_healthy" in text and "healthcheck" in text
    assert "redis:7.4-alpine" in text
    assert '"--save", ""' in text and '"--appendonly", "no"' in text
    assert '"127.0.0.1:8000:8000"' in text
    assert '"127.0.0.1:6379:6379"' in text
    assert text.count("ports:") == 2  # no other published port


def test_domain_module_imports_no_other_app_module():
    """Design D2 / tasks 1.3: `app.domain` depends only on pydantic and the standard library."""
    assert not {root for root in _imported_roots(REPO_ROOT / "app/domain.py") if root == "app"}
    code = (
        "import sys, app.domain; "
        "print(sorted(m for m in sys.modules if m == 'app' or m.startswith('app.')))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        env={k: v for k, v in os.environ.items() if k not in CONFIG_ENV_VARS},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "['app', 'app.domain']"


def test_retired_chat_and_streaming_artifacts_are_gone():
    """Specs REMOVED: SSE, chat y contexto CAG (S04 design D10)."""
    from app import schemas
    from app.services import llm_service

    for name in (
        "MessageText",
        "ConversationMessage",
        "StreamEstimationRequest",
        "ContextResponse",
    ):
        assert not hasattr(schemas, name)
    for name in ("two_phase", "stream_chat", "EstimationStream", "build_estimation_prompt"):
        assert not hasattr(llm_service, name)
    assert not hasattr(llm_service.EstimationService, "stream_chat")


def test_critic_prompts_folder_has_only_v1_with_its_templates():
    """prompt-templates / Scenario: Carpeta del Critic."""
    base = REPO_ROOT / "app/prompts/critic"
    folders = {p.name for p in base.iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert folders == {"v1"}
    assert {p.name for p in (base / "v1").iterdir()} == {"system.j2", "user.j2"}


def test_app_never_imports_evals():
    """offline-evals: `evals/` depends on `app/`, never the other way around."""
    offenders = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "app").rglob("*.py")
        if "evals" in _imported_roots(path)
    ]
    assert offenders == []


@pytest.mark.parametrize(
    "relative_path", ["app/services/boss.py", "app/services/critic.py", "app/services/errors.py"]
)
def test_boss_critic_and_errors_import_neither_litellm_nor_instructor(relative_path):
    """actor-critic-boss: the decision logic is pure; the provider is passed in."""
    assert not _imported_roots(REPO_ROOT / relative_path) & {"litellm", "instructor"}


def test_boss_does_not_import_the_llm_service():
    """Design s05-acb D5: `boss.py` does not depend on `llm_service` (`critic.py` only
    references it under TYPE_CHECKING, for annotations).
    """
    assert "app.services.llm_service" not in _imported_modules(REPO_ROOT / "app/services/boss.py")


def test_stress_test_deliverables_exist():
    """cag-stress-test / Scenario: Entregables y ci-pipeline / Scenario: Falta el informe."""
    report = REPO_ROOT / "evals/stress/REPORT.md"
    results = REPO_ROOT / "evals/stress/results.csv"
    assert report.is_file(), "Missing required file: evals/stress/REPORT.md"
    assert results.is_file(), "Missing required file: evals/stress/results.csv"
    assert len(results.read_text(encoding="utf-8").splitlines()) - 1 >= 50  # header excluded


def test_stress_test_pdf_fixtures_are_gitignored():
    """ci-pipeline / Requirement: `evals/stress/fixtures/*.pdf` ignorado por git."""
    result = subprocess.run(
        ["git", "check-ignore", "-q", "evals/stress/fixtures/attach_20kb.pdf"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, "evals/stress/fixtures/*.pdf must be gitignored"


# --- S06 live: data ingestion (ci-pipeline / Estructura y cobertura de la ingesta) ---

INGESTION_FORBIDDEN_ROOTS = {"litellm", "instructor", "openai", "anthropic"}
HEAVY_ROOTS = {"pandas", "pandera", "presidio_analyzer", "spacy", "faker"}
# S07 (D13): the pipeline and the modules the API loads use the stdlib for vector maths.
NUMERIC_ROOTS = {"numpy", "sklearn"}
HEAVY_APP_PACKAGES = ("app.ingestion.cleaning", "app.ingestion.pii")

# Modules (and subpackages) the API loads: the image does not install the `data` group.
API_LOADED = [
    "app/main.py",
    "app/schemas.py",
    "app/ingestion/__init__.py",
    "app/ingestion/orchestrator.py",
    "app/ingestion/jobs.py",
    "app/ingestion/service.py",
    "app/ingestion/architecture.py",
]
API_LOADED_PACKAGES = [
    "app/routers",
    "app/ingestion/catalog",
    "app/ingestion/documents",
    "app/ingestion/loaders",
    "app/ingestion/parsers",
    "app/embedding_pipeline",
]


def _api_loaded_paths() -> list[Path]:
    paths = [REPO_ROOT / p for p in API_LOADED]
    for package in API_LOADED_PACKAGES:
        paths.extend(sorted((REPO_ROOT / package).rglob("*.py")))
    return paths


def test_ingestion_never_imports_services_prompts_or_llm_sdks():
    """ci-pipeline / Estructura y cobertura de la ingesta (capas sin LLM)."""
    paths = list((REPO_ROOT / "app/ingestion").rglob("*.py"))
    assert len(paths) >= 25
    for path in paths:
        modules = _imported_modules(path)
        relative = path.relative_to(REPO_ROOT).as_posix()
        assert not {m for m in modules if m.startswith(("app.services", "app.prompts"))}, relative
        assert not _imported_roots(path) & INGESTION_FORBIDDEN_ROOTS, relative


@pytest.mark.parametrize(
    "path", _api_loaded_paths(), ids=lambda p: p.relative_to(REPO_ROOT).as_posix()
)
def test_api_loaded_modules_do_not_import_cleaning_pii_or_data_libraries(path):
    """ci-pipeline / Scenario: La API importa una dependencia pesada."""
    modules = _imported_modules(path)
    assert not {m for m in modules if m.startswith(HEAVY_APP_PACKAGES)}, path.name
    assert not _imported_roots(path) & HEAVY_ROOTS, path.name
    assert not _imported_roots(path) & NUMERIC_ROOTS, path.name


def test_api_loaded_rule_covers_the_expected_modules():
    """ci-pipeline (la regla cubre el router, los subpaquetes y los módulos de la API)."""
    names = {p.relative_to(REPO_ROOT).as_posix() for p in _api_loaded_paths()}
    assert {
        "app/routers/ingestion.py",
        "app/ingestion/catalog/loader.py",
        "app/ingestion/parsers/transcript_txt.py",
        "app/ingestion/loaders/filesystem.py",
        "app/ingestion/documents/models.py",
        "app/ingestion/service.py",
        "app/routers/embeddings.py",
        "app/embedding_pipeline/similarity.py",
        "app/embedding_pipeline/service.py",
    } <= names
    assert not any("cleaning" in n or "/pii/" in n for n in names)


def test_importing_the_app_does_not_load_the_data_group_packages():
    """ci-pipeline: `import app.main` in a clean process loads none of the heavy packages."""
    code = (
        "import sys, app.main; "
        "heavy = ('pandas', 'pandera', 'presidio_analyzer', 'spacy', 'faker', "
        "'app.ingestion.cleaning', 'app.ingestion.pii'); "
        "print(sorted(m for m in sys.modules "
        "if any(m == h or m.startswith(h + '.') for h in heavy)))"
    )
    env = {k: v for k, v in os.environ.items() if k not in CONFIG_ENV_VARS}
    env["OPENAI_API_KEY"] = "sk-fake"
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


# --- S07: embedding pipeline (ci-pipeline / Estructura y cobertura del pipeline) ---

PIPELINE_FORBIDDEN_ROOTS = {
    "litellm",
    "instructor",
    "anthropic",
    "numpy",
    "sklearn",
    "scikit_learn",
}


def test_embedding_pipeline_only_embedder_imports_openai():
    """ci-pipeline / Scenario: SDK fuera del embedder (y capas del pipeline sin LLM ni numpy)."""
    paths = sorted((REPO_ROOT / "app/embedding_pipeline").rglob("*.py"))
    assert {p.name for p in paths} >= {"embedder.py", "service.py", "chunker.py", "compare.py"}
    for path in paths:
        relative = path.relative_to(REPO_ROOT).as_posix()
        roots = _imported_roots(path)
        assert not roots & PIPELINE_FORBIDDEN_ROOTS, relative
        modules = _imported_modules(path)
        assert not {m for m in modules if m.startswith(("app.services", "app.ingestion"))}, relative
        if path.name == "embedder.py":
            assert "openai" in roots
        else:
            assert "openai" not in roots, relative


def test_embeddings_router_does_not_import_openai():
    """ci-pipeline / Scenario: SDK fuera del embedder (router)."""
    assert "openai" not in _imported_roots(REPO_ROOT / "app/routers/embeddings.py")
