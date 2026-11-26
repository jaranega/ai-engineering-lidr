## Context

Puesta al día con el directo de la sesión 06 (módulo 3, Data-driven AI) en la rama `session-07`, que parte de `main` con el stress test del CAG de S06 ya entregado. El alcance lo fija `proposal.md`:

- catálogo de fuentes como código;
- extracción a un contrato `Document` y API de ingesta con jobs en memoria;
- limpieza con pandas + pandera;
- seudonimización con Presidio + spaCy + Faker.

Postgres, SQLAlchemy, Alembic, pgvector, `unstructured`, `openpyxl`, el notebook y el *preflight* quedan fuera.

Material de referencia:

- `aiengineer-notes/06_Data_driven_IA/`:
  - `01`: decisión CAG / híbrido / RAG y las cuatro restricciones del CAG;
  - `02`: auditoría y catálogo como código;
  - `03`: loader → parser → `Document`;
  - `04`: pandas + pandera, `lazy=True` y reparar / cuarentena / descartar;
  - `05`: Presidio en español, seudonimización consistente con *mapping store*, olvido, y la integración "tras la validación y antes del chunking".
- `grabacion-y-material-sesion-6.md`, consejos del mentor:
  - 1 y 2: auditar y catalogar, con metadatos, antes de indexar;
  - 3: loader → parser → normalizador;
  - 4 y 5: nada obsoleto ni corrupto al índice, y cuarentena con motivo;
  - 9: proteger lo sensible antes de llamar a modelos externos.
- Rama oficial `session_06_live` (`estimator/`), leída para este diseño: `app/ingestion/**`, `app/routers/ingestion.py`, `app/schemas/ingestion.py`, `app/dependencies.py`, `app/persistence/**`, `data/`, `scripts/demo_*_s06.py`, sus tests, `Dockerfile` y `docker-compose.yml`.
- Para S07: `07_Embeddings/00_ejercicio-pipeline-embeddings-chunking.md` y `04_chunking-proyecto-json-transcripciones.md` (solo para D15).

**Lo que se encontró en el código del directo.** Cada punto justifica una desviación:

1. **Catálogo roto.** `get_catalog()` es un `lru_cache` que lanza, y el *lifespan* solo registra el fallo. Con el catálogo roto, la ingesta responde **500** (una dependencia de FastAPI que lanza una excepción no HTTP), no 503 (D5).
2. **Job atascado y mensajes con contenido.** En `orchestrator.py`, `registry.get(format)` está fuera del `try`, después de `mark_running`: una fuente `include` con un formato sin parser deja el job en `running` para siempre. El job, el log y el router guardan `str(exc)` (D6, D7).
3. **Seudonimizador** (`pii/pseudonymizer.py`):
   - sustituye todos los resultados de Presidio, también los que se solapan, así que corrompe el texto;
   - genera `BUDGET_ID` y `CLIENT_CODE` con el `random` global, así que no son reproducibles;
   - no comprueba la sal (D11).
4. **Analizador** (`pii/analyzer.py`): lee el modelo de `Settings` (la demo exigiría una API key) y no comprueba que el modelo spaCy esté instalado. Presidio lo descargaría (D4, D11).
5. **Limpieza** (`cleaning/`):
   - `pd.to_datetime(..., dayfirst=True)` sin formato: pandas 2 infiere el formato del primer elemento (ISO en la semilla), así que `12/03/2024` sale `NaT` (a verificar);
   - `total_amount` queda `int64` sin nulos, frente al `float` del esquema;
   - la deduplicación colapsa en una sola las filas sin `budget_id`;
   - `strict=True` con columnas no declaradas produce fallos **sin fila** que la política ignora, y por eso una columna obligatoria que falta nunca manda filas a cuarentena;
   - `@pa.check_input` es un marcador muerto;
   - con una entrada vacía, el informe solo trae `input_rows` (D10).
6. **Infraestructura:** todas las dependencias van en la imagen (incluido `unstructured[all-docs]`), con `uv:latest`. El compose monta `./app`, `./tests` y `./data` como *bind mounts* y añade Postgres (D3, D12).

**Estado de partida** (`session-07` = `main` con S06):

- **`app/main.py`.** El *lifespan*:
  1. valida `Settings` y falla rápido (`config_invalid`);
  2. configura los logs;
  3. construye el proveedor.

  Monta `estimations` y `sessions` bajo `/api/v1`. No hay catálogo ni ingesta.
- **`app/config.py`.** `Settings` exige la key del `PRIMARY_MODEL`, así que todo código que llame a `get_settings()` necesita una API key.
- **Dependencias de FastAPI.** Las factorías `get_*` con `lru_cache` viven junto a su servicio (`get_session_store`, `get_memory_compression`). `get_session_service` las compone con `Depends`. Los tests las sustituyen con `dependency_overrides`, y `conftest` limpia las cachés en cada test.
- **Routers.** Validan y traducen los errores de dominio a HTTP dentro del endpoint (`detail` con `reason`), sin lógica.
- **`pyproject.toml`.**
  - No incluye `pyyaml`.
  - Tiene los grupos `dev` y `ui`, con `default-groups = ["dev", "ui"]`.
  - Streamlit (grupo `ui`) ya trae pandas, numpy y `rich` al entorno de desarrollo, no a la imagen.
- **`Dockerfile`.**
  - Instala con `uv sync --locked --no-default-groups --no-install-project`, con `uv:0.13.0`.
  - Copia `.venv` y `app/` (de root, solo lectura) y ejecuta con el usuario `app`.
  - `.dockerignore` es una lista blanca (`pyproject.toml`, `uv.lock`, `app/`), y `test_dockerignore_is_an_allowlist` exige exactamente ese conjunto.
- **CI.**
  - Ejecuta `uv sync --locked` (grupos por defecto), ruff, pytest y `openspec validate`.
  - El job `docker` construye la imagen y valida el compose.
- **`tests/test_structure.py`.** Tiene `REQUIRED_FILES`, comprobaciones de imports por AST y un patrón de import en un subproceso limpio (`test_domain_module_imports_no_other_app_module`).
- **Red al importar.** `app/__init__.py` fija `LITELLM_LOCAL_MODEL_COST_MAP`, así que importar LiteLLM no usa la red.
- **Logs.**
  - En desarrollo, structlog usa el `ConsoleRenderer`, que con `rich` instalado formatea las trazas con `rich` y puede volcar variables locales.
  - La app nunca usa `exc_info` ni `logger.exception`.
- **Lo que no existe.** No hay `data/` ni `scripts/`. Las sesiones viven en memoria con un único worker (S05).

**Restricciones heredadas:**

- Capas `routers → services → context`, con `config` transversal. Los routers no tienen lógica: validan y traducen errores.
- Solo `app/services` y `app/config.py` importan LiteLLM/Instructor. Nada de lo nuevo llama a un LLM.
- Nunca se registra contenido (transcripciones, prompts, respuestas, documentos) ni el mensaje literal de un error externo: solo su tipo.
- Los tests no usan la red ni keys reales.
- La imagen no lleva los grupos `ui` ni `dev`, ni secrets. Usuario no root. Las versiones salen de `uv.lock`.
- Configuración por entorno con `pydantic-settings`. `Settings` falla rápido.

## Goals / Non-Goals

**Goals:**

- Reproducir el directo con su contrato HTTP: catálogo como código, `Document`, ingesta asíncrona, limpieza y PII.
- Que la API de estimación **no dependa** del catálogo ni de las librerías pesadas. Un catálogo roto, o la ausencia de pandas o Presidio en la imagen, nunca la tumban.
- Errores de los jobs y logs **sin contenido** de los documentos.
- Determinismo:
  - la semilla da 4 válidas, 0 en cuarentena y 1 descartada;
  - los seudónimos son reproducibles;
  - no hay red implícita (ni modelo spaCy, ni lista de sufijos, ni coste de LiteLLM).
- Interfaces (`JobsRepository`, `MappingStore`, `Parser`) que S08 pueda sustituir sin tocar a quienes las usan.

**Non-Goals:**

- Persistencia: jobs y mappings que sobrevivan al reinicio (S08).
- Conectar la limpieza y la PII a la ingesta, y llevar su configuración a `Settings`.
- Guardar o exponer los `Document` producidos: la ingesta solo los cuenta.
- Parsers XLSX, DOCX, PDF y CSV.
- Chunking, embeddings y búsqueda (S07 y S08).
- Recargar el catálogo en caliente.
- Autenticar la API de ingesta.
- Colas de tareas.
- Afinar la detección de PII (umbral, lista de exclusión, organizaciones).
- Cambios en Streamlit, en las evals o en la estimación.

## Decisions

### D1. Decisiones ya tomadas (no se reabren)

| # | Decisión | Alternativas descartadas |
|---|---|---|
| 1 | Alcance: ingesta (catálogo, `Document`, loader, parsers, orquestador, CLIs, semilla), limpieza (pandas + pandera) y PII (Presidio + spaCy `es` + Faker) | Postgres, SQLAlchemy, Alembic, psycopg, pgvector, `unstructured`, `openpyxl`, notebook, *preflight* |
| 2 | API del directo: `POST /api/v1/ingestion/runs` (202 + `BackgroundTask`) y `GET /api/v1/ingestion/jobs/{job_id}`, con los jobs **en memoria** | Jobs en Postgres |
| 3 | La limpieza y la PII **no** se conectan a la ingesta (como en el directo): solo las usan los tests y los scripts | Pipeline completo |
| 4 | Propietarios: `ai-engineer` (`app/ingestion/`, `data/`, `scripts/`), `backend-engineer` (router, `app/schemas.py`, `app/config.py`, `app/main.py`, `pyproject.toml`, Docker y CI) y `qa-engineer` (tests) | — |
| 5 | Todo en la rama `session-07` | Rama propia |

### D2. Paquetes, capas y aislamiento de imports

```
app/ingestion/
├── __init__.py            # docstring only: never imports its subpackages
├── architecture.py        # CAG / Hybrid / RAG decision + CLI (stdlib only)
├── jobs.py                # JobStatus, Job, JobsRepository (Protocol), InMemoryJobsRepository
├── orchestrator.py        # check_includable, ingest_source, IngestionRejected family
├── service.py             # IngestionService, CatalogUnavailableError, get_ingestion_service
├── catalog/
│   ├── __init__.py        # re-exports the models only
│   ├── models.py          # DataCatalog, CatalogSource, QualityScore, Sensitivity, CatalogDecision
│   ├── loader.py          # load_catalog + CLI (pyyaml)
│   └── inspect.py         # facts-only CLI (stdlib)
├── documents/{__init__,models}.py                          # Document, DocumentMetadata
├── loaders/{__init__,filesystem}.py                        # FileSystemLoader, LoadedBlob
├── parsers/{__init__,protocol,registry,budget_json,transcript_txt}.py
├── cleaning/{__init__,budget_records,schemas,policy}.py     # pandas + pandera (group `data`)
└── pii/{__init__,analyzer,recognizers,pseudonymizer,mapping_store}.py  # presidio, spacy, faker (group `data`)
app/routers/ingestion.py   # HTTP only
app/schemas.py             # + IngestionRunRequest, IngestionRunResponse, IngestionJobView
data/catalog/catalog.yaml · data/seed/{budgets,transcripts}/ · data/seed/rate_card_2024.xlsx
scripts/demo_cleaning_s06.py · scripts/demo_pii_s06.py
```

**Dependencias** (en una sola dirección):

- `main → {routers.ingestion, ingestion.service}`. `main` usa el servicio solo para cargar el catálogo al arrancar.
- `routers.ingestion → {ingestion.service, schemas}`.
- `service → {orchestrator, jobs, catalog.loader, loaders, parsers.registry, app.config}`.
- `orchestrator → {catalog.models, documents, loaders, parsers, jobs}`.
- `parsers → {protocol, documents, loaders}`. De `loaders` solo usan `LoadedBlob`.
- `cleaning` y `pii` no importan nada de `app` fuera de su subpaquete, ni `app.config`. Solo los importan los tests y los scripts.
- `app/ingestion` no importa `fastapi`, como `app/sessions`. El orquestador, el servicio y las CLIs se usan fuera de HTTP, y la factoría no necesita `Depends`.

**`IngestionService` y su factoría en `app/ingestion/service.py`, sin `app/dependencies.py`.** El repo pone cada factoría junto a su servicio.

- *Alternativa descartada*: un módulo de dependencias global, como el del directo. Importaría todas las capas a la vez (LiteLLM, Redis, ingesta) e introduciría un segundo patrón.
- *Alternativa descartada*: `app/services/ingestion.py`. `app/services` es la capa del LLM; la ingesta no llama a ningún modelo. Bajo `app/ingestion` el paquete queda autocontenido para S07 y S08, y "solo `app/services` importa LiteLLM" sigue sin excepciones.
- `service.py` importa `app.config`, que es transversal, solo para la factoría.

**Aislamiento de imports.** Es un requisito, no estética: la imagen no instala el grupo `data` (D3), así que si un módulo que carga la API importa pandas o Presidio, el contenedor no arranca. Reglas:

- `app/ingestion/__init__.py` lleva solo el docstring.
- `catalog/__init__.py` reexporta solo los modelos, y `load_catalog` se importa desde `catalog.loader`. Si `__init__` importara `loader`, `python -m app.ingestion.catalog.loader` cargaría el módulo dos veces y `runpy` avisaría con un `RuntimeWarning`.
- `cleaning/__init__.py` y `pii/__init__.py` sí pueden reexportar.
- Las reglas las comprueba el test de estructura, por AST y en un subproceso limpio (D14).

### D3. Dependencias: `pyyaml` en la API y grupo `data`

| Dónde | Paquetes | Por qué |
|---|---|---|
| `dependencies` | `pyyaml` | `load_catalog` en el arranque de la API |
| grupo `data` | `pandas`, `pandera` (con su extra `pandas` si la versión lo exige), `presidio-analyzer`, `spacy`, `faker`, `es-core-news-md` | Limpieza y PII. `spacy` se declara explícitamente porque `build_analyzer` la importa (D11) |

- **Modelo spaCy fijado por URL.** `[tool.uv.sources] es-core-news-md = { url = "https://github.com/explosion/spacy-models/releases/download/es_core_news_md-<v>/es_core_news_md-<v>-py3-none-any.whl" }`.
  - `uv.lock` guarda la URL y el hash, y `uv sync` lo instala como cualquier otro paquete.
  - En ejecución nunca se descarga nada.
  - `<v>` es la *minor* de spaCy que resuelva el lock: el wheel del modelo declara `spacy>=X.Y,<X.(Y+1)`, así que uv detecta el desajuste al bloquear.
- **`[tool.uv] default-groups = ["dev", "ui", "data"]`.** Desarrollo y CI (`uv sync --locked`) lo instalan sin *flags*. El Dockerfile ya usa `--no-default-groups`, así que lo único nuevo en la imagen es `pyyaml`.
- *Alternativa descartada*: todo en `dependencies`, como el directo. Son unos 300 MB más en una imagen que no los usa.
- *Alternativa descartada*: `python -m spacy download`, como el directo y las notas. Es red fuera del lock, la versión no queda fijada y exige un paso aparte en CI y en Docker.
- *Alternativa descartada*: `presidio-anonymizer`. La sustitución la hacemos nosotros, por la consistencia y los solapamientos (D11), igual que el directo.
- *Alternativa descartada*: el grupo `data` opcional, más `pytest.importorskip`. Un `uv sync` local saltaría en silencio los tests de PII, y la propuesta pide instalarlo en desarrollo y en CI.

### D4. Configuración

```python
catalog_path: Path = Path("data/catalog/catalog.yaml")  # CATALOG_PATH
ingestion_data_root: Path = Path("data/seed")  # INGESTION_DATA_ROOT
```

- **Sin validar que existan** (lo pide la spec). La existencia se comprueba al cargar el catálogo (D5) y al ingerir (el loader).
- Son rutas **relativas al directorio de trabajo**: la raíz del repo en local y `/app` en Docker.
- `.env.example` las documenta comentadas, y el `CONFIG_ENV_VARS` del `conftest` gana las dos.

**La configuración de la PII queda fuera de `Settings`.**

- `build_analyzer(spacy_model="es_core_news_md")` y `ConsistentPseudonymizer(*, analyzer, mapping_store, salt, faker_locale="es_ES", language="es")` reciben parámetros explícitos.
- La demo lee la sal de `PSEUDONYM_HASH_SALT` (`os.environ`) o usa una sal de demo fija. Se documenta en el README, no en `.env.example`, porque ni `Settings` ni el script leen `.env`.
- Motivos:
  1. `Settings` exige una key de LLM: si el analizador leyera `Settings` (como en el directo), la demo no podría ejecutarse "sin `.env`" como pide su escenario.
  2. Configuración sin consumidor: el directo añade cinco campos que ningún código de la API lee.
  3. Quien conecte la PII (S07/S08) añadirá los campos y su validación, en un change con consumidor; por ejemplo, la sal obligatoria en producción.
- *Alternativa descartada*: los campos del directo en `Settings`, por 1 y 2.

### D5. Catálogo: modelo, carga y arranque

**Modelo** (el de la spec), con cuatro precisiones:

- `ConfigDict(extra="forbid", frozen=True)` en todos los modelos. El catálogo es un objeto único compartido entre peticiones e hilos de fondo, así que congelado no se puede mutar por accidente.
- `name` se valida con `^[a-z0-9_]+$` (ASCII). El `str.islower()` del directo acepta `ñ` y `á`, y el nombre viaja en URLs y logs.
- `decision_reason` debe ser no vacío tras `strip()`.
- `CatalogDecision` es un `StrEnum`.

**Carga.** `load_catalog(path)` hace `yaml.safe_load` y después `DataCatalog.model_validate`.

- Nunca `yaml.load`: el catálogo son datos.
- Un fichero vacío (`None`) o que no es un mapeo falla en la validación.
- Lanza `OSError`, `yaml.YAMLError` o `ValidationError`.

**CLIs:**

- `catalog.loader`:
  - sin argumentos, imprime el uso y sale con código 2;
  - con un catálogo inválido, imprime el error de validación y sale con código 1, sin traza.

  Aquí sí se muestra el detalle de Pydantic, porque el catálogo es código del repo, no datos de clientes.
- `catalog.inspect`:
  - imprime una fila por subcarpeta y otra para los ficheros de la raíz;
  - las fechas van en UTC;
  - ignora los ficheros ocultos (`.DS_Store` de macOS, `.gitkeep`), que si no descuadrarían el recuento de la semilla.
- `architecture`: funciones puras con los umbrales del directo como constantes (70 % de la ventana, 7 días, 100 000 tokens) y los perfiles del corpus y de `gpt-4o-mini`.

**Arranque y disponibilidad.** El catálogo se lee una vez por proceso, al construir el servicio:

```python
@lru_cache
def get_ingestion_service() -> IngestionService:
    settings = get_settings()
    try:
        catalog = load_catalog(settings.catalog_path)
    except Exception as exc:  # any failure disables ingestion only
        logger.error("catalog_load_failed", error_type=type(exc).__name__)
        catalog = None
    else:
        logger.info("catalog_loaded", version=catalog.version, ...)
    return IngestionService(catalog=catalog, loader=FileSystemLoader(settings.ingestion_data_root),
                            registry=default_registry(), jobs=InMemoryJobsRepository())
```

- **Arranque.** El *lifespan* llama a `get_ingestion_service()` después de `get_llm_provider()`, y así registra `catalog_loaded` o `catalog_load_failed` una sola vez. El catálogo nunca hace fallar el arranque.
- **Con el catálogo roto:**
  - `start_run` lanza `CatalogUnavailableError` y el POST responde 503;
  - `get_job` no necesita el catálogo, así que `GET /jobs/{id}` responde 404 (sin catálogo no hay jobs), como fija la spec, que solo pone el 503 en el POST.
- **Se captura `Exception`, no solo los tres tipos esperados.** La spec exige arrancar aunque el catálogo falle, también ante un bug en el modelo. Solo se registra el tipo: los mensajes de `ValidationError` y `YAMLError` incluyen fragmentos del fichero.
- **Sin recarga.** Para cambiar o arreglar el catálogo hay que reiniciar, y en Docker reconstruir la imagen, porque `data/` va dentro (D12). Es coherente con "el catálogo es código" y con el directo ("rolling a new catalog version requires a process restart").
- *Alternativa descartada*: una factoría que lanza, con `lru_cache` y reintento en cada petición (la propuesta inicial). `lru_cache` no guarda las excepciones, así que reintentaría, pero:
  - para dar 503 en lugar de 500 haría falta un *exception handler* global (un patrón nuevo en el repo) o un envoltorio en el router que los tests no pueden sustituir con `dependency_overrides`;
  - `GET /jobs` respondería 503 sin necesitar el catálogo;
  - el reintento solo sirve si alguien arregla el YAML sin reiniciar, y en Docker eso no es posible.

  Ver Open Questions 1.
- *Alternativa descartada*: carga perezosa con reintento dentro del servicio (estado mutable + lock). El mismo beneficio marginal con más código.
- *Alternativa descartada*: fallar rápido, como con la configuración. Un catálogo de ingesta roto tumbaría la estimación, y la spec lo prohíbe.

### D6. Jobs, `IngestionService` y orquestador

```python
JobStatus = Literal["pending", "running", "completed", "failed"]
MAX_JOBS = 1000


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
```

**`InMemoryJobsRepository(max_jobs=MAX_JOBS, clock=utc_now)`:**

- Usa un `OrderedDict` y un `threading.Lock`, no `asyncio`: los endpoints síncronos y la `BackgroundTask` corren en el *threadpool*.
- Cada transición sustituye el `Job` con `dataclasses.replace` dentro del lock, así que `get` devuelve instantáneas inmutables, nunca un estado a medias.
- **Tope.** Al crear el job 1001, `popitem(last=False)` desaloja el más antiguo. Si seguía en curso, sus transiciones llegan con un id desconocido y se ignoran: por eso la spec pide ignorarlas en lugar de lanzar.
- **`started_at` es la creación** (como en el directo). La duración real va en `ingestion_completed.latency_ms`.
- **`MAX_JOBS` es una constante**, no configuración (como `SUMMARY_MAX_CHARS`): no hay caso de uso para cambiarla.
- *Alternativa descartada*: un `dict` sin tope, que crecería sin límite. Con tope son unos 1000 × 0,5 KB.
- *Alternativa descartada*: TTL. Más código, sin caso de uso.
- *Alternativa descartada*: una clase abstracta (ABC). `Protocol` es el mismo patrón que `Parser` y `MappingStore`, y la implementación de Postgres de S08 no tendrá que heredar.

**Orquestador** (`orchestrator.py`):

```python
class IngestionRejected(Exception): reason: Literal["unknown_source", "source_not_included"]
class UnknownSourceError(IngestionRejected): ...
class SourceNotIncludedError(IngestionRejected): decision: CatalogDecision; decision_reason: str

def check_includable(catalog: DataCatalog, source_name: str) -> CatalogSource  # raises the above
def ingest_source(*, catalog, source_name, loader, registry, jobs_repo, job_id) -> list[Document]
```

- **Una sola regla de "se puede ingerir"** (`check_includable`), que se aplica dos veces:
  - en el servicio, antes de crear el job: el 404 y el 400 llegan sin job, como pide la spec;
  - en `ingest_source`, como defensa (paso 1 de la spec).
- **`ingest_source`:**
  1. comprueba la fuente con `check_includable`;
  2. marca el job `running` y registra `ingestion_started`;
  3. **ya dentro del `try`**: `registry.get(format)`, un único `ParseContext` (`source_version = catalog.version`, `ingested_at` = ahora en UTC) y el recorrido de los blobs con su parser;
  4. marca el job `completed` y registra `ingestion_completed` con `documents_count` y `latency_ms`.

  Ante `except Exception`: `mark_failed` con el mensaje de D7, `ingestion_failed` con `error_type`, y relanza.
- **Diferencia con el directo.** `registry.get` va dentro del `try`. Una fuente `include` con un formato sin parser (el modelo admite `xlsx`, `pdf`…) acaba `failed` (`KeyError`), no en `running` para siempre.

**Servicio** (`service.py`):

```python
class CatalogUnavailableError(Exception): ...

class IngestionService:
    def __init__(self, *, catalog: DataCatalog | None, loader: FileSystemLoader,
                 registry: ParserRegistry, jobs: JobsRepository) -> None
    def start_run(self, source_name: str) -> Job   # CatalogUnavailableError | UnknownSourceError | SourceNotIncludedError
    def run(self, job_id: UUID, source_name: str) -> None   # BackgroundTask body; never raises
    def get_job(self, job_id: UUID) -> Job | None
```

- **`start_run`:**
  1. comprueba que hay catálogo;
  2. aplica `check_includable`; un rechazo registra `ingestion_rejected` con `reason`;
  3. crea el job con `jobs.create` y registra `ingestion_job_created`.
- **`run` nunca lanza:**
  - si el orquestador relanza una excepción, el job ya está `failed` y el evento registrado, así que se descarta;
  - un `IngestionRejected` aquí no debería ocurrir (el catálogo no cambia), pero el orquestador no toca el job en ese caso (spec). `run` lo marca `failed` y registra `ingestion_failed`, para que no quede `pending` para siempre.

  **Por qué:** una excepción que escapa de una `BackgroundTask` la registra uvicorn con la traza completa, que incluye el mensaje y, con `rich`, las variables locales; es decir, el contenido del fichero.
- **Documentos.** Se descartan tras contarlos (Non-Goals). Su destino lo deciden S07 y S08 (D15).
- **Hilos.** `run` es síncrono, así que Starlette lo ejecuta en el *threadpool* después de enviar la respuesta. Todo lo compartido entre hilos es inmutable salvo el repositorio, que tiene su lock: el catálogo está congelado, y el registro, los parsers y el loader no tienen estado.
- *Alternativa descartada*: un `ThreadPoolExecutor` propio. Controlaría la concurrencia, pero se aparta del directo sin un caso que lo pida.
- *Alternativa descartada*: una cola (Celery, arq, RQ). Infraestructura nueva sin caso de uso.

### D7. Errores sin contenido (desviación del directo)

El `error_message` del job es `"<TipoDeExcepción>: <texto fijo>"`. Lo construye el orquestador con lo que sabe (la fase, la fuente y el ordinal del fichero), **nunca con `str(exc)`**:

| Fase del fallo | `error_message` |
|---|---|
| Antes de leer ningún fichero (ubicación inexistente, permisos) | `FileNotFoundError: source location 'budgets' not found under the data root`. La `location` sale del catálogo, que es código |
| Formato sin parser | `KeyError: no parser registered for format 'xlsx'` |
| Al parsear el fichero *n* | `JSONDecodeError: could not parse file #3 of the source (sorted order)` |
| Cualquier otro | `<Tipo>: ingestion failed` |

- **El ordinal, no la ruta.** La ruta puede llevar identificadores sensibles, y `GET /jobs` no tiene autenticación:
  - los presupuestos se llaman `BUDGET-2024-0001.json`, y `BUDGET_ID` es un `pii_flag` del catálogo;
  - las transcripciones llevan el nombre del cliente.

  Con el ordinal basta para localizar el fichero en local, porque el loader los recorre en orden alfabético.
- **Logs.** `ingestion_failed` lleva `error_type`, nunca `exc_info`. La regla para todo `app/ingestion`: nada de `logger.exception` ni de `str(exc)` de terceros, porque Pydantic, `json`, pandera y Presidio repiten la entrada en sus mensajes. Por ejemplo, `JSONDecodeError.doc` guarda el documento entero.
- *Alternativa descartada*: `str(exc)` truncado, como el directo. Filtra contenido.
- *Alternativa descartada*: solo `type(exc).__name__`. No dice dónde mirar.

### D8. Contrato HTTP

- **`app/schemas.py`** gana los tres modelos de la spec. `IngestionRunRequest` lleva `extra="forbid"` y `source_name: str = Field(min_length=1, max_length=128)`, sin patrón: un nombre que no es *snake_case* simplemente no existe (404). `JobStatus` se reexporta desde `app.ingestion.jobs`, como `Tier` desde `app.sessions`.
- **`app/routers/ingestion.py`:** `APIRouter(prefix="/ingestion", tags=["ingestion"])`, incluido en `main` con el prefijo `/api/v1`, con dos endpoints síncronos (`def`, como `sessions`):

| Excepción del servicio | HTTP | `detail` |
|---|---|---|
| `CatalogUnavailableError` | 503 | `{"reason": "catalog_unavailable"}` |
| `UnknownSourceError` | 404 | `{"reason": "unknown_source", "source_name": …}` |
| `SourceNotIncludedError` | 400 | `{"reason": "source_not_included", "source_name", "decision", "decision_reason"}` |
| `get_job(...) is None` | 404 | `"job not found"` |

- **POST:** tras `start_run`, `background_tasks.add_task(service.run, job.job_id, job.source_name)` y 202 con `IngestionRunResponse`.
- **OpenAPI:** los 400, 404 y 503 se documentan en `responses=` con su descripción, como en `sessions`. No se crean modelos de error: son tres formas distintas y la spec ya las fija.
- **`decision_reason` en la respuesta.** Es texto del catálogo (código), no de clientes.
- **Nombres de los eventos** en *snake_case* (`ingestion_started`…), como el resto del repo y la spec, no `ingestion.started` como el directo.
- *Alternativa descartada*: endpoints `async def`. El servicio es síncrono y barato, así que no aporta nada.
- *Alternativa descartada*: un 409 si ya hay un job en curso de la misma fuente. Las ingestas solo leen y pueden convivir; la spec no lo pide.

### D9. Extracción: `Document`, loader y parsers

- **`Document` y `DocumentMetadata`** son los de la spec (Pydantic, `extra="forbid"`).
- **`FileSystemLoader.iter_blobs(location, formats) -> Iterator[LoadedBlob]`:**
  - resuelve la ubicación como `data_root / location`; si no existe, lanza `FileNotFoundError` con la `location` en el mensaje;
  - en una carpeta, recorre con `rglob` en orden alfabético y filtra la extensión sin distinguir mayúsculas;
  - **ignora los ficheros ocultos**;
  - `relative_path` va en POSIX (`as_posix()`), para que los `id` sean estables entre sistemas;
  - lee cada fichero al recorrerlo (es un generador).

  No valida que la ubicación quede dentro de `data_root` (`..` o rutas absolutas), porque el catálogo es código revisado (Risks).
- **`ParseContext`** (`frozen`): `source`, `source_version` e `ingested_at`.
- **Registro.** `Parser` es un `Protocol` (`supported_formats: ClassVar[set[str]]`, `parse(blob, context) -> Iterable[Document]`). `ParserRegistry` lanza `ValueError` ante un formato duplicado y `KeyError` ante uno sin parser. `default_registry()` registra JSON y TXT.
- **`BudgetJsonParser`:**
  - `json.loads` de los bytes; si no es un objeto con un `budget_id` de tipo `str`, lanza `ValueError` con un texto fijo;
  - genera el markdown de la spec, con los valores tal cual vienen: la limpieza no está conectada (D1-3), y `eur` o `TBD` llegan al texto.
- **Markdown, no `json.dumps`** (notas 03; S07, art. 4: "serializar el JSON a texto plano… se pierde la jerarquía"). Las secciones `##` son anclas para un chunker por secciones.
- **`TranscriptTxtParser`:**
  - decodifica con `utf-8-sig` y `errors="replace"`. Es UTF-8, pero quita la BOM; con `utf-8`, la BOM pegada a la primera marca haría que esa línea no casara;
  - usa el patrón `^\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*([^:]+?):\s*(.*)$`;
  - con 3 o más líneas que casan, la transcripción está marcada;
  - en `turn-NNNN`, NNNN es el índice de la línea (desde 0), como en el directo: estable mientras el fichero no cambie, y lleva de vuelta a la línea original.

### D10. Limpieza y validación

**`clean_budget_records(records) -> DataFrame`.** Trabaja sobre una copia; las listas anidadas (`phases`) nunca se mutan.

1. **Nulos disfrazados:** la lista exacta de la spec, comparada tras `strip()`.
2. **Moneda:** `.str.upper()` sobre la columna `object`. Sin `astype("string")`: el dtype `string` no casa con el `str` de pandera.
3. **Fechas: dos formatos explícitos.**

   ```python
   iso = pd.to_datetime(raw, format="ISO8601", errors="coerce")
   es = pd.to_datetime(raw, format="%d/%m/%Y", errors="coerce")
   signed_at = iso.fillna(es).astype("datetime64[ns]")
   ```

   - *Alternativa descartada*: `dayfirst=True` sin formato (el directo). pandas 2 infiere el formato del primer elemento (PDEP-4), así que en una columna mezclada el resultado depende del orden de las filas.
   - *Alternativa descartada*: `format="mixed", dayfirst=True`. Parsea cada elemento con dateutil, admite mucho más de lo que pide la spec (texto libre, "May 2nd"), y la interacción de ISO con `dayfirst` habría que vigilarla.

   Con los dos formatos se admite exactamente lo de la spec, sin depender del orden, y `.astype("datetime64[ns]")` fija la resolución aunque pandas cambie su inferencia.
4. **Importes:** `pd.to_numeric(errors="coerce").astype("float64")`, siempre `float`. Con `int64`, el control de dtype de pandera fallaría sin fila.
5. **Duplicados:**
   - `content_hash` es el SHA-256 de `json.dumps(fila, sort_keys=True, ensure_ascii=False, separators=(",", ":"))`, calculado **tras** los pasos 1-4. Los nulos (`None`, `NaN`, `NA`, `NaT`) pasan a `null`, los `Timestamp` a `YYYY-MM-DD` y los escalares de numpy a Python. Así `TBD` y `N/A` dan el mismo hash;
   - después: `sort_values(["budget_id", "signed_at"], na_position="first", kind="stable")` y `drop_duplicates("budget_id", keep="last")`, **solo sobre las filas con `budget_id`**;
   - las filas sin `budget_id` se conservan, y la validación las manda a cuarentena. El directo las colapsaba en una;
   - ante un empate gana la última de la entrada (el orden es estable);
   - al final, `reset_index(drop=True)`.

   La regla de negocio se documenta en el código.

**Esquema `BudgetRecord`** (`pandera.pandas.DataFrameSchema`): las columnas de la spec, con `strict="filter"` y `coerce=False`, y sin el marcador `@pa.check_input`.

- **`strict="filter"` en lugar de `strict=True`** (el de las notas y el directo). La spec exige que las columnas no declaradas no fallen, y el registro plano lleva por diseño fases, contacto, notas y `content_hash`.
  - `filter` conserva lo importante: una columna declarada que falta sigue fallando (`column_in_dataframe`), y los dtypes se comprueban.
  - Se pierde el aviso ante columnas nuevas que plantean las notas 04. Se acepta.
  - *Alternativa descartada*: validar la proyección `df[declaradas]` con `strict=True`. Una columna ausente daría `KeyError` antes de llegar a pandera.
- **`coerce=False`:** validar no es reparar (notas 04).

**Política `validate_with_policy(df)`.**

- Llama a `BudgetRecord.validate(df, lazy=True)`. Si hay `SchemaErrors`, lee `err.failure_cases` (las columnas `column`, `check` e `index`).
- **Nombre base de la comprobación:** el texto anterior a `(`, porque pandera incluye los argumentos (`isin(['EUR', …])`).
- **Clasificación:**
  - descarte: `str_matches`, `isin`, `greater_than_or_equal_to`, `less_than_or_equal_to` e `in_range`;
  - cuarentena: `not_nullable`, `column_in_dataframe` y cualquier otra (incluido el dtype).
- **Fallos sin fila** (`index` nulo: una columna que falta, un dtype): se aplican a **todas** las filas y las mandan a cuarentena, que es lo que pide la spec para una columna que falta. El directo los ignoraba.
- **El descarte gana** a la cuarentena.
- **Particiones:** se cortan del `df` limpio con `df.index.isin(...)`, así que conservan todas las columnas. Exigen un índice único, que la limpieza garantiza.
- **`report`:** los contadores y `failures_by_check`, con claves `"<columna>.<comprobación>"` (o `"schema.<comprobación>"` si no hay columna) y valores `int`. Nunca los valores de `failure_case` (son datos) ni `str(err)`.
- **Entrada vacía:** tres particiones vacías, contadores a 0 y `failures_by_check = {}`.

**Historia de la semilla:**

- 6 ficheros → 5 filas: de `BUDGET-2024-0005` queda la `-v2`, del `2024-04-12` y con `32000`.
- Válidas, 4: `0001`; `0002`, con `2024-03-12`; `0003`, con `client_name` nulo, que es *nullable*; y `0005`.
- En cuarentena, 0.
- Descartada, 1: `0004` (`total_amount.greater_than_or_equal_to`).

### D11. Seudonimización

**`build_analyzer`** (en `analyzer.py`):

```python
@lru_cache(maxsize=4)
def build_analyzer(spacy_model: str = "es_core_news_md") -> AnalyzerEngine
```

1. Si `spacy.util.is_package(spacy_model)` es falso, lanza un error que nombra el modelo e indica cómo instalarlo ("install the `data` dependency group: `uv sync --group data`"). Sin esta comprobación, el motor spaCy de Presidio lo **descargaría** (red implícita; en la imagen, además, sin permisos).
2. Si Presidio valida los dominios con `tldextract`, que por defecto descarga la lista de sufijos (verificación 2), fija su extractor en modo sin red: la copia incluida en el paquete.
3. Construye `NlpEngineProvider` con `{"nlp_engine_name": "spacy", "models": [{"lang_code": "es", "model_name": spacy_model}]}` y `AnalyzerEngine(nlp_engine=…, supported_languages=["es"])`. Con `en` por defecto intentaría cargar `en_core_web_lg`.
4. Registra `BudgetIdRecognizer` y `ClientCodeRecognizer` (`supported_language="es"`, puntuación 0,95). Si `EMAIL_ADDRESS` no está activo para `es` (verificación 1), registra también `EmailRecognizer(supported_language="es")`.
5. `log_decision_process` se queda en `False`: activado, Presidio registra el texto.

`lru_cache` por modelo: cargar spaCy cuesta 1-2 s y unos 100 MB, y el analizador es de solo lectura una vez construido. Las excepciones no se guardan en la caché.

**`ConsistentPseudonymizer.pseudonymize(text, entities=None)`:**

1. En el constructor, una `salt` vacía lanza `ValueError`. Un HMAC con clave vacía es un hash sin secreto: el `original_hash` se podría recalcular con un diccionario de nombres.
2. `analyzer.analyze(text=…, language=…, entities=entities or DEFAULT_ENTITIES)`, donde `DEFAULT_ENTITIES = ("PERSON", "EMAIL_ADDRESS", "LOCATION", "PHONE_NUMBER", "ES_NIF", "ES_NIE", "IBAN_CODE", "BUDGET_ID", "CLIENT_CODE")` (**decisión del usuario tras la verificación 3**, ver "Resultado de las verificaciones").
   - *Alternativa descartada*: todas las entidades que Presidio soporta para `es` (el directo). `ORGANIZATION`, `URL`, `DATE_TIME`, `NRP`… acaban en `REDACTED-…` y degradan el texto (`addenda REDACTED-774e22af`).
2b. **Recorte en separadores de turno** (decisión del usuario). Una entidad nunca cruza `:` ni un salto de línea: se recorta al fragmento anterior al primer separador, quitando los espacios finales, y se descarta si queda vacía. spaCy fusiona el hablante con el texto (`Diego Marín: Hola Laura`), lo que borra el `:` del formato `[hh:mm] Hablante:` y da seudónimos distintos a un mismo hablante.
   - *Alternativa descartada*: no recortar. El texto seudonimizado deja de parsearse como transcripción marcada.
   - *Coste aceptado*: lo que va tras el separador dentro de la misma entidad (el `Laura` de `Hola Laura`) no se seudonimiza en ese punto.
3. **Solapamientos.** Ordena por (−longitud, −puntuación, `start`, `entity_type`) y acepta cada resultado que no se solape con uno ya aceptado. Presidio solo elimina duplicados del mismo tipo; los solapes entre tipos (un email que contiene un dominio o un `PERSON`) son los que corrompen el texto en el directo.
4. Recorre los aceptados **en el orden del documento**. Para cada uno:
   - calcula `h = HMAC-SHA256(salt, valor).hexdigest()`;
   - obtiene el seudónimo con `store.lookup_or_create(tipo, h, generador[tipo])`.
5. Reconstruye el texto concatenando segmentos, sin aritmética de desplazamientos. `applied` va en el orden del documento, con las posiciones del original.

**Generadores**, todos con el RNG de `self._faker` (`seed_instance(0)` por instancia):

| Tipo | Seudónimo |
|---|---|
| `PERSON` | `faker.name()` |
| `EMAIL_ADDRESS` | `faker.ascii_company_email()` |
| `LOCATION` | `faker.city()` |
| `BUDGET_ID` | `f"BUDGET-{faker.random_int(2020, 2029)}-{faker.random_int(0, 9999):04d}"` |
| `CLIENT_CODE` | `f"CLI-{faker.random_int(0, 9999):04d}"` |
| Otro | `f"REDACTED-{faker.hexify('^^^^^^^^')}"` |

- **Mismo formato** en `BUDGET_ID` y `CLIENT_CODE`. Sobre el texto seudonimizado siguen funcionando los reconocedores, los patrones del esquema y un futuro chunker o filtro.
- **Reproducibilidad.** La misma semilla, la misma entrada y un almacén vacío dan la misma secuencia. La **consistencia** la da el almacén, no el RNG.
- **Semilla constante**, no derivada de la sal. Es más simple, y no revela nada del original: la asignación depende del orden de aparición.
- **El hash es del valor exacto**, sin normalizar (spec: "valor original"). "Laura" y "Laura Fernández" reciben seudónimos distintos (Risks).
- **`MappingStore`.**
  - `InMemoryMappingStore` es un `dict` que nunca guarda originales; la factoría solo se llama si no hay mapping.
  - No es seguro entre hilos, porque hoy no hay consumidor concurrente. El de Postgres de S08 resolverá la concurrencia con una restricción única.
- *Alternativa descartada*: `presidio-anonymizer` con un operador propio. Necesitaría su propia resolución de conflictos, y el almacén hace falta igualmente.
- *Alternativa descartada*: sustituir todos los resultados (el directo). Corrompe el texto.
- *Alternativa descartada*: marcadores irreversibles (`<PERSON>`). Las notas 05 citan caídas del 15-25 % en el *retrieval*.
- *Alternativa descartada*: el `random` global (el directo). No es reproducible y comparte estado con cualquier otro usuario de `random`.

**Demo.** Imprime los primeros 400 caracteres y los pares (tipo, seudónimo): nunca el original ni el hash. No importa `app.config`, no carga `.env` y no usa la red.

### D12. Docker

- **`Dockerfile`:** `COPY data/ /app/data/` después de `app/`, de root y de solo lectura para el usuario `app`. El *builder* no cambia.
- **`.dockerignore`:** se añade `!data/`, y `test_dockerignore_is_an_allowlist` pasa a esperar `{pyproject.toml, uv.lock, app/, data/}`.
- **Compose:** sin cambios y sin *bind mount*. Quien quiera probar cambios del catálogo sin reconstruir puede montar `./data:/app/data:ro` en local.
- *Alternativa descartada*: el *bind mount* del directo. Es cómodo en una demo en vivo, pero la imagen dejaría de ser autocontenida: `docker build` y `run` sin el repo darían 503. Además, datos editables dentro del contenedor contradicen "el catálogo es código".
- *Alternativa descartada*: copiar solo `data/catalog/` y montar la semilla. La semilla pesa unos KB, y el escenario "Catálogo en la imagen" la necesita.
- **Solo datos ficticios en la imagen.** Cuando haya fuentes reales (S08), su `location` apuntará a un volumen montado: `INGESTION_DATA_ROOT` ya es configurable.

### D13. Observabilidad

| Evento | Lo emite | Campos | Nivel |
|---|---|---|---|
| `catalog_loaded` | `get_ingestion_service` (arranque) | `version`, `sources_total`, `sources_included` | info |
| `catalog_load_failed` | ídem | `error_type` | error |
| `ingestion_job_created` | `start_run` | `job_id`, `source_name` | info |
| `ingestion_rejected` | `start_run` | `source_name`, `reason` | info |
| `ingestion_started` | `ingest_source` | `job_id`, `source_name`, `format` | info |
| `ingestion_completed` | `ingest_source` | `job_id`, `source_name`, `documents_count`, `latency_ms` | info |
| `ingestion_failed` | `ingest_source` (o `run`, D6) | `job_id`, `source_name`, `error_type` | error |

- Nunca: el texto ni el `extra` de los documentos, rutas de ficheros, `str(exc)` ni `exc_info` (D7).
- La limpieza y la PII no registran nada: son funciones puras, y las demos imprimen por la salida estándar.
- El logger de Presidio no se toca ahora, porque la API no lo carga. Pasará a `NOISY_LOGGERS` el día que se conecte (D15).

### D14. Tests (`qa-engineer`, sin red)

- **Estructura:**
  - `REQUIRED_FILES` con los ficheros de la spec;
  - las dos reglas de imports por AST;
  - en un subproceso con el entorno limpio y sin keys, `import app.main` no carga `pandas`, `pandera`, `presidio_analyzer`, `spacy`, `faker`, `app.ingestion.cleaning` ni `app.ingestion.pii`;
  - el test del `.dockerignore`, actualizado.
- **Catálogo:**
  - cada escenario del modelo y el catálogo del repo;
  - los errores de `load_catalog`;
  - las CLIs llamando a su función `main(argv)` con `capsys`, más una ejecución `python -m` en un subproceso para detectar el aviso de `runpy`;
  - el arranque con el catálogo válido y con el roto: `CATALOG_PATH` inexistente y `get_ingestion_service.cache_clear()`, con `/health` en 200 y el POST en 503;
  - los escenarios de `architecture`.
- **Extracción:**
  - el loader, con extensiones en mayúsculas y un fichero oculto;
  - los parsers sobre la semilla, y el registro.
- **Orquestador:**
  - 6 documentos de la semilla;
  - `review` lanza `IngestionRejected` sin tocar el job;
  - un JSON corrupto deja el job `failed` sin contenido en el mensaje;
  - un formato sin parser deja el job `failed`.
- **Jobs:**
  - el ciclo de vida;
  - el tope (job 1001);
  - un id desconocido se ignora;
  - concurrencia con varios hilos.
- **API:**
  - un `IngestionService` sobre un catálogo en `tmp_path` sustituye a `get_ingestion_service`;
  - `TestClient` ejecuta la `BackgroundTask` antes de devolver, así que tras el POST el GET ya ve `completed`;
  - 404, 400 y 422, el 503 con `catalog=None`, y un job fallido.
- **Logs:** el marcador `CONTENIDO-SECRETO-789` en un JSON válido y en uno mal formado. No debe aparecer en ningún log **ni** en la respuesta del GET.
- **Limpieza y política:**
  - la semilla y los casos sintéticos de la spec;
  - `json.dumps(report)` y la entrada vacía;
  - una columna que falta manda todas las filas a cuarentena;
  - las filas sin `budget_id` no se colapsan;
  - el hash es determinista.
- **PII:**
  - el seudonimizador con un analizador falso: consistencia, sal, solapamientos, reproducibilidad, olvido y sal vacía;
  - con el analizador real, en un *fixture* de sesión (spaCy se carga una vez): los escenarios de la spec, incluida la transcripción de BetaNorte;
  - un modelo inexistente lanza el error, con `spacy.cli.download` sustituido por una función que falla, para demostrar que no se descarga.
- **Guarda de red.** Un *fixture* `autouse` en los módulos de ingesta, limpieza y PII hace que `socket.connect` y `getaddrinfo` lancen, de modo que un acceso implícito a la red falla el test en vez de usar la red en silencio. Va acotado a esos módulos para no interferir con el resto de la suite. Complementa el modo sin red de `tldextract` de D11.
- **Demos:** se llama a su `main()` en el proceso, con `CONFIG_ENV_VARS` borradas y `capsys`; se comprueban las salidas de la spec y el código 0.
- **`conftest`:** `get_ingestion_service.cache_clear()` en el *fixture* que limpia las cachés, y las dos variables nuevas en `CONFIG_ENV_VARS`.

### D15. Cómo habilita S07 y S08 (sin implementarlo)

**S07.** El ejercicio crea `app/embedding_pipeline/` (chunker estructural de presupuestos con `components`, `text-embedding-3-small`, `POST /embeddings/ingest`, `scripts/compare.py`). El directo añade chunkers, entre ellos `TopicSegmentationChunker` para las transcripciones.

- **El ejercicio es independiente de esta ingesta.** Recibe los presupuestos por HTTP con su propio esquema, y aquí no hay que cambiar nada para él. `scripts/` y `data/` ya existen (con propietario y dentro de la imagen) para `compare.py` y `data/budgets_sample.json`.
- **`Document` es lo que consumirán los chunkers del directo:**
  - las transcripciones marcadas ya llegan como un documento por turno, con `speaker` y `timestamp`: son las *utterances* que segmenta `TopicSegmentationChunker`;
  - los presupuestos en markdown traen secciones `##` que un chunker puede cortar sin volver a parsear.
- **Metadatos y `id`.** `DocumentMetadata` (fuente, versión del catálogo, linaje, sensibilidad, ubicación) es la *metadata* que no se embebe y sirve para filtrar y trazar (S07, art. 4). Con un `id` estable, `chunk_id = {document.id}::…` permite invalidar los chunks al reingerir una fuente (consejo 6), y `content_hash` detecta los presupuestos que han cambiado.
- **PII.** `sensitivity_pii_flags` más `ConsistentPseudonymizer` son el paso "tras la validación y antes del chunking" (notas 05), necesario cuando los documentos vayan a una API de embeddings externa (consejo 9). Conectarlo será un change con consumidor:
  - la configuración de la PII entra en `Settings` (D4);
  - Presidio pasa a `NOISY_LOGGERS`;
  - se decide si el grupo `data` entra en la imagen (D3).

  El `sentence-transformers` del directo de S07 planteará la misma decisión.
- **numpy fuera de la imagen.** El grupo `data` la mantiene fuera, y el ejercicio de S07 prohíbe numpy para el coseno. En desarrollo sí se puede importar, así que S07 puede extender el test de aislamiento a `app/embedding_pipeline/`.

**S08** (Postgres + pgvector):

- `PostgresJobsRepository` y `PostgresMappingStore` implementan los mismos `Protocol`; solo cambia `get_ingestion_service`. El router y el orquestador no se tocan.
- El repositorio encapsula su sesión SQL. La `BackgroundTask` corre en otro hilo: el directo abre una sesión dentro de la tarea.
- El almacén cifrado, con control de acceso y con `source_name` (notas 05), llega con la persistencia.
- `access_level` será el filtro de acceso del *retrieval*: el eje que hoy lleva a `"RAG"` en `architecture.py`.

### D16. Harness y documentación

- **`CLAUDE.md`** (lo edita el orquestador; no es ruta de ningún agente):
  - fila "S06 directo" en `session-07`;
  - en la tabla de propietarios, `ai-engineer` gana `app/ingestion/`, `data/` y `scripts/`;
  - el árbol de arquitectura gana `ingestion/`, `data/` y `scripts/`;
  - el stack gana `pyyaml` y el grupo `data`, con el modelo fijado por URL y fuera de la imagen;
  - nuevas reglas: `app/ingestion` no importa LiteLLM ni `app.services`, y la API nunca importa `cleaning` ni `pii`.
- **`.claude/agents/ai-engineer.md`:** su lista de propietario está desfasada (le faltan `sessions`, `guardrails`, `estimation` y `evals`). Se alinea con `CLAUDE.md` y se añaden las rutas nuevas.
- **Ruta de las notas.** `/Users/javiaranega/claude/AIEngineer-notas/` pasa a `/Users/javiaranega/orca/projects/aiengineer-notes/` en `CLAUDE.md`, `openspec/config.yaml`, `.claude/agents/architect.md` y `.claude/agents/ai-engineer.md` (los cuatro ficheros que la contienen fuera de `archive/`).
- **README:** sección de ingesta con:
  - el catálogo y las tres CLIs;
  - `curl` de los dos endpoints;
  - las demos y `PSEUDONYM_HASH_SALT`;
  - "cambiar el catálogo exige reiniciar";
  - el grupo `data`.

## Risks / Trade-offs

- **[Tamaño del entorno y tiempo de CI]** `uv sync` descarga unos 300 MB más (spaCy, el modelo, pandas/numpy). Mitigación: fuera de la imagen (D3); se mide en la primera ejecución de CI y, si crece mucho, se activa la caché de `setup-uv`.
- **[Compatibilidad de versiones]** El lock de uv es universal para `requires-python >= 3.11`. Si `presidio-analyzer` u otra dependencia de `data` acota la versión de Python por arriba, la resolución falla.
  - Mitigación: un marcador `python_version` en el grupo, **sin** tocar `requires-python` del proyecto.
  - pandera frente a pandas 3: se fija pandas 2.x si pandera aún no declara soporte.
  - El wheel del modelo debe casar con la *minor* de spaCy (lo detecta el lock).
  - Ver las verificaciones 4 y 5.
- **[Red implícita]** Tres fuentes: la lista de sufijos de `tldextract`, la descarga del modelo por Presidio y el mapa de costes de LiteLLM (ya resuelto en `app/__init__.py`). Mitigación: modo sin red de `tldextract` y comprobación de `is_package` en `build_analyzer`, más la guarda de red en los tests (D11, D14).
- **[Reconocedores de Presidio en `es`]** `EmailRecognizer` puede venir solo para `en`. Otros tipos que se activen (`DATE_TIME`, `URL`, `PHONE_NUMBER`, `NRP`…) acabarían en `REDACTED-…` y degradarían el texto. Mitigación: las verificaciones 1 y 3; el ruido se consulta con el usuario antes de restringir las entidades.
- **[Calidad de la detección en español]** (notas 05):
  - falsos positivos de `PERSON` ("Mar", "Sol", "Cruz");
  - las organizaciones (el nombre del cliente) no se seudonimizan;
  - un nombre parcial recibe otro seudónimo.

  Se acepta mientras la PII no esté conectada. Las mitigaciones de las notas (umbral, lista de exclusión, diccionario de clientes del catálogo) van en ese change.
- **[Colisiones de seudónimos]** Dos originales pueden recibir el mismo nombre falso, o un `BUDGET_ID` falso puede coincidir con uno real. La consistencia se rompe entonces en sentido inverso. Es probabilístico. Mitigación, al conectarlo: comprobar la unicidad en el almacén o usar un rango reservado.
- **[Olvido "distinto"]** Que el nuevo seudónimo sea distinto solo está garantizado con probabilidad muy alta. Con la semilla fija, el test es determinista.
- **[Fechas]** Solo se aceptan ISO y `dd/mm/aaaa`. Cualquier otra (`2024/03/12`, con hora o zona) pasa a `NaT` y la fila a cuarentena: se ve, no se pierde en silencio.
- **[Jobs en memoria]** Se pierden al reiniciar y son por worker: un GET que llega a otro worker da 404. Se asume un único worker, como con las sesiones (S05). S08 los persiste.
- **[Memoria]** El tope de 1000 jobs ocupa menos de 1 MB. Los documentos de una ingesta se tienen en memoria hasta contarlos, lo que no es un problema con fuentes pequeñas.
- **[Hilos]** El repositorio tiene lock y el catálogo está congelado. `InMemoryMappingStore` no es seguro entre hilos (hoy no hay consumidor concurrente).
- **[Trazas con contenido]** Una excepción que escapa llega a uvicorn y `rich` vuelca las variables locales. Mitigación: `run` nunca lanza, nada de `exc_info`, y el test del marcador (D6, D7, D14).
- **[Catálogo sin recarga]** Arreglarlo exige reiniciar. Se documenta en el README (Open Questions 1).
- **[Ubicación fuera de `data_root`]** No se valida, porque el catálogo es código revisado. Si algún día llega de fuera del repo, se añade la comprobación.
- **[`inspect` y git]** Git no conserva las fechas de modificación, así que la "última modificación" es la del checkout. `refresh_observed` sigue siendo un juicio humano.
- **[Turnos de varias líneas]** En las transcripciones marcadas se ignoran las líneas sin marca (spec): se pierde la continuación de un turno. A la semilla no le afecta; lo revisará el chunker de S07.
- **[`source_name` desconocido en el log]** `ingestion_rejected` registra un texto del cliente de hasta 128 caracteres (lo pide la spec). Se acepta: es un identificador acotado, no una descripción.
- **[Ingesta sin autenticación]** Como el resto de la API. Las ingestas solo leen y el número de jobs está acotado.

## Migration Plan

1. **Verificaciones** (lista abajo), al bloquear las dependencias y antes de escribir la limpieza y la PII.
2. `backend-engineer`:
   - `pyproject.toml` y `uv.lock`: `pyyaml`, el grupo `data`, la fuente por URL y `default-groups`;
   - `app/config.py` y `.env.example`.
3. `ai-engineer`:
   - `app/ingestion/`: catálogo, documentos, loaders, parsers, jobs, orquestador, servicio y arquitectura;
   - `data/`;
   - después `cleaning/`, `pii/` y `scripts/`.
4. `backend-engineer`:
   - `app/schemas.py` y `app/routers/ingestion.py`;
   - en `app/main.py`, el router y el catálogo en el *lifespan*;
   - `Dockerfile` y `.dockerignore`.
5. `qa-engineer`: tests, `conftest` y estructura.
6. Documentación: README, `CLAUDE.md`, agentes y la ruta de las notas en `openspec/config.yaml`.
7. Comprobaciones finales:
   - `openspec validate --all --strict`, ruff y pytest;
   - `docker build` y la comprobación manual del escenario "Catálogo en la imagen".

**Notas de migración:**

- El cambio es aditivo: los endpoints existentes no cambian y no hay migración de datos.
- La imagen se reconstruye (`data/` y `pyyaml`).
- Los tests que capturan los logs del arranque verán además `catalog_loaded`.
- **Rollback:** revertir los commits del change y `uv sync`.

## Open Questions

**Candidatas a resolver con el usuario** (se indica la opción recomendada; el diseño la aplica):

1. **Catálogo roto al arrancar.**
   - **Recomendado** (D5): se lee una vez; si falla, la ingesta responde 503 hasta reiniciar, y el GET sigue funcionando.
   - Alternativa (la propuesta inicial): una factoría que lanza y reintenta en cada petición. Exige un *handler* de excepciones global para dar 503 en lugar de 500, y también afecta al GET.
2. **Rama de S07.** *Resuelta por el usuario*: la puesta al día y el ejercicio de S07 van en `session-07` (convención del repo), no en `session-07/pre-exercise`, que git no podría crear mientras exista `session-07`.
3. **`openspec/config.yaml`.** Su `context` está desfasado: habla de los SDK oficiales y de `LLM_PROVIDER`, retirados en S03/S04. ¿Se actualiza junto con la ruta de las notas, o en un change aparte? Recomendado: solo la ruta en este change.

**Verificaciones durante la implementación** (no requieren decisión salvo que fallen):

1. ¿`EmailRecognizer` está activo para `es` en la versión fijada de Presidio? Si no, se registra explícitamente (D11).
2. ¿`EmailRecognizer` o `UrlRecognizer` usan `tldextract` con red en el primer uso? Si es así, cómo se fija la copia local (el nombre del extractor global) y que la guarda de red de los tests lo confirme.
3. Inventario de los tipos de entidad que detecta el analizador en las tres transcripciones semilla (`DATE_TIME`, `URL`, `ORGANIZATION`, `NRP`…). Si degradan el texto, se lleva al usuario.
4. Resolución universal de uv con `requires-python >= 3.11`, el extra de pandera, y pandas 2 o 3 con pandera.
5. La versión del wheel `es_core_news_md` frente a la *minor* de spaCy, y que `spacy.util.is_package("es_core_news_md")` dé `True` con la instalación por URL.
6. pandas: que los dos `to_datetime` con `errors="coerce"` den `NaT` sin lanzar en una columna mezclada, y `0002` como `2024-03-12` en la semilla. Y que el `dayfirst` del directo realmente pierde esa fecha, para documentarlo en el README.
7. pandera con `strict="filter"` y `lazy=True`: los nombres de las comprobaciones (con sus argumentos), que `index` sea nulo en los fallos de columna y de dtype, y el resultado 4/0/1 en la semilla.
8. Que `import app.main` en un proceso limpio no cargue pandas por un import oportunista de un tercero (LiteLLM, Instructor). Si lo hace, se propone ajustar el escenario de `ci-pipeline`.
9. Que la ingesta de la semilla dé 6 documentos y la transcripción de Acme 7 turnos, con BOM y sin ella.
10. El tiempo de `uv sync --locked` en CI antes y después.

**Resultado de las verificaciones** (tareas 1.1-1.3, orquestador y `backend-engineer`):

- **Versiones (4, 5).** Se resuelven sin restricciones adicionales: pandas 3.1.0, pandera 0.36.0 (`pandera.pandas` importa sin extra), presidio-analyzer 2.2.366, spaCy 3.8.18, `es_core_news_md` 3.8.0 (por URL), Faker 40.63.0 y PyYAML 6.0.3. `spacy.util.is_package("es_core_news_md")` da `True`. `uv export --no-default-groups` no incluye nada del grupo `data`. **pandas es 3.x, no 2.x:** D10 se escribió pensando en pandas 2, así que la limpieza se verifica sobre 3.1 (dtype `str` por defecto, resolución de fechas); si da problemas, se propone al usuario fijar `pandas<3`.
- **1. `EmailRecognizer` en `es`:** activo por defecto con presidio-analyzer 2.2.366, junto con `PhoneRecognizer`, `UrlRecognizer`, `DateRecognizer`, `EsNifRecognizer`, `EsNieRecognizer`, `IbanRecognizer` y otros. No hace falta registrarlo.
- **2. `tldextract` con red: sí.** `EmailRecognizer.validate_result` llama a `tldextract.extract`, que en el primer uso intenta descargar la lista de sufijos de `publicsuffix.org` (y de GitHub), recurre a la copia incluida si falla y guarda el resultado en la caché del usuario. `build_analyzer` sustituye el extractor global (`tldextract.tldextract.TLD_EXTRACTOR`) por `TLDExtract(suffix_list_urls=(), cache_dir=None)`: solo la copia incluida, sin red ni escritura en disco.
- **3. Inventario en las transcripciones semilla:** además de `PERSON`, `EMAIL_ADDRESS` y `LOCATION`, aparecen `URL` (dominios dentro de los emails y fragmentos como `j.ro`) y `ORGANIZATION` (`OEE`, `LOPDGDD`, un email). También falsos positivos de spaCy:
  - `PERSON`: `Buenos días` y `Quería`;
  - `LOCATION`: `Mándalo`, y `Laura Fernández` como hablante;
  - `BUDGET-2024-0005` como `LOCATION` y `CLI-0288` como `PERSON` (los reconocedores propios, con 0,95, ganan por puntuación);
  - spans que cruzan el `:` del hablante.

  El usuario eligió **restringir las entidades por defecto y recortar en `:` y en los saltos de línea** (D11, pasos 2 y 2b). Restos conocidos y aceptados mientras la PII no esté conectada: los falsos positivos de spaCy reciben un nombre o una ciudad falsos, y un nombre etiquetado como `LOCATION` recibe una ciudad.
- **8. `import app.main`** en un proceso limpio no carga pandas, pandera, Presidio, spaCy, Faker ni numpy. El escenario de `ci-pipeline` se mantiene.
- **6 y 7. pandas 3.1 y pandera 0.36.**
  - Las columnas `str` por defecto de pandas 3 pasan el `Column(str)` de pandera, y las fechas en `[us]` pasan como `datetime64[ns]`: la preocupación de D10 no se materializa.
  - Los nombres de las comprobaciones coinciden con D10, y los fallos sin fila traen `index=None`.
  - Con la semilla: 6 → 5 → 4 / 0 / 1, y `0002` es el `2024-03-12`.
  - El `dayfirst=True` del directo convierte `12/03/2024` en `NaT` con pandas 3.1 y este orden de filas (con un `UserWarning`). Se documenta en el README.

**Ajustes de la implementación respecto a D3, D5, D7 y D10** (dentro de lo que piden las specs):

- **D10, fechas.** ISO con `format="%Y-%m-%d"` en lugar de `"ISO8601"`: en pandas 3.1, `ISO8601` falla con zonas horarias mezcladas incluso con `errors="coerce"`, y además admite `2024/03/12` y horas. Fechas fuera de rango y valores que no son texto pasan a `NaT`.
- **D10, `content_hash`.** Las claves nulas **se omiten** del JSON canónico, en lugar de serializarse como `null`. Si no, una clave ausente en un registro pero presente en otro del lote entraba como `null`, y el hash de un mismo presupuesto dependía del lote (requisito "Hash determinista"). `TBD`, `N/A` y la clave ausente siguen dando el mismo hash.
- **D10, deduplicación.** Solo se ordena por `signed_at`, de forma estable, conservando el orden de entrada. Selecciona las mismas filas y no falla con identificadores de tipos mezclados. La moneda solo se pasa a mayúsculas si es texto. `validate_with_policy` lanza `ValueError` si el índice no es único.
- **D11.** `entities=[]` devuelve el texto sin cambios (Presidio lo interpretaría como "todas"). El modelo ausente lanza `SpacyModelNotInstalledError`.
- **D3.** `tldextract` se declara en el grupo `data`, porque `analyzer.py` lo importa directamente.
- **D5 y D7.**
  - Las CLIs escriben el uso y los errores en stderr. `inspect` sale con 2 sin argumentos y con 1 si la carpeta no existe.
  - También se ignoran las carpetas ocultas.
  - Los campos de texto del catálogo se recortan, así que `decision_reason` llega sin el salto final del YAML.
  - Mensajes de error que la tabla de D7 no cubría:
    - un fallo de lectura antes del primer fichero da `could not read source location '<loc>'`, y después de *n* ficheros, `could not read file #n+1`;
    - un rechazo, o la falta de catálogo dentro de `run`, da `<Tipo>: source cannot be ingested`, y el job queda `failed`.

**Cambios de spec que se proponen** (huecos encontrados; ya incorporados por el orquestador a las specs del change, salvo el último, que depende de la verificación 8):

- `document-ingestion` / "Orquestación de una ingesta":
  - añadir "una fuente `include` cuyo formato no tiene parser deja el job `failed` (`KeyError`)", porque hoy solo se cubren los fallos del loader y del parser;
  - aclarar que, si en segundo plano ocurre un `IngestionRejected`, el servicio marca el job `failed` (el orquestador no lo toca).
- `document-ingestion` / "Loader de ficheros" y `data-catalog` / "Inspección de hechos": aclarar que se ignoran los ficheros ocultos (`.DS_Store`, `.gitkeep`). En macOS, el recuento de "6 ficheros" depende de ello.
- `data-cleaning` / "Limpieza reparable": las filas sin `budget_id` no se deduplican entre sí.
- `data-catalog` / "Validación del catálogo en el arranque": si se adopta la opción recomendada de la pregunta 1, un escenario "el catálogo no se recarga; corregirlo exige reiniciar".
- `pii-pseudonymization` / "Almacén de mappings y olvido": "el nuevo seudónimo es distinto del anterior" solo se cumple con probabilidad muy alta. Se puede reformular como "se genera de nuevo", o mantener con la semilla fija.
- `ci-pipeline` / "Estructura y cobertura de la ingesta": depende de la verificación 8.
