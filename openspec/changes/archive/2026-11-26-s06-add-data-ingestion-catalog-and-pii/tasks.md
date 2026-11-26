## 0. Prerrequisitos

- [x] 0.1 Revisión del change por el usuario y resolución de las preguntas abiertas 1 (catálogo leído una vez, sin recarga) y 3 (`openspec/config.yaml`: solo la ruta de las notas) del design. Si alguna cambia, actualizar `design.md` y las specs antes de implementar. *(El usuario aprobó con `/opsx:apply`: se aplican las dos opciones recomendadas.)*

## 1. Dependencias y verificaciones previas (backend-engineer + orquestador)

- [x] 1.1 `pyproject.toml`:
  - `pyyaml` en `dependencies`;
  - grupo `data` con `pandas`, `pandera` (con su extra `pandas` si lo exige), `presidio-analyzer`, `spacy`, `faker` y `es-core-news-md`, este por URL fijada en `[tool.uv.sources]`;
  - `default-groups = ["dev", "ui", "data"]`;
  - `uv lock` y `uv sync`.

  Comprobar la resolución universal con `requires-python >= 3.11`, la pareja pandas/pandera y que el wheel del modelo case con la *minor* de spaCy (D3; verificaciones 4 y 5).
- [x] 1.2 Verificaciones de Presidio con el modelo instalado:
  - `EmailRecognizer` activo para `es`;
  - uso de `tldextract` con red en el primer uso, y cómo fijar su copia local;
  - inventario de los tipos de entidad que se detectan en las tres transcripciones semilla.

  Anotar el resultado en `design.md` y volver al usuario si el ruido de otros tipos degrada el texto (D11; verificaciones 1-3).
- [x] 1.3 Verificar que `spacy.util.is_package("es_core_news_md")` da `True` y que `import app.main` en un proceso limpio no carga `pandas` (verificaciones 5 y 8). Si lo carga, proponer al usuario el ajuste del escenario de `ci-pipeline`.

## 2. Configuración (backend-engineer)

- [x] 2.1 `app/config.py`: `catalog_path` (`data/catalog/catalog.yaml`) e `ingestion_data_root` (`data/seed`) como `Path`, sin validar que existan; `.env.example` documentado (D4, spec `app-config`).
- [x] 2.2 Verificar: `ruff` y los tests de configuración existentes en verde.

## 3. Catálogo, arquitectura y datos (ai-engineer)

- [x] 3.1 `app/ingestion/__init__.py` (solo el docstring) y `app/ingestion/catalog/`:
  - `models.py`: `StrEnum`, modelos congelados con `extra="forbid"`, nombre `^[a-z0-9_]+$`, motivo no vacío tras `strip()` y nombres únicos;
  - `loader.py`: `load_catalog` y la CLI (código 2 sin argumentos, 1 con un catálogo inválido);
  - `inspect.py`: CLI de hechos que ignora los ocultos;
  - `__init__.py`: reexporta solo los modelos.

  (D2, D5, spec `data-catalog`)
- [x] 3.2 `app/ingestion/architecture.py`: `CAGViability`, `CorpusProfile`, `ModelProfile`, `assess_cag_viability`, `recommend_architecture`, los perfiles del proyecto y `gpt-4o-mini`, y la CLI. Solo stdlib (D5).
- [x] 3.3 `data/catalog/catalog.yaml` (comentado en español) y `data/seed/` con los ficheros del directo: 6 presupuestos, 3 transcripciones y `rate_card_2024.xlsx`, copiados de `session_06_live` (spec `document-ingestion` / "Datos semilla").
- [x] 3.4 Verificar a mano las tres CLIs (`python -m app.ingestion.catalog.loader data/catalog/catalog.yaml`, `python -m app.ingestion.catalog.inspect data/seed` y `python -m app.ingestion.architecture`), y que no salta el aviso de `runpy`.

## 4. Extracción, jobs, orquestador y servicio (ai-engineer)

- [x] 4.1 `app/ingestion/documents/`: `Document` y `DocumentMetadata`. `app/ingestion/loaders/filesystem.py`: `FileSystemLoader` y `LoadedBlob`, con orden alfabético, extensiones sin distinguir mayúsculas, sin ocultos y rutas POSIX (D9).
- [x] 4.2 `app/ingestion/parsers/`:
  - `protocol.py`: `Parser` y `ParseContext`;
  - `registry.py`: `ParserRegistry` y `default_registry`;
  - `budget_json.py`: el markdown de la spec y `ValueError` si no hay un `budget_id` de tipo `str`;
  - `transcript_txt.py`: `utf-8-sig`, umbral de 3 marcas y modos marcado y heredado.

  (D9, spec `document-ingestion`)
- [x] 4.3 `app/ingestion/jobs.py`: `JobStatus`, `Job` congelado, el `Protocol` `JobsRepository` e `InMemoryJobsRepository` (`OrderedDict` + lock, `MAX_JOBS = 1000`, ids desconocidos ignorados) (D6).
- [x] 4.4 `app/ingestion/orchestrator.py`:
  - la familia `IngestionRejected` (`UnknownSourceError` y `SourceNotIncludedError`);
  - `check_includable`;
  - `ingest_source`, con `registry.get` dentro del `try`, los mensajes de error de D7 (tipo + texto fijo + ordinal, sin `str(exc)` ni rutas) y los eventos `ingestion_started`, `ingestion_completed` e `ingestion_failed`.

  (D6, D7, D13)
- [x] 4.5 `app/ingestion/service.py`:
  - `CatalogUnavailableError`;
  - `IngestionService` con `start_run` (eventos `ingestion_rejected` e `ingestion_job_created`), `run` (nunca lanza y marca `failed` un `IngestionRejected` en segundo plano) y `get_job`;
  - `get_ingestion_service()` con `lru_cache`: carga el catálogo una vez y registra `catalog_loaded` o `catalog_load_failed` (D5, D6).
- [x] 4.6 Verificar: la ingesta de `presupuestos_json` desde un intérprete da 6 documentos, la transcripción de Acme da 7 turnos, y ningún módulo de los subpaquetes `catalog`, `documents`, `loaders` y `parsers`, ni `jobs`, `orchestrator`, `service` o `architecture`, importa `cleaning`, `pii`, pandas ni Presidio.

## 5. Limpieza y validación (ai-engineer)

- [x] 5.1 `app/ingestion/cleaning/budget_records.py`: los pasos 1-5 de D10:
  - fechas con dos formatos explícitos e importes en `float64`;
  - `content_hash` canónico calculado tras la limpieza;
  - deduplicación estable que conserva las filas sin `budget_id`;
  - la regla de negocio documentada.
- [x] 5.2 `app/ingestion/cleaning/schemas.py` (`BudgetRecord` con `strict="filter"` y `coerce=False`) y `policy.py`:
  - `validate_with_policy`, con el nombre base de cada comprobación y la clasificación de D10;
  - fallos sin fila que van a cuarentena para todas las filas;
  - el descarte gana;
  - `report` serializable sin valores;
  - entrada vacía con contadores a 0.
- [x] 5.3 `scripts/demo_cleaning_s06.py` (spec `data-cleaning` / "Demo de limpieza").
- [x] 5.4 Verificar: la demo imprime 6 → 5 y la política da 4 / 0 / 1 sobre la semilla, con `0002` del `2024-03-12` (verificaciones 6 y 7). Anotar en el README si el `dayfirst` del directo pierde esa fecha.

## 6. Seudonimización (ai-engineer)

- [x] 6.1 `app/ingestion/pii/recognizers.py`: `BudgetIdRecognizer` y `ClientCodeRecognizer` (`es`, 0,95).
- [x] 6.2 `app/ingestion/pii/analyzer.py`: `build_analyzer(spacy_model="es_core_news_md")` con `lru_cache`:
  - comprueba `is_package` y da un error claro sin descargar;
  - aplica el modo sin red de `tldextract` si la verificación 1.2 lo exige;
  - motor spaCy `es` y `supported_languages=["es"]`;
  - reconocedores propios y `EmailRecognizer` para `es` si hace falta.

  (D11)
- [x] 6.3 `app/ingestion/pii/mapping_store.py`: el `Protocol` `MappingStore` e `InMemoryMappingStore`. `pseudonymizer.py`: `ConsistentPseudonymizer` con:
  - sal obligatoria y HMAC-SHA256;
  - resolución de solapamientos;
  - recorrido en el orden del documento y reconstrucción por segmentos;
  - generadores con el RNG sembrado de Faker;
  - `PseudonymizationResult` y `AppliedMapping`.

  (D11, spec `pii-pseudonymization`)
- [x] 6.4 `scripts/demo_pii_s06.py`: sin `app.config` ni `.env`, con `PSEUDONYM_HASH_SALT` o una sal de demo, imprimiendo los 400 primeros caracteres y pares (tipo, seudónimo).
- [x] 6.5 Verificar: la demo seudonimiza la transcripción de BetaNorte sin dejar originales, y se repasa a mano el texto resultante.

## 7. HTTP, arranque y Docker (backend-engineer)

- [x] 7.1 `app/schemas.py`: `IngestionRunRequest` (`extra="forbid"`, 1-128), `IngestionRunResponse` e `IngestionJobView`, con `JobStatus` reexportado (D8, spec `document-ingestion` / "API de ingesta").
- [x] 7.2 `app/routers/ingestion.py`:
  - `POST /ingestion/runs` (202 + `BackgroundTasks`) y `GET /ingestion/jobs/{job_id}`, síncronos;
  - mapeo 503, 404, 400 y 404 de job con el `detail` de la spec;
  - `responses=` documentadas en OpenAPI.
- [x] 7.3 `app/main.py`: el router bajo `/api/v1` y `get_ingestion_service()` en el *lifespan*, tras `get_llm_provider()` (D5).
- [x] 7.4 `Dockerfile`: `COPY data/ /app/data/` de root y solo lectura. `.dockerignore`: `!data/` (D12, spec `container-runtime`).
- [x] 7.5 Verificar:
  - ruff;
  - `docker build .`;
  - dentro de la imagen, que `import presidio_analyzer` e `import pandas` fallan;
  - escenario manual "Catálogo en la imagen" (contenedor + POST + GET con 6 documentos).

  *Estado: ruff y la comprobación en proceso con `TestClient` (202 + `completed` con 6 documentos, 400, 404, 422, 404 de job, y 503 con `/health` en 200) están en verde. Con Docker Desktop 29.9.3: `docker build` en verde, `pandas`, `pandera`, `presidio_analyzer`, `spacy` y `faker` ausentes de la imagen (y `app.main` importa), `data/catalog/catalog.yaml` y `data/seed/` dentro; contenedor con `OPENAI_API_KEY=sk-test` y `REDIS_URL=` → `/health` 200, `presupuestos_json` 202 y `completed` con 6 documentos, `rate_card_xlsx` y `transcripciones_txt` 400 con decisión y motivo, fuente desconocida 404, job desconocido (UUID) 404, `job_id` no UUID y cuerpo sin `source_name` 422.*

## 8. Tests (qa-engineer)

- [x] 8.1 `tests/conftest.py`: `get_ingestion_service.cache_clear()` en la limpieza de cachés y `CATALOG_PATH` e `INGESTION_DATA_ROOT` en `CONFIG_ENV_VARS`. *Fixture* `autouse` de guarda de red (`socket.connect` y `getaddrinfo` lanzan) acotado a los tests de ingesta, limpieza y PII (D14).
- [x] 8.2 `tests/test_structure.py`:
  - ficheros nuevos en `REQUIRED_FILES`;
  - regla AST: `app/ingestion` sin `app.services`, `app.prompts`, LiteLLM, Instructor, `openai` ni `anthropic`;
  - regla AST: los módulos de la API sin `cleaning`, `pii`, pandas, pandera, Presidio, spaCy ni Faker;
  - subproceso limpio: `import app.main` no carga esos paquetes;
  - `.dockerignore` con `data/`.

  (spec `ci-pipeline`)
- [x] 8.3 `tests/ingestion/`:
  - catálogo: modelo, YAML del repo, errores de carga, CLIs con `capsys` y una con `python -m`;
  - arranque con el catálogo válido, roto y sin recarga, con `/health` en 200;
  - arquitectura;
  - loader (mayúsculas y ocultos), parsers sobre la semilla (BOM incluida) y registro.
- [x] 8.4 `tests/ingestion/`:
  - jobs: ciclo, tope, id desconocido y concurrencia con hilos;
  - orquestador: 6 documentos, `review` sin tocar el job, JSON corrupto y formato sin parser con el job `failed` y sin contenido;
  - API con `dependency_overrides` sobre un catálogo en `tmp_path`: 202 + GET `completed`, 404, 400, 422, 503 y job fallido;
  - eventos con el marcador `CONTENIDO-SECRETO-789` ausente de los logs y del GET.
- [x] 8.5 `tests/ingestion/`:
  - limpieza y política: semilla 6 → 5 → 4 / 0 / 1, casos sintéticos de la spec, columna ausente a cuarentena, filas sin `budget_id`, hash determinista, informe serializable y entrada vacía;
  - demo de limpieza en el proceso, sin variables de configuración.
- [x] 8.6 `tests/ingestion/`:
  - reconocedores;
  - seudonimizador con un analizador falso: consistencia, sal, sal vacía, solapamientos, reproducibilidad y olvido;
  - analizador real en un *fixture* de sesión: los escenarios de la spec, incluida BetaNorte;
  - modelo inexistente sin descarga (con `spacy.cli.download` sustituido por una función que falla);
  - demo de PII en el proceso.
- [x] 8.7 Verificar: `uv run pytest` en verde sin API keys ni red, y anotar la duración de la suite de PII.

## 9. Documentación y harness (orquestador)

- [x] 9.1 `README.md`, sección de ingesta:
  - el catálogo y cómo añadir una fuente;
  - las tres CLIs;
  - `curl` de los dos endpoints;
  - las demos y `PSEUDONYM_HASH_SALT`;
  - "cambiar el catálogo exige reiniciar";
  - el grupo `data` (`uv sync`, fuera de la imagen).
- [x] 9.2 `CLAUDE.md`:
  - fila "S06 directo" en `session-07`;
  - tabla de propietarios (`ai-engineer`: `app/ingestion/`, `data/` y `scripts/`);
  - árbol de arquitectura;
  - stack (`pyyaml` y grupo `data`);
  - reglas de imports de la ingesta;
  - ruta de las notas, que pasa a `/Users/javiaranega/orca/projects/aiengineer-notes/`.
- [x] 9.3 `.claude/agents/ai-engineer.md`: rutas de propietario alineadas con `CLAUDE.md`, más las nuevas. Ruta de las notas en `.claude/agents/{ai-engineer,architect}.md` y en `openspec/config.yaml` (solo la ruta, según la pregunta abierta 3).
- [x] 9.4 Verificar: `openspec validate --all --strict`, `uv run ruff check . && uv run ruff format --check .` y `uv run pytest` en verde.
