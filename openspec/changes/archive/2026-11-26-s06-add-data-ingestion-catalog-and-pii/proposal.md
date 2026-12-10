## Why

Puesta al día con el **directo de la sesión 06** (módulo 3, Data-driven AI), en la rama `session-07` y antes del ejercicio de S07. La referencia es la rama oficial `session_06_live` de https://github.com/LIDR-academy-temp/ai-engineering, carpeta `estimator/`: commits `3cf01f4` (preparación), `7f9fbe1` (compose) y `aa1fcf4` (cierre).

El material de la sesión está en `aiengineer-notes/06_Data_driven_IA/`:
- `01_calidad-del-dato-y-decisiones-de-arquitectura.md`
- `02_auditoria-e-inventario-de-datos-empresariales.md`
- `03_pipeline-de-extraccion-multi-formato.md`
- `04_limpieza-normalizacion-validacion-datos.md`
- `05_pii-anonimizacion-gdpr.md`
- `grabacion-y-material-sesion-6.md`

El stress test de S06 midió dónde rompe el CAG. El directo responde con la primera pieza de RAG: **auditar y catalogar las fuentes antes de indexarlas**, extraerlas a un contrato común (`Document`), limpiarlas y validarlas, y proteger los datos personales antes de enviarlos a un modelo externo. El ejercicio de S07 (`07_Embeddings/00_ejercicio-pipeline-embeddings-chunking.md`) da por hecho que "la Sesión 06 dejó los presupuestos limpios, normalizados y en JSON estructurado". Este change deja el repo en ese estado.

**Alcance, decidido por el usuario:** se incorporan la ingesta (catálogo + parsers), la limpieza con pandas + pandera y la seudonimización de PII. Quedan fuera Postgres, SQLAlchemy y Alembic.

## What Changes

- **Catálogo de fuentes versionado** (`data/catalog/catalog.yaml` + `app/ingestion/catalog/`). Es código, no documentación. Cada fuente declara:
  - ubicación, formato, *owners* y frecuencia de refresco declarada y observada;
  - calidad del 1 al 5 en cuatro dimensiones;
  - sensibilidad (PII y nivel de acceso) y linaje;
  - una **decisión** `include` / `review` / `exclude`, con motivo obligatorio cuando no es `include`.

  El catálogo se valida con Pydantic y se carga en el arranque: si es inválido, se registra el error y la API de estimación sigue funcionando.
- **CLIs de auditoría:**
  - `python -m app.ingestion.catalog.inspect data/seed`: hechos medidos sobre las carpetas (número de ficheros, tamaño, última modificación y formatos);
  - `python -m app.ingestion.catalog.loader <catálogo>`: valida y resume el catálogo;
  - `python -m app.ingestion.architecture`: las cuatro restricciones del CAG y la recomendación CAG / híbrido / RAG para el corpus.
- **Extracción con contrato común** (`app/ingestion/{documents,loaders,parsers}`):
  - un `Document` plano (`id`, `text`, `metadata` con fuente, versión del catálogo, linaje, sensibilidad, ubicación y `extra`);
  - un loader de ficheros que falla si la ubicación del catálogo no existe;
  - un `Parser` como `Protocol` y un registro con un parser por formato;
  - el parser de presupuestos JSON, que renderiza **markdown estructurado** (`## Cliente`, `## Total`, `## Fases`, `## Notas`), no `json.dumps`;
  - el parser de transcripciones TXT: un documento por turno si llevan marcas `[hh:mm:ss] Hablante:` y uno por bloque si son del formato heredado sin marcas.
- **API de ingesta del directo, con los jobs en memoria:**
  - `POST /api/v1/ingestion/runs` con `{"source_name": ...}` responde **202** con el `job_id` y procesa la fuente en una `BackgroundTask`. Si la fuente no existe responde **404**; si no es `include`, **400** con la decisión y su motivo; si el catálogo no se pudo cargar, **503**;
  - `GET /api/v1/ingestion/jobs/{job_id}` devuelve el estado (`pending → running → completed | failed`) y el número de documentos.

  Los jobs viven en un repositorio en memoria tras una interfaz `JobsRepository`: se pierden al reiniciar.
- **Limpieza y validación** (`app/ingestion/cleaning/`):
  - limpieza con pandas: nulos disfrazados (`TBD`, `N/A`…), moneda en mayúsculas, fechas mixtas, importes numéricos y deduplicación por hash con una regla de negocio explícita (por `budget_id` se queda el `signed_at` más reciente);
  - validación con un esquema pandera y una política que reparte las filas en **válidas / cuarentena / descartadas**, con un informe serializable.
- **Seudonimización consistente de PII** (`app/ingestion/pii/`):
  - Presidio configurado con el modelo spaCy en español `es_core_news_md`;
  - reconocedores propios para `BUDGET-YYYY-NNNN` y `CLI-NNNN`;
  - HMAC-SHA256 con sal: el valor original nunca se guarda;
  - el mismo valor recibe siempre el mismo seudónimo de Faker gracias a un `MappingStore` (implementación en memoria);
  - `forget` borra un mapping (RGPD art. 17).
- **Datos semilla del directo** (`data/seed/`): 6 presupuestos JSON con suciedad deliberada, 3 transcripciones y la *rate card* XLSX excluida.
- **Scripts de demo:** `scripts/demo_cleaning_s06.py` y `scripts/demo_pii_s06.py`.
- **Dependencias nuevas:**
  - `pyyaml`, que necesita la API;
  - un grupo `data` con `pandas`, `pandera`, `presidio-analyzer`, `faker` y el modelo `es_core_news_md`. Se instala en desarrollo y en CI, pero no entra en la imagen Docker.
- **Docker:** la imagen incluye `data/`. `CATALOG_PATH` y `INGESTION_DATA_ROOT` son configurables.
- **Harness:** `ai-engineer` pasa a ser dueño de `app/ingestion/`, `data/` y `scripts/`. Se corrige en `CLAUDE.md`, en `openspec/config.yaml` y en los agentes la ruta de las notas del curso (ahora `/Users/javiaranega/orca/projects/aiengineer-notes/`).

### Desviaciones respecto al directo

- **Sin Postgres, SQLAlchemy ni Alembic** (decisión del usuario):
  - los jobs y los mappings de seudónimos viven en memoria, tras las interfaces `JobsRepository` y `MappingStore` del directo, para que la persistencia de S08 sea un cambio de implementación;
  - no se añade el servicio `estimator-postgres` al compose.
- **La limpieza y la seudonimización no se conectan a la ingesta**, igual que en el directo: solo las usan sus tests y los scripts de demo.
- **Las dependencias pesadas, fuera de la imagen.** spaCy, Presidio, pandas y pandera van en un grupo `data` que la imagen no instala, porque la API no los importa. El directo los instala todos en la imagen.
- **Los errores de un job no exponen contenido:** se guarda y se registra el tipo de error y un mensaje sin texto de los documentos. El directo guarda `str(exc)`.
- **La configuración de PII no entra en `Settings`.** El pseudonimizador recibe la sal, el *locale* y el modelo spaCy como parámetros; se cablearán a la configuración cuando la seudonimización tenga un consumidor. Así los scripts no exigen una API key de LLM.
- **Seudónimos reproducibles:** todos los generadores usan el RNG sembrado de Faker (el directo usa `random` global para `BUDGET_ID` y `CLIENT_CODE`).
- **Solapamientos:** cuando dos entidades detectadas se solapan, solo se sustituye la de mayor alcance, para no corromper el texto (el directo las sustituye todas).
- **No se incorporan** el notebook, `scripts/preflight_s06.py`, `unstructured` ni `openpyxl`: el código de la app no los usa.

## Capabilities

### New Capabilities
- `data-catalog`: catálogo versionado de fuentes (modelo, reglas de decisión, carga y validación en el arranque), CLIs `inspect` y `loader`, y la CLI de decisión de arquitectura CAG / híbrido / RAG.
- `document-ingestion`: contrato `Document`, loader de ficheros, parsers JSON y TXT con su registro, orquestador, API `POST /api/v1/ingestion/runs` y `GET /api/v1/ingestion/jobs/{job_id}` con jobs en memoria, y datos semilla.
- `data-cleaning`: limpieza de presupuestos con pandas y validación con pandera, con la política válidas / cuarentena / descartadas y su informe.
- `pii-pseudonymization`: Presidio en español, reconocedores de dominio, seudonimización consistente con HMAC y `MappingStore`, y olvido.

### Modified Capabilities
- `app-config`: variables `CATALOG_PATH` e `INGESTION_DATA_ROOT`.
- `observability`: eventos del catálogo y de la ingesta, sin contenido de documentos.
- `container-runtime`: la imagen incluye `data/`; el grupo `data` queda fuera.
- `ci-pipeline`: estructura nueva, reglas de importación de `app/ingestion` y cobertura de ingesta, limpieza y seudonimización sin red.

## Impact

- **Código nuevo:**
  - `app/ingestion/` (`catalog/`, `documents/`, `loaders/`, `parsers/`, `cleaning/`, `pii/`, `orchestrator.py`, `jobs.py`, `service.py`, `architecture.py`);
  - `app/routers/ingestion.py` y esquemas nuevos en `app/schemas.py`;
  - `data/` y `scripts/`.
- **Código modificado:** `app/main.py` (router y carga del catálogo en el arranque), `app/config.py`, `pyproject.toml`, `uv.lock`, `Dockerfile`, `.dockerignore`, `.env.example`, `README.md`, `CLAUDE.md`, `openspec/config.yaml` y `.claude/agents/`.
- **API:** dos endpoints nuevos bajo `/api/v1/ingestion`; sin cambios en los existentes.
- **Dependencias:**
  - `pyyaml` (API);
  - grupo `data`: `pandas`, `pandera`, `presidio-analyzer`, `faker` y el modelo spaCy `es_core_news_md`, instalado desde una URL fijada en `uv.lock`. Sube el tiempo de `uv sync` en CI.
- **Coste:** ninguno. Nada de este change llama a un LLM.

## Fuera de alcance

- **Persistencia:** Postgres, la imagen de pgvector, SQLAlchemy y Alembic, y las tablas `ingestion_jobs` y `pseudonym_mappings`. Llega en S08.
- **Conectar limpieza y seudonimización a la ingesta**, y llevar sus parámetros a `Settings`, cuando haya un consumidor de los documentos (embeddings en S07 o persistencia en S08).
- **Parsers XLSX, DOCX y PDF para la ingesta** (en el directo son material de referencia, no se registran).
- **Chunking y embeddings:** el ejercicio de S07, en un change propio.
- **Promover las transcripciones a `include`**, que el catálogo deja en `review` a la espera de *sign-off*.
