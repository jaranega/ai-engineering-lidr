## Context

Ejercicio de la **sesión 07** (módulo 3, Data-driven AI) en la rama `session-07`. Este change crea un pipeline mínimo **JSON → chunks → vectores** en memoria: no persiste nada y no hace búsquedas. El directo de S07 parte de él para comparar estrategias de chunking, y S08 lo persistirá en PostgreSQL + pgvector.

Material de referencia:

- `AIEngineer-notas/07_Embeddings/00_ejercicio-pipeline-embeddings-chunking.md` (el enunciado), `03_estrategias-chunking.md` y `grabacion-y-material-sesion-7.md`. Consejo 4 del mentor: los filtros exactos van por metadatos, no por embeddings.
- `AIEngineer-notas/08_BBDD_vectoriales/00_ejercicio-migracion-pgvector-busqueda.md`, leído solo para D15:
  - tablas `documents` y `chunks`, con `id BIGINT`, `embedding vector(1536)` y `metadata JSONB` con índice GIN;
  - `POST /embeddings/ingest` pasa a recibir un único presupuesto y a persistirlo en una transacción;
  - `POST /search` con `cosine_distance`;
  - SQLAlchemy asíncrono con `asyncpg`.
- Rama oficial `session_07`: de ella solo se copia `data/budgets_sample.json`.
- Precedentes del repo:
  - `app/services/moderation.py`: cliente de OpenAI con timeout propio y `max_retries=0`, y factoría con `lru_cache` que registra `moderation_disabled` (`no_openai_key`);
  - `app/routers/ingestion.py`: errores de dominio traducidos a HTTP con `{"reason": …}`;
  - `app/ingestion/service.py`: un servicio con su factoría `get_*` fuera de `app/services`;
  - `scripts/demo_pii_s06.py`: inserta la raíz del repo en `sys.path`.

**Estado de partida:**

- **Dependencias.** `openai` 2.54.0 y `tiktoken` 0.14.0 ya están instalados, pero solo como dependencias transitivas de `litellm==1.106.4`. No hay numpy en la imagen. En desarrollo sí lo hay, por el grupo `data` (pandas) y por Streamlit.
- **`Settings`** exige la key del `PRIMARY_MODEL`. Con la configuración por defecto (`gpt-4o-mini`), la API no arranca sin `OPENAI_API_KEY`. Solo puede arrancar sin esa key con un primario de Anthropic.
- **Logs.** `openai` ya está en `NOISY_LOGGERS`, así que nunca baja de INFO y no vuelca peticiones.
- **Tests.** `conftest` bloquea los sockets en cada test y limpia las cachés `get_*`. `tests/test_structure.py` comprueba los imports por AST: hoy solo admite `openai` en `app/services/moderation.py`, y `FORBIDDEN_OUTSIDE_SERVICES` también incluye `openai`.
- **Docker.** La imagen copia `app/` y `data/` (de root, solo lectura) y ejecuta con un usuario no root. `scripts/` queda fuera por la spec `container-runtime`.
- **tiktoken sin red** (comprobado en el código instalado). LiteLLM 1.106.4 **ya no** fija `TIKTOKEN_CACHE_DIR` al importarse: su `default_encoding.py`, que apunta tiktoken a la copia de `cl100k_base` incluida en el paquete, solo se carga en diferido, y solo si LiteLLM cuenta tokens por la ruta Python y no por la nativa en Rust. Por tanto, ni el proceso de la API ni `conftest` garantizan hoy que `tiktoken.get_encoding("cl100k_base")` funcione sin red (D5). El orquestador lo ha comprobado: tras `import litellm` y tras `import app.main`, `TIKTOKEN_CACHE_DIR` sigue sin definir.

## Goals / Non-Goals

**Goals:**

- Cumplir el enunciado: chunker estructural, embedder por lotes con reintentos, endpoint, CLI de coseno y *sanity check*.
- Mantener las reglas del repo:
  - el router no tiene lógica;
  - el SDK queda confinado a un único módulo;
  - los logs no llevan contenido;
  - la API arranca sin `OPENAI_API_KEY`;
  - los tests no usan red ni keys.
- Recuento de tokens **determinista y sin red**, también en CI y en Docker.
- Dejar a S08 las piezas reutilizables (chunker, embedder, modelo, dimensión y metadatos) **sin** persistencia ni abstracciones de repositorio.

**Non-Goals:**

- Persistencia, búsqueda e índices (S08).
- Otras estrategias de chunking, otros modelos y Matryoshka (directo de S07).
- Conectar con `app/ingestion` o con la seudonimización.
- Límites de tamaño por petición, caché de embeddings y versión asíncrona del cliente.
- Cambios en Streamlit, en la estimación o en la imagen Docker.

## Decisions

### D1. Decisiones ya tomadas por el usuario (no se reabren)

| # | Decisión | Alternativa descartada | Motivo |
|---|---|---|---|
| a | Embeddings con el **SDK de OpenAI** (`client.embeddings.create`). El chat, Instructor y la moderación siguen con LiteLLM | `litellm.embedding`, que respeta la regla y no depende del proveedor | El valor de LiteLLM es el *fallback* entre proveedores, y aquí es dañino: los vectores de modelos distintos no son comparables, y Anthropic no tiene API de embeddings. La solución oficial (`session_07`, `session_07_live` y siguientes) usa `embeddings.create`, así que comparar en S08+ es directo. Consecuencias: delta de `llm-provider`, lista permitida del test de estructura y excepción en `CLAUDE.md` junto a la de la moderación |
| b | `data/budgets_sample.json` copiado **tal cual** de la rama oficial `session_07` (`estimator/data/budgets_sample.json`). Solo los datos, no el código | Generar 15 presupuestos ficticios | Es el corpus del programa y el que usarán los ejemplos de S08. La semilla de S06 (`data/seed/budgets`) tiene otro esquema, con fases y sin `components` |
| c | Tests con un **cliente de OpenAI simulado**, aunque el enunciado no los pide | Sin tests | Convención del proyecto |
| d | `app/embedding_pipeline/` (ai-engineer); `app/routers/embeddings.py` y su registro en `main.py` (backend-engineer); `tests/embedding_pipeline/` (qa-engineer); `scripts/compare.py` y los datos (ai-engineer); `pyproject.toml` (backend-engineer) | `embedding_pipeline/router.py`, como en el enunciado; o el embedder en `app/services/` (sin excepción a la regla) | Los routers del proyecto viven en `app/routers/`. El paquete conserva la forma del enunciado y de la solución oficial |
| e | Ruta `POST /api/v1/embeddings/ingest` | `/embeddings/ingest` | Todas las rutas de negocio cuelgan de `/api/v1` |
| f | `openai>=2.54` y `tiktoken>=0.14` declaradas explícitamente | Seguir con ellas como transitivas | El código las importa directamente. Si LiteLLM dejara de traerlas, o cambiara su versión, se rompería en silencio |
| g | Rama `session-07`. Se corrige la ruta de las notas en `CLAUDE.md` y en `openspec/config.yaml` (`/Users/javiaranega/claude/AIEngineer-notas/`) y se añade la fila de S07 | Rama `session-07/pre-exercise` | Una rama por sesión |

### D2. Paquete, capas e imports

```
app/embedding_pipeline/
├── __init__.py        # docstring only (python -m ...compare must not load it twice)
├── schemas.py         # Budget*, Chunk, EmbeddedChunk, Ingest*; EMBEDDING_MODEL, EMBEDDING_DIM,
│                      # MAX_INPUT_TOKENS
├── chunker.py         # JSONStructuralChunker, get_token_encoding() (tiktoken, offline)
├── embedder.py        # Embedder (Protocol), OpenAIEmbedder, build_embedder, PROVIDER_ERRORS,
│                      # EmbeddingsUnavailableError, estimated_cost_usd; the ONLY `openai` import
├── similarity.py      # cosine_similarity (stdlib)
├── service.py         # EmbeddingPipeline, ChunkTooLongError, EmbeddingFailedError,
│                      # get_embedding_pipeline
├── compare.py         # CLI: main(argv) -> int
└── SANITY_CHECK.md
app/routers/embeddings.py   # HTTP only
scripts/compare.py          # thin wrapper over app.embedding_pipeline.compare
data/budgets_sample.json
```

**Dependencias**, en una sola dirección:

- `routers.embeddings → embedding_pipeline.{service, schemas}`.
- `service → {chunker, embedder, schemas, app.config}`. `app.config` se usa solo en la factoría.
- `chunker → {schemas, tiktoken}`.
- `embedder → {schemas, openai, structlog}`.
- `compare → {embedder, similarity, app.config}`.
- `similarity` solo usa la stdlib.

`app/embedding_pipeline` **no** importa `app.services`, `app.prompts`, `app.ingestion`, `fastapi`, `litellm`, `instructor`, `anthropic`, `redis`, numpy ni scikit-learn.

**Alcance de la regla de numpy** (decisión del usuario): la prohibición de numpy y scikit-learn se aplica a `app/embedding_pipeline/` y a los módulos que carga la API, no a todo el proyecto. *Alternativa descartada*: "ningún módulo del proyecto", que contradice `app/ingestion/cleaning/budget_records.py` (S06), donde numpy es legítimo porque va con pandas en el grupo `data`. La factoría no necesita `Depends`, igual que `get_ingestion_service`. `app.config` importa LiteLLM de forma transitiva, pero la regla, comprobada por AST, se refiere a los imports directos, como en el resto del repo.

- *Alternativa descartada*: `EmbeddingsUnavailableError` y `EmbeddingFailedError` en un `errors.py` propio. Sería un módulo más, fuera de la lista de la propuesta. Cada error vive donde se lanza:
  - `EmbeddingsUnavailableError` en `embedder.py`, porque la lanza `build_embedder` y la usan el servicio y la CLI;
  - `EmbeddingFailedError` en `service.py`, porque solo el servicio traduce los errores del SDK.

  El router importa ambos desde `service`, que reexporta el primero.

### D3. Esquemas (`schemas.py`)

- `ClientMetadata`, `BudgetComponent`, `Budget` e `IngestRequest` llevan `ConfigDict(extra="forbid")`.
  - En `IngestRequest` es decisión del usuario (ya en la spec): evita que un campo mal escrito, como `budget` en lugar de `budgets`, se ignore en silencio. *Alternativa descartada*: aceptar campos extra en el sobre de la petición.
  - `Chunk`, `EmbeddedChunk`, `IngestStats` e `IngestResponse` son modelos de salida, sin `forbid`.
- **Identificadores** (decisión del usuario): `budget_id` y `component_id` siguen el patrón `^[A-Za-z0-9._-]+$`. Así `::` no puede aparecer dentro de un identificador y el `chunk_id` siempre se descompone de forma inequívoca, lo que importa cuando S08 lo use como clave natural. Todos los identificadores del sample lo cumplen. *Alternativa descartada*: cualquier `str` no vacío, con el que `A::B` + `C` y `A` + `B::C` darían el mismo `chunk_id`.
- **Validadores** (`model_validator(mode="after")`):
  - `component_id` único dentro de un `Budget`, y `budget_id` único dentro de un `IngestRequest`. El mensaje nombra el identificador repetido, que es un código, no contenido de cliente.
  - `budgets` con `min_length=1`.
  - `sector` y `complexity` como `Literal`.
  - `country` con `^[A-Z]{2}$`.
  - `year` entre 2000 y 2100.
- **No se valida** que `total_estimated_hours` sea la suma de los componentes ni que `dependencies` apunte a componentes existentes. La spec no lo pide, y el chunker no usa esos datos.
- `metadata: dict[str, str | int]`. En el modo *smart* de Pydantic, `year` y `estimated_hours` siguen siendo `int` y no se convierten a `str`.
- **Constantes del contrato del vector**: `EMBEDDING_MODEL = "text-embedding-3-small"`, `EMBEDDING_DIM = 1536` y `MAX_INPUT_TOKENS = 8191` (el máximo de tokens que el modelo acepta por entrada; lo usa D7).
  - Viven aquí y no en `embedder.py` para que el chunker (tokenizador), el servicio y S08 (`Vector(EMBEDDING_DIM)`) las importen sin cargar el SDK.
  - Son constantes y no `Settings`: cambiar de modelo o de dimensión obliga a volver a embeber todo el corpus, así que no es configuración de despliegue.
- *Alternativa descartada*: añadir los esquemas a `app/schemas.py`, como el resto del contrato HTTP. El enunciado los sitúa en el paquete, y S08 y el directo los usan fuera de HTTP (chunker y embedder).

### D4. Chunker estructural (`chunker.py`)

- `JSONStructuralChunker().chunk(budgets) -> list[Chunk]`, con el texto, el `chunk_id` y los metadatos exactos de la spec. El texto se construye con una plantilla de módulo (`str.format`) y **no** incluye `client_metadata.name` ni `country`.
- No define un `Protocol` `Chunker`: el directo introducirá otras estrategias y fijará la interfaz común con dos implementaciones reales. Hoy solo hay una.
- El constructor no recibe parámetros. El recuento usa `get_token_encoding()` (D5).
  - *Alternativa descartada*: inyectar un contador de tokens. La spec exige el recuento real de `cl100k_base` también en los tests, así que un doble no aportaría nada y el problema de la red (D5) seguiría.

### D5. Recuento de tokens sin red

```python
@lru_cache(maxsize=1)
def get_token_encoding() -> tiktoken.Encoding:
    bundled = _bundled_bpe_dir()  # litellm/litellm_core_utils/tokenizers, via find_spec
    if bundled is not None:
        os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(bundled))
    return tiktoken.encoding_for_model(EMBEDDING_MODEL)  # cl100k_base
```

- **Copia local.** `_bundled_bpe_dir()` localiza el paquete con `importlib.util.find_spec("litellm")`, que no lo importa (la regla de imports se cumple), y devuelve la carpeta `tokenizers` si existe. Esa carpeta contiene el fichero `9b5ad71b2ce5302211f9c61530b329a4922fc6a4`, que es la clave de caché de tiktoken para la URL de `cl100k_base`. tiktoken comprueba su SHA-256 al cargarlo.
- **`setdefault`.** Respeta un `TIKTOKEN_CACHE_DIR` explícito. LiteLLM, cuando carga su codificación en diferido, fija la misma ruta, así que no hay conflicto.
- **Una carga por proceso**, perezosa, en el primer `chunk()`. `conftest` **no** limpia esta caché, igual que con `build_analyzer`.
- **Docker.** La ruta está dentro de `.venv` (de root, solo lectura). Con el fichero presente y el hash correcto, tiktoken solo lee. Si faltara, tiktoken intentaría descargarlo y escribirlo en esa ruta: como es un directorio indicado por el usuario, el `OSError` se propagaría y daría un 500. Con la caché por defecto (`/tmp/data-gym-cache`, que el usuario `app` puede escribir) descargaría en silencio, que es justo la red implícita que se quiere evitar.
- **Lo que lo garantiza** es un test que carga la codificación con los sockets bloqueados, más todos los tests del chunker, que ya corren sin red. Si una subida de LiteLLM moviera el fichero, CI fallaría en lugar de descargarlo.
- *Alternativa descartada*: confiar en que LiteLLM fije la variable (premisa inicial). En 1.106.4 no ocurre al importarlo (ver Context).
- **Elegida por el usuario.** *Alternativa descartada* (usuario): incluir en el repo una copia del BPE (unos 1,7 MB, en `data/tokenizers/`). No dependería de la estructura interna de LiteLLM, pero añade un binario y su licencia, para un acoplamiento que ya cubre el test sin red con LiteLLM fijado.
- *Alternativa descartada*: descargarlo en el `Dockerfile` y en un paso de CI. Cambia las specs `container-runtime` y `ci-pipeline`, y en local seguiría habiendo red implícita.

### D6. Embedder (`embedder.py`)

```python
class Embedder(Protocol):
    def embed_one(self, text: str) -> list[float]: ...
    def embed_many(self, chunks: list[Chunk]) -> list[EmbeddedChunk]: ...

PROVIDER_ERRORS: tuple[type[Exception], ...] = (openai.OpenAIError,)
EMBEDDING_TIMEOUT_S = 30
BATCH_SIZE = 100
RETRY_DELAYS_S = (1, 2, 4)
PRICE_PER_MILLION_TOKENS_USD = 0.02  # list price, changes over time: check before trusting it

class OpenAIEmbedder:
    def __init__(self, client: openai.OpenAI, *, sleep: Callable[[float], None] = time.sleep,
                 batch_size: int = BATCH_SIZE) -> None: ...

def build_embedder(api_key: str | None) -> OpenAIEmbedder   # raises EmbeddingsUnavailableError
def estimated_cost_usd(tokens: int) -> float                 # tokens / 1_000_000 * PRICE
```

- **Cliente.** `openai.OpenAI(api_key=…, timeout=EMBEDDING_TIMEOUT_S, max_retries=0)`, igual que la moderación. Se crea sin red, una vez por proceso (D7).
  - `max_retries=0` evita que los reintentos propios del SDK ante un 429 se acumulen con el calendario 1-2-4 s del enunciado.
  - Coste: los 5xx y los errores de conexión tampoco se reintentan (Risks).
  - El timeout es una constante, como `MODERATION_TIMEOUT_S`. *Alternativa descartada*: reutilizar `LLM_TIMEOUT` (60 s), que mide generaciones, no embeddings.
- **Lotes.** `embed_many` trocea en lotes de 100 y hace `client.embeddings.create(model=EMBEDDING_MODEL, input=[...])`, sin `dimensions`.
  - Los vectores se ordenan por `data[i].index` y se emparejan con `zip(..., strict=True)`. Con una lista vacía no hay llamada.
  - Cada `EmbeddedChunk` se construye con los campos del `Chunk` más `embedding`.
- **`embed_one(text)`** envía `input=[text]` con los mismos reintentos. No emite `embedding_batch_done`, porque no tiene `token_count` y no es un lote de chunks (confirmado por el usuario). *Alternativa descartada*: emitirlo con `chunks = 1` y los tokens del `usage` de la API, que mezclaría dos definiciones de `tokens` en el mismo evento.
- **Reintentos.** Un único método privado, `_create(texts)`, hace la llamada:
  - ante `openai.RateLimitError`, registra `embedding_rate_limited` (`attempt` = número del intento fallido, de 1 a 3; `retry_in_s`), espera con `sleep` y reintenta;
  - si falla el cuarto intento, propaga el último error;
  - cualquier otro error se propaga sin reintentar.

  `sleep` es inyectable: los tests verifican las esperas sin dormir.
  - *Alternativa descartada*: respetar la cabecera `Retry-After`. El enunciado fija 1, 2 y 4 s.
- **Logs.** `embedding_batch_done` incluye `chunks`, `tokens` (la suma de `token_count`), `latency_ms` (incluye las esperas de los reintentos: es la latencia que ve quien llama) y `model`. Nunca registra textos, vectores, la key ni `str(exc)`.
- **Errores del SDK.** El embedder **los propaga** (lo exige la spec). `PROVIDER_ERRORS` permite que el servicio y la CLI los capturen sin importar `openai`, así que `embedder.py` sigue siendo el único módulo que importa el SDK.
  - *Alternativa descartada*: que el embedder los traduzca a un error de dominio. Contradice la spec ("se propaga `RateLimitError`") y oculta el tipo a los tests del embedder.
  - *Alternativa descartada*: que el servicio capture `Exception`. Convertiría un bug propio en un "fallo del proveedor".
- **El `Protocol`** sirve para dos cosas: que los tests del servicio, del endpoint y de la CLI usen un embedder falso sin cliente, y que el directo pruebe otro modelo (por ejemplo, `sentence-transformers`) sin tocar el servicio. Sigue el patrón de `Moderator`.

### D7. Servicio, dependencia y errores HTTP

```python
class ChunkTooLongError(Exception):
    chunk_id: str
    token_count: int
    max_tokens: int


class EmbeddingFailedError(Exception):
    error_type: str
    status_code: int | None


class EmbeddingPipeline:
    def __init__(self, *, chunker: JSONStructuralChunker, embedder: Embedder | None) -> None: ...
    def ingest(self, request: IngestRequest) -> IngestResponse: ...


@lru_cache
def get_embedding_pipeline() -> EmbeddingPipeline: ...
```

- **Factoría.** Llama a `build_embedder(get_settings().api_key("openai"))`.
  - Sin key, captura `EmbeddingsUnavailableError`, registra **una vez** `embeddings_disabled` con `reason="no_openai_key"` (como `moderation_disabled`; ya está en la spec) y construye el pipeline con `embedder=None`.
  - No se llama en el *lifespan*: la spec pide construirlo la primera vez que se usa. Añadir una key exige reiniciar, igual que con la moderación.
  - *Alternativa descartada*: una factoría que lanza la excepción. `lru_cache` no guarda las excepciones, pero un error dentro de `Depends` acaba en 500, salvo con un *exception handler* global, un patrón que el repo descartó en S06 (D5).
- **`ingest`:**
  1. Sin embedder, lanza `EmbeddingsUnavailableError` **antes de trocear**: ninguna llamada y ningún coste de tokenizar.
  2. `chunks = chunker.chunk(request.budgets)`.
  3. **Comprobación de longitud** (decisión del usuario): si algún chunk tiene `token_count > MAX_INPUT_TOKENS`, lanza `ChunkTooLongError` con el **primero** en orden, sin llamar a la API. Es el uso que el enunciado da a `token_count` ("detectar chunks anómalos antes de llamar a la API"). No registra nada: el `chunk_id` lo ha enviado el propio cliente y es un código.
     - *Alternativa descartada*: dejar que la API responda 400, que acaba en un 500 `embedding_failed` tras una llamada inútil y sin decir qué chunk falla.
     - *Alternativa descartada*: validarlo en `IngestRequest`. Exigiría tokenizar dentro de Pydantic, y la longitud depende del texto que monta el chunker, no de un campo.
     - *Alternativa descartada*: listar todos los chunks que se pasan. El primero basta para corregir, y el cuerpo queda acotado.
  4. `embed_many(chunks)`. Ante `PROVIDER_ERRORS`, registra `embedding_ingest_failed` (`error_type` y `status_code` si existe) y lanza `EmbeddingFailedError(...) from None`. El `from None` corta la cadena, así que el mensaje del SDK nunca llega a una traza.
  5. Monta `IngestStats`: `total_budgets = len(request.budgets)` (los presupuestos sin componentes también cuentan), `total_chunks`, `total_tokens` (D10) y `estimated_cost_usd = estimated_cost_usd(total_tokens)`, **sin redondear** (la spec compara con la fórmula exacta).
- **Router** (`APIRouter(prefix="/embeddings", tags=["embeddings"])`, incluido con `/api/v1`, endpoint `def`):

| Excepción | HTTP | `detail` |
|---|---|---|
| Validación | 422 | El de FastAPI |
| `EmbeddingsUnavailableError` | 503 | `{"reason": "embeddings_unavailable"}` |
| `ChunkTooLongError` | 422 | `{"reason": "chunk_too_long", "chunk_id": …, "token_count": …, "max_tokens": 8191}` |
| `EmbeddingFailedError` | 500 | `{"reason": "embedding_failed", "message": "Embedding generation failed."}` |

  El orden de comprobación es 422 de validación → 503 (sin key) → trocear → 422 `chunk_too_long` → llamada a la API. Los tres errores de dominio se lanzan como `HTTPException(...) from None` y se documentan en `responses=`, como en `ingestion`. El 422 de `chunk_too_long` comparte código con el de Pydantic pero se distingue por `detail.reason` (el de FastAPI es una lista). El router no registra nada: el evento lo emite el servicio, que tiene el contexto.
- **Otros fallos** (por ejemplo, tiktoken sin su fichero) no se traducen y dan el 500 genérico de FastAPI. Sus mensajes no llevan contenido de clientes.
- *Alternativa descartada*: orquestar en el router, como el enunciado. La regla del proyecto es "routers sin lógica", y S08 añadirá la transacción justo en `ingest`.

### D8. Similitud coseno (`similarity.py`)

`cosine_similarity(a, b)`:

- calcula `math.fsum(x * y for x, y in zip(a, b, strict=True))` dividido por el producto de las normas, cada una con `math.sqrt(math.fsum(x * x for x in v))`;
- lanza `ValueError` si las longitudes son distintas, si un vector está vacío o si una norma es 0;
- acota el resultado a [-1, 1], para que el redondeo no dé `1.0000000002`.

`fsum` aporta exactitud con una tolerancia de 1e-9. *Alternativa descartada*: `math.sumprod`, que solo existe desde Python 3.12, y el mínimo del proyecto es 3.11.

En S08 la distancia la calcula Postgres (`<=>`, que es `1 − coseno`). Este módulo queda para la CLI, y sus valores son directamente comparables con las distancias de S08.

### D9. CLI (`compare.py` y `scripts/compare.py`)

- `main(argv: Sequence[str] | None = None, *, embedder: Embedder | None = None) -> int`, con `argparse` (`--text-a` y `--text-b` obligatorios).
  - Si falta un argumento, `argparse` imprime el uso y sale con 2. Un texto vacío tras `strip()` también es un error de uso: la API lo rechazaría.
  - El parámetro `embedder` es para los tests. Sin él, la CLI construye el real.
- **Configuración.** Lee `get_settings()`, así que hay una sola fuente de configuración y lee `.env`.
  - Ante un `ValidationError`, imprime `format_config_error`, sin valores ni traza, y sale con 2. Con la configuración por defecto, el mensaje ya nombra `OPENAI_API_KEY`.
  - Con una configuración válida sin key de OpenAI (primario de Anthropic), `EmbeddingsUnavailableError` produce `error: OPENAI_API_KEY is not set` y sale con 2.
  - Un error de `PROVIDER_ERRORS` imprime solo el tipo y el status, y sale con 1.
  - *Alternativa descartada*: unos `Settings` mínimos solo con `OPENAI_API_KEY`. Evitaría depender de la configuración del chat, pero sería un segundo patrón de configuración.
- **Salida.** Llama a `configure_logging(settings)`, así que los logs van a stderr y stdout queda limpio con los dos textos y `Cosine similarity: 0.xxxx`.
- **`scripts/compare.py`** inserta la raíz en `sys.path` (como `demo_pii_s06.py`) y hace `raise SystemExit(main())`. `__init__.py` no importa `compare`, para que `python -m` no lo cargue dos veces (aviso de `runpy`).
- **Dentro del contenedor**: `docker compose exec api python -m app.embedding_pipeline.compare --text-a … --text-b …`.
  - *Alternativa descartada*: copiar `scripts/` en la imagen. Cambiaría la spec `container-runtime` y la lista blanca del `.dockerignore`.

### D10. `total_tokens` = suma de los `token_count`

- Es determinista, se conoce antes de llamar a la API y los tests lo pueden comprobar sin la respuesta.
- Para `text-embedding-3-small`, `cl100k_base` es el tokenizador que factura OpenAI y no hay *overhead* por mensaje, así que coincide con `usage.prompt_tokens`.
- *Alternativa descartada*: sumar `usage.prompt_tokens` de la respuesta. Obligaría a propagar el uso por el embedder y a simularlo en los tests, para obtener el mismo número.

### D11. Implementación síncrona

- El endpoint es `def`, así que Starlette lo ejecuta en el *threadpool*. El cliente `openai.OpenAI` (httpx) y `tiktoken.Encoding` se pueden compartir entre hilos.
- `time.sleep` en los reintentos bloquea un hilo del pool como mucho 7 s.
- Una carrera en el primer uso de las factorías `lru_cache` solo puede construir dos veces un objeto sin efectos, como pasa con las demás factorías.
- *Alternativa descartada*: `AsyncOpenAI` con `async def`. No aporta nada sin otras llamadas concurrentes. S08 (SQLAlchemy asíncrono) decidirá si mantiene `def` con su sesión o pasa a la versión asíncrona: el `Protocol` de D6 admite una segunda implementación.

### D12. Llamadas reales

- Rellenar `SANITY_CHECK.md` (tres llamadas a `embed_one` por pareja, de pocos tokens) y la prueba manual del endpoint con el sample (52 chunks, unos miles de tokens, menos de 0,001 $) **solo se hace con la aprobación explícita del usuario**, nunca en CI ni en los tests.
- `SANITY_CHECK.md` recoge los valores reales con 4 decimales, el modelo, la fecha y el comentario, sin inventar valores.

### D13. Tests y estructura (qa-engineer)

Cubren el requisito "Estructura y cobertura del pipeline de embeddings" del delta de `ci-pipeline`.

- **`tests/test_structure.py`:**
  - `REQUIRED_FILES`: los módulos de D2, `SANITY_CHECK.md`, `app/routers/embeddings.py`, `scripts/compare.py` y `data/budgets_sample.json`;
  - la lista permitida `{"app/embedding_pipeline/embedder.py": {"openai"}}` en `test_openai_and_anthropic_sdks_are_not_used_anywhere_in_the_app` **y** en `test_only_services_and_config_import_litellm_and_redis` (solo `openai`: `litellm` y `redis` siguen prohibidos ahí);
  - un test nuevo: ningún módulo de `app/embedding_pipeline` importa `litellm`, `instructor`, `anthropic`, `redis`, `numpy`, `sklearn`, `fastapi`, `app.services`, `app.prompts` ni `app.ingestion`, y solo `embedder.py` importa `openai`;
  - `app/embedding_pipeline` se añade a `API_LOADED_PACKAGES`, porque la API lo carga y la imagen no tiene el grupo `data`;
  - la prohibición de numpy y scikit-learn se comprueba solo en `app/embedding_pipeline` y en los módulos que carga la API (D2), no en `app/ingestion/cleaning`.
- **`conftest`**: `get_embedding_pipeline.cache_clear()` en `_clear_caches`. `get_token_encoding` no se limpia.
- **Dobles:**
  - un cliente falso con `embeddings.create(model, input)` que registra cada llamada y devuelve objetos con `data[i].embedding` e `index`;
  - errores reales del SDK (`openai.RateLimitError` y `openai.APIConnectionError`) construidos con `httpx.Request` y `httpx.Response`, sin red;
  - `sleep` registrado;
  - un embedder falso para el servicio, el endpoint y la CLI, mediante `dependency_overrides[get_embedding_pipeline]` o el parámetro `embedder`.
- **El 503 de la API**: como fija el escenario de la spec, `Settings` con primario `claude-haiku-4-5`, `ANTHROPIC_API_KEY` falsa y sin `OPENAI_API_KEY`, la factoría real (registra `embeddings_disabled` una vez), y `/health` en 200. Con el primario por defecto la API no arrancaría.
- **`chunk_too_long`**: un componente cuya descripción supera los 8191 tokens da 422 con `chunk_id`, `token_count` y `max_tokens`, sin llamar al embedder; sin key, la misma petición da 503 (orden de D7).
- **Identificadores**: un `budget_id` o `component_id` con `::`, espacios o vacío da 422.
- **Logs**: con marcadores secretos en los textos y en el mensaje del error simulado, ningún evento los contiene.
- **Tokenizador**: un test carga `get_token_encoding()` con los sockets bloqueados y comprueba que es `cl100k_base` (D5).

### D14. Documentación y harness

- **README**: cómo llamar al endpoint (con el sample y `curl` o `/docs`) y cómo ejecutar la CLI dentro y fuera de Docker.
- **`CLAUDE.md`**: la fila de S07, la ruta de las notas, la excepción del SDK junto a la de la moderación, `embedding_pipeline/` en el árbol de arquitectura y en la fila de `ai-engineer` de la tabla de propietarios.
- **`.claude/agents/ai-engineer.md`** (ya en el Impact de la propuesta): añadir `app/embedding_pipeline/` y su regla de imports.
- **`openspec/config.yaml`**: la ruta de las notas y, por decisión del usuario, la línea desfasada del stack ("SDKs oficiales openai y anthropic (seleccionables con LLM_PROVIDER)"), que pasa a describir LiteLLM con primario y respaldo, Instructor y la excepción del SDK de OpenAI para los embeddings. *Alternativa descartada*: corregir solo la ruta y dejar un contexto que OpenSpec inyecta en cada artefacto con un stack que ya no existe.

### D15. Cómo habilita el directo de S07 y S08 (sin implementarlo)

**Directo de S07** (otras estrategias de chunking y modelos):

- Otros chunkers devuelven la misma `list[Chunk]`, y el servicio no cambia. El `Protocol` común lo fija el directo, con dos implementaciones reales.
- Otro embedder (`sentence-transformers`, Matryoshka) implementa `Embedder`. Ojo: otra dimensión exige otra constante y otra columna en S08.

**S08** (pgvector + búsqueda), según su enunciado:

- **Ingesta persistida.** S08 cambia el contrato (un presupuesto por petición y respuesta sin vectores). `chunker.chunk([budget])` y `embedder.embed_many(chunks)` se reutilizan tal cual (pasos 3 y 4 de S08). La transacción entra en `EmbeddingPipeline.ingest`, y el router sigue sin lógica.
- **`EmbeddedChunk` es la entrada de `add_all`:**
  - `text` → `content`;
  - `embedding` → `Vector(EMBEDDING_DIM)`;
  - `metadata` → `metadata JSONB`. Sus claves (`client_sector`, `complexity`, `year`…) son las de los filtros `metadata->>'…'` del directo de S08, con tipos JSON nativos.
- **`chunk_id`.** En el esquema de S08 la clave primaria es `chunks.id BIGINT`, **no** el `chunk_id`. `{budget_id}::{component_id}` queda como identificador natural y trazable (en `metadata` o en una columna única), útil para detectar reingestas. El patrón de los identificadores (D3) garantiza que sea inequívoco.
- **`chunk_type = 'budget_component'`.** Es una constante del chunker estructural que S08 añadirá como columna. Hoy no entra en `metadata` porque la spec fija sus claves exactas.
- **`POST /search`.** Embebe la consulta con `embed_one` y el mismo `EMBEDDING_MODEL`: ingesta y consulta comparten la constante.
- **`compare.py`** lo sustituye `query_examples.py`. `similarity.py` queda como referencia para las distancias del directo.
- **No se crea ahora** ningún repositorio, `DATABASE_URL`, modelo SQLAlchemy ni identificador de documento.

## Risks / Trade-offs

- [El tokenizador depende de la estructura interna de LiteLLM] → La versión está fijada (`==1.106.4`). El test sin red de D5 falla en CI si una subida mueve el fichero, y tiktoken comprueba su hash. Si ocurre, la salida es incluir el BPE en el repo (alternativa descartada hoy).
- [Un lote de más de 300 000 tokens en total da un 400 de OpenAI] → Los chunks de más de 8191 tokens ya se rechazan con 422 antes de llamar (D7), pero 100 chunks cerca del límite podrían superar el tope por petición. Responde 500 `embedding_failed` sin coste. El sample está muy lejos (unos 100 tokens por chunk), y agrupar por tokens queda fuera de alcance.
- [Un texto que el chunker monta por encima de 8191 tokens se rechaza entero] → La petición da 422 aunque el resto de presupuestos sea válido. Es intencionado: el enunciado prohíbe partir por tamaño, y trocear textos largos es materia del directo.
- [Sin límite de tamaño por petición] → Una petición enorme tarda (lotes en serie de hasta 30 s más las esperas) y devuelve unos 30 KB de JSON por vector. Está fuera de alcance según la propuesta, y S08 deja de devolver vectores.
- [`max_retries=0`: los 5xx y los errores de conexión no se reintentan] → Es la semántica del enunciado ("el resto se propaga"). Se puede repetir la petición, porque la ingesta no tiene efectos.
- [Un 429 por `insufficient_quota` también se reintenta] → Son 7 s perdidos antes del 500, sin coste. No se distingue por `exc.code` para no apartarse de la spec.
- [El SDK decodifica los vectores con numpy si está instalado] → En desarrollo usa numpy y en la imagen `array`, con el mismo resultado (`list[float]`). La regla "sin numpy" se refiere a los imports de `app/embedding_pipeline` y de los módulos que carga la API (D2).
- [Con la configuración por defecto, la API no arranca sin `OPENAI_API_KEY`] → El 503 solo se da con un primario de Anthropic, y así lo fija el escenario de la spec. Es coherente con `Settings`.
- [El patrón de los identificadores rechaza ids con espacios u otros caracteres] → Un cliente con ids como `BUD 2024/14` recibe 422. Todo el sample cumple el patrón, y es el precio de un `chunk_id` inequívoco (D3).
- [Vectores en la respuesta HTTP] → Unos 1,6 MB con el sample. Es aceptable en un ejercicio en memoria.

## Migration Plan

- No hay datos persistentes ni variables de entorno nuevas. La ruta nueva no toca las existentes.
- `pyproject.toml` declara `openai` y `tiktoken`, que ya estaban en `uv.lock` como transitivas: el lock solo cambia sus metadatos, y el contenido de la imagen no cambia.
- Orden de aplicación:
  1. `pyproject.toml` y los datos;
  2. `app/embedding_pipeline/`;
  3. el router y `main.py`;
  4. los tests y el test de estructura;
  5. la documentación;
  6. las llamadas reales, solo con aprobación (D12).
- Marcha atrás: quitar el `include_router` y el paquete.

## Open Questions

Ninguna pendiente. El usuario resolvió las ocho preguntas de la primera versión del diseño:

| # | Tema | Dónde quedó |
|---|---|---|
| 1 | BPE de `cl100k_base`: copia de LiteLLM | D5 |
| 2 | `chunk_too_long` con 422 antes de llamar a la API | D3, D7 |
| 3 | Regla de numpy limitada a `app/embedding_pipeline` y a los módulos que carga la API | D2, D13 |
| 4 | Patrón `^[A-Za-z0-9._-]+$` en los identificadores | D3, D15 |
| 5 | `extra="forbid"` en `IngestRequest` | D3 |
| 6 | `embed_one` sin `embedding_batch_done` | D6 |
| 7 | Línea del stack de `openspec/config.yaml` | D14 |
| 8 | Alineación de specs y propuesta: precondición del 503, `embeddings_disabled`, delta de `ci-pipeline` y `.claude/agents/ai-engineer.md` en el Impact | D7, D13, D14 |

Quedan dos decisiones menores tomadas por defecto, que se pueden revertir sin tocar el resto: la CLI lee `Settings` completos (D9) y `latency_ms` de `embedding_batch_done` incluye las esperas de los reintentos (D6).
