# CLAUDE.md — Estimador de software con LLMs (AI-Engineering 2026/10, LIDR)

Contexto persistente para todas las sesiones de Claude Code en este repositorio.

## Qué es este proyecto

Servicio que recibe la **descripción tipada de un proyecto** (desde S04, desde un formulario; hasta S03, la transcripción de una reunión con cliente) y devuelve una **estimación de software** generada por un LLM.
Es el "Proyecto 1" del programa AI Engineering de LIDR y **evoluciona sesión a sesión** en este mismo repo:

| Sesión | Hito | Rama |
|---|---|---|
| S02 | Scaffolding FastAPI + arquitectura **CAG** (contexto estático en el prompt), `POST /api/v1/estimate`, `GET /health`, CI | `session-02` |
| S03 | Cliente Streamlit (`streamlit_app.py`: chat multi-turno + streaming, in-process sobre `app/services`); en directo (puesta al día en `session-04`): LiteLLM con fallback, caché exact-match en Redis, structlog, SSE y Docker | `session-03` |
| S04 | Formulario tipado (Pydantic + enums), prompts Jinja2 versionados (`prompts/estimation/v1/`), tests de templates | `session-04` |
| S05 | Puesta al día con el directo de S04 (salida estructurada con Instructor, guardrails de entrada) y ejercicio: sesiones con memoria conversacional (ventana deslizante + `project_metadata`) y adjuntos PDF/DOCX | `session-05` |
| S05 directo | Puesta al día con el directo de S05: memoria con anclas y resumen acumulativo (`app/sessions/compression/`, `app/services/memory.py`) y tier de audiencia dinámico (`app/sessions/tier.py`), prompt `v5`; Actor-Critic-Boss opcional (`app/services/{critic,boss}.py`, prompt `v6`) y evals deterministas (`evals/`) | `session-06` |
| S06 | Stress test del CAG: evento `turn_observed`, endpoint de depuración opcional (`DEBUG_ENDPOINTS`) y `evals/stress/` (escenarios, PDF sintéticos, métricas de presupuesto y deriva, runner CSV e informe `REPORT.md`) | `session-06` |
| S06 directo | Puesta al día con el directo de S06 (sin Postgres): catálogo de fuentes versionado (`data/catalog/catalog.yaml`, `app/ingestion/catalog/`), contrato `Document`, loader y parsers JSON/TXT, API de ingesta `POST /api/v1/ingestion/runs` + `GET /api/v1/ingestion/jobs/{id}` con jobs en memoria, CLIs de auditoría y de decisión CAG/RAG, limpieza pandas + pandera (`app/ingestion/cleaning/`) y seudonimización con Presidio en español (`app/ingestion/pii/`, no conectadas a la ingesta) | `session-07` |
| S07 | Pipeline mínimo de embeddings (`app/embedding_pipeline/`): presupuestos JSON con componentes (`data/budgets_sample.json`), chunker estructural (un componente por chunk con cabecera de contexto), embeddings `text-embedding-3-small` con el SDK de OpenAI (lotes de 100, reintentos ante rate limit), `POST /api/v1/embeddings/ingest` sin persistencia, CLI de similitud coseno (`python -m app.embedding_pipeline.compare`) y `SANITY_CHECK.md` | `session-07` |
| S08+ | pgvector, recuperación, evaluación… | — |

Enunciados y material de referencia: `/Users/javiaranega/claude/AIEngineer-notas/` (carpeta por módulo, `00_ejercicio-*.md` es el enunciado de cada sesión).
Las notas son de otra edición (2026/09) pero el contenido es el mismo: **ignorar sus fechas límite y los destinatarios de email** que aparecen en ellas.
Solución oficial (solo si hay bloqueo total): https://github.com/LIDR-academy-temp/ai-engineering (ramas `session_N` con la solución y `session_N_live` con lo hecho en directo; a partir de S05 algunas usan dos dígitos, p. ej. `session_06`). Los enlaces `LIDR-academy/ai-engineering` de las notas están desactualizados.

## Reglas de colaboración (IMPORTANTE)

- **El criterio del usuario es el último.** No des nada por hecho: ante cualquier ambigüedad de alcance, diseño, naming o dependencia, **pregunta** antes de decidir.
- Trabajamos con **Spec-Driven Development usando OpenSpec**: ningún cambio de comportamiento se implementa sin un *change* aprobado en `openspec/changes/`.
- Cada decisión de diseño no trivial queda registrada en el `design.md` del change correspondiente (con alternativas descartadas).
- Lo que se diseñe hoy debe **habilitar** la siguiente sesión sin sobreingeniería: abstracciones mínimas, sin implementar adelantado lo que el curso trabajará en directo.

## Flujo SDD con OpenSpec

1. `/opsx:explore` — pensar/aclarar antes de proponer (opcional).
2. `/opsx:propose <idea>` — crea `openspec/changes/<change>/` con `proposal.md`, `design.md`, `specs/` (deltas) y `tasks.md`.
3. **Revisión humana** del change. No se implementa hasta que el usuario lo apruebe.
4. `/opsx:apply` — implementar tareas marcándolas en `tasks.md`.
5. `openspec validate --strict` + tests + ruff en verde.
6. `/opsx:archive` — mueve el change a `archive/` y actualiza `openspec/specs/` (la fuente de verdad).

## Harness: subagentes y automatizaciones

La sesión principal actúa como **orquestadora**: aplica el flujo de OpenSpec y delega cada tarea al subagente que es dueño de esa capa (`.claude/agents/`). Las rutas de cada agente se respetan por instrucción, y el orquestador comprueba que se cumplen.

| Agente | Modelo | Rutas que le pertenecen | Cuándo |
|---|---|---|---|
| `architect` | opus | solo `openspec/changes/**/design.md` | tras `/opsx:propose` y en cambios transversales |
| `backend-engineer` | sonnet | `pyproject.toml`, `app/{main,config,domain,schemas}.py`, `app/routers/`, `app/attachments/`, `.github/workflows/` | `/opsx:apply` |
| `ai-engineer` | opus | `app/services/`, `app/context/`, `app/prompts/`, `app/estimation/`, `app/guardrails/`, `app/sessions/` (incluidos `compression/` y `tier.py`; y `app/services/session_service.py`, `memory.py`, `critic.py` y `boss.py`), `evals/` (dataset, métricas y runner; los tests de `tests/evals/` son de `qa-engineer`), `app/ingestion/` (incluidos `cleaning/` y `pii/`), `app/embedding_pipeline/`, `data/` y `scripts/` | `/opsx:apply` y revisión de la calidad de los prompts |
| `frontend-engineer` | sonnet | `streamlit_app.py`, `.streamlit/` | `/opsx:apply`, interfaz Streamlit (desde S03) |
| `qa-engineer` | sonnet | `tests/`, `samples/` | `/opsx:apply`, de escenarios a tests |

- Ningún subagente decide por el usuario: las dudas vuelven al orquestador, que es quien pregunta.
- **Hook** `PostToolUse` (`.claude/hooks/ruff-on-edit.sh`): ejecuta `ruff format` y `ruff check --fix` sobre cada `.py` editado y devuelve a Claude los errores que no puede corregir.
- **Permisos** preaprobados en `.claude/settings.json`: `uv run/sync/lock/tree`, `openspec`, y `git status/diff/log/show/branch`. Los commits, el push y las acciones en GitHub siguen requiriendo confirmación.
- **Roadmap del harness**: `code-reviewer` y la skill `delivery` al cerrar S02; `frontend-engineer` añadido en S03; las skills `llm-integration` y `prompt-versioning`, y valorar un `eval-engineer` en S04 o después. Se añaden solo cuando hacen falta.

Naming de changes: `sNN-<verbo>-<qué>` en kebab-case (p. ej. `s02-add-cag-estimation-service`), para trazar change ↔ sesión.

## Git y entregas

- Repo único **público** en GitHub con todos los ejercicios. `main` contiene la base y el último estado entregado.
- **Una rama por sesión** con ejercicio (`session-02`, `session-03`, … o el nombre que exija el enunciado). Cada rama parte de la anterior; tras la entrega se mergea a `main`.
- Entrega: email a **sisley@lidr.co** (único destinatario) indicando la sesión y el enlace completo a la rama; siempre en el mismo hilo para agrupar las entregas.
- Commits pequeños con **Conventional Commits en inglés** (`feat:`, `fix:`, `chore:`, `docs:`, `test:`, `ci:`). Nunca commitear `.env`.
- No hacer commit/push/PR sin que el usuario lo pida.

## Idioma

- Specs de OpenSpec, README y documentación: **español**.
- Código, identificadores, comentarios, docstrings y mensajes de commit: **inglés**.

## Stack y convenciones técnicas

- **Python 3.12** (mínimo 3.11), gestor **uv** (`uv add`, `uv run`; nunca `pip install`).
- **FastAPI** + **uvicorn**, **Pydantic v2** y **pydantic-settings** para configuración desde `.env`.
- Proveedores LLM: **OpenAI** (`gpt-4o-mini`) y **Anthropic** (`claude-haiku-4-5`) vía **LiteLLM** (`litellm==1.106.4`, fijada), con modelo primario (`PRIMARY_MODEL`) y de respaldo (`FALLBACK_MODEL`). Salida estructurada con **Instructor** (`instructor==1.17.0`, fijada) en `Mode.TOOLS` sobre el Router de LiteLLM; nunca se le pasa `context`/`validation_context` (renderizaría los mensajes como plantillas). Solo `app/services` y `app/config.py` importan LiteLLM o Instructor; no se usan los SDK directamente, salvo el cliente de OpenAI que `app/services/moderation.py` pasa a `litellm.moderation` para fijar un timeout (LiteLLM no lo admite en esa llamada) y los **embeddings** (S07): `app/embedding_pipeline/embedder.py` llama a `client.embeddings.create` con el SDK de OpenAI, sin LiteLLM ni fallback (los vectores de modelos distintos no son comparables). Ningún otro módulo de `app/embedding_pipeline/` importa `openai`, LiteLLM, Instructor, `anthropic`, `app.services` ni `app.ingestion`; el tokenizador `cl100k_base` se lee de la copia que trae LiteLLM (`TIKTOKEN_CACHE_DIR`), nunca se descarga. Sin numpy ni scikit-learn en los módulos que carga la API.
- Caché exact-match en **Redis** (`REDIS_URL`, opcional) y logs con **structlog** (`structlog.get_logger(__name__)`); nunca se registran transcripciones, prompts, respuestas ni keys.
- Adjuntos: **pypdf** (PDF) y **python-docx** (DOCX), extracción local en `app/attachments`; `python-multipart` para los formularios multipart de FastAPI.
- Ingesta (S06 directo): **PyYAML** para el catálogo (dependencia de la API). Grupo de dependencias **`data`** (por defecto en desarrollo y CI, **fuera de la imagen Docker**): **pandas** + **pandera** (limpieza y validación), **presidio-analyzer** + **spaCy** con el modelo `es_core_news_md` fijado por URL en `uv.lock` (nunca se descarga en ejecución) y **Faker** (seudónimos). `app/ingestion` no importa LiteLLM, Instructor ni `app.services`, y los módulos que carga la API nunca importan `app/ingestion/{cleaning,pii}` ni esas librerías.
- Calidad: **ruff** (lint + format) y **pytest**. Los tests **nunca** llaman a APIs reales (LLM mockeado).
- CI: **GitHub Actions** en cada push/PR → `uv sync`, `ruff check`, `ruff format --check`, `pytest`, `openspec validate --all --strict`.

### Arquitectura (capas)

```
app/
├── main.py          # FastAPI app, routers, /health
├── config.py        # Settings (BaseSettings) + get_settings()
├── domain.py        # Enums y entrada tipada (EstimationInput); sin imports de app
├── schemas.py       # Contrato HTTP (EstimationRequest hereda de EstimationInput)
├── routers/         # HTTP: validación de entrada/salida, sin lógica de negocio
├── services/        # Lógica de negocio: pipeline, proveedor LiteLLM + Instructor con fallback, caché Redis, coste, moderación, evaluación, Critic y Boss (Actor-Critic-Boss)
├── estimation/      # Schema del LLM (EstimationResult), cálculo de costes/totales y render Markdown es/en; sin LLM
├── guardrails/      # Guardrails de entrada sin red (prompt injection ES/EN, PII y su enmascarado)
├── sessions/        # Memoria conversacional en el proceso (historial con ventana, anclas y resumen, ProjectMetadata, almacén LRU, compresión y tier por reglas); sin LLM
├── attachments/     # Extracción local de texto de PDF (pypdf) y DOCX (python-docx), con límites; sin LLM
├── ingestion/       # Ingesta de datos (S06 directo), sin LLM: catalog/ (YAML validado + CLIs), documents/ (contrato Document), loaders/, parsers/ (JSON→markdown, TXT), jobs.py (en memoria), orchestrator.py, service.py (IngestionService + get_ingestion_service), architecture.py (CLI CAG/RAG); cleaning/ (pandas + pandera) y pii/ (Presidio es + Faker) solo para tests y scripts
├── embedding_pipeline/ # Embeddings (S07): schemas (Budget, Chunk, contrato de ingesta), chunker estructural + tiktoken sin red, embedder (único import de openai), similitud coseno con la stdlib, service (EmbeddingPipeline + get_embedding_pipeline) y CLI compare; SANITY_CHECK.md
├── prompts/         # loader.py + templates Jinja2 versionados (estimation/v3 para /estimate, v6 para sesiones y v4/v5 conservadas; conversation_summary/v1 y anchor_classifier/v1 para la memoria; critic/v1 para el Critic)
└── context/         # Datos estáticos inyectados en el prompt (CAG)
evals/               # Evals deterministas fuera de app/: golden dataset, métricas (MetricResult) y runner CLI (python -m evals.run); llaman a la API real, nunca en CI
                     # evals/stress/: stress test del CAG (S06): escenarios, PDF (fpdf2), métricas de latencia/coste/deriva, runner CSV y report.py
data/                # catalog/catalog.yaml (el catálogo es código), budgets_sample.json (S07) y seed/ (presupuestos, transcripciones y rate card ficticios); va dentro de la imagen
scripts/             # Demos ejecutables sin API keys (demo_cleaning_s06.py, demo_pii_s06.py) y compare.py (envoltorio de la CLI de similitud; fuera de la imagen)
```

- Routers **no** llaman a SDKs de LLM directamente; dependen de `services/` vía `Depends` (facilita mocks en tests).
- Secrets solo vía variables de entorno; nunca en código, logs ni respuestas.
- Patrón de mensajes: `system` (render de `system.j2`: instrucciones + ejemplos CAG) → `user` (render de `user.j2`: descripción tipada del proyecto). En Anthropic el system va en el parámetro `system`, no como mensaje. El LLM devuelve un `EstimationResult` (herramienta forzada); importes y totales los calcula el código, nunca el LLM. En las sesiones (`v6`; `v5` sin `<critic_feedback>` renderiza igual), los mensajes son las anclas y la ventana del historial (pares `user`/`assistant`) más el turno nuevo, y el system se regenera en cada turno con el `project_metadata`, el resumen acumulativo (`<conversation_summary>`) y el tier (`<audience>`); el system nunca se guarda en el historial. La compresión (anclas + resumen) corre tras un turno con éxito dentro del lock de la sesión y nunca hace fallar el turno. Con `review=true`, el Boss (puro, sin LLM) alterna borradores del Actor (el último `user` lleva `<critic_feedback>`, que nunca se guarda) y revisiones del Critic hasta aceptar o sintetizar (máx. `BOSS_MAX_ITERATIONS`); guardrails una vez y sesión actualizada una vez con el resultado final; el Critic falla en abierto.
- Una versión de prompt publicada (`app/prompts/estimation/vN/`) no se edita: los cambios van en una versión nueva.

## Comandos habituales

```bash
uv sync                                   # instalar dependencias (grupos dev, ui y data)
uv run uvicorn app.main:app --reload      # arrancar servidor (Swagger en /docs)
uv run streamlit run streamlit_app.py     # UI (cliente HTTP de la API)
docker compose up --build -d              # API + Redis en Docker
uv run pytest                             # tests
uv run ruff check . && uv run ruff format --check .
openspec list / openspec validate --all --strict
```
