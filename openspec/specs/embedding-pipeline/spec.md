# embedding-pipeline Specification

## Purpose
Convertir los presupuestos JSON con componentes en vectores: chunking estructural (un componente por chunk con la cabecera de contexto del presupuesto), embeddings `text-embedding-3-small` con el SDK de OpenAI en lotes y con reintentos, endpoint de ingesta en memoria sin persistencia (la persistencia en pgvector llega en S08), CLI de similitud coseno y un sanity check documentado con llamadas reales.
## Requirements
### Requirement: Modelo de presupuesto con componentes
El sistema SHALL validar los presupuestos de entrada con Pydantic v2 en `app/embedding_pipeline/schemas.py`. Los tres modelos MUST rechazar campos desconocidos. `budget_id` y `component_id` MUST cumplir el patrón `^[A-Za-z0-9._-]+$`, de modo que `{budget_id}::{component_id}` nunca sea ambiguo.

`ClientMetadata`:

| Campo | Tipo |
|---|---|
| `name` | `str` no vacío |
| `sector` | `Literal["finance", "ecommerce", "healthcare", "industrial"]` |
| `country` | `str`, código ISO de dos letras en mayúsculas (`^[A-Z]{2}$`) |

`BudgetComponent`:

| Campo | Tipo | Default |
|---|---|---|
| `component_id` | `str` no vacío | obligatorio |
| `name` | `str` no vacío | obligatorio |
| `description` | `str` | obligatorio |
| `tech_stack` | `list[str]` | obligatorio |
| `estimated_hours` | `int` ≥ 0 | obligatorio |
| `complexity` | `Literal["low", "medium", "high"]` | obligatorio |
| `dependencies` | `list[str]` | `[]` |

`Budget`:

| Campo | Tipo |
|---|---|
| `budget_id` | `str` no vacío |
| `client_metadata` | `ClientMetadata` |
| `project_summary` | `str` no vacío |
| `main_technology` | `str` no vacío |
| `year` | `int` entre 2000 y 2100 |
| `total_estimated_hours` | `int` ≥ 0 |
| `components` | `list[BudgetComponent]` (puede estar vacía) |

Los `component_id` MUST ser únicos dentro de un presupuesto, porque forman parte del `chunk_id`.

#### Scenario: Presupuesto válido
- **WHEN** se valida el primer presupuesto de `data/budgets_sample.json`
- **THEN** la validación pasa y `components` tiene sus componentes en el mismo orden

#### Scenario: Sector fuera de la lista
- **GIVEN** un presupuesto con `client_metadata.sector = "retail"`
- **WHEN** se valida
- **THEN** la validación falla

#### Scenario: Complejidad desconocida
- **GIVEN** un componente con `complexity = "extreme"`
- **WHEN** se valida
- **THEN** la validación falla

#### Scenario: Componente repetido
- **GIVEN** un presupuesto con dos componentes con `component_id = "AUTH-001"`
- **WHEN** se valida
- **THEN** la validación falla indicando el identificador repetido

#### Scenario: Campo desconocido
- **GIVEN** un componente con un campo `owner`
- **WHEN** se valida
- **THEN** la validación falla

#### Scenario: Identificador con separador
- **GIVEN** un presupuesto con `budget_id = "BUD::1"` o un componente con `component_id = "AUTH 001"`
- **WHEN** se valida
- **THEN** la validación falla

### Requirement: Datos de ejemplo
El repositorio SHALL incluir `data/budgets_sample.json`: una lista JSON de 15 presupuestos con 52 componentes en total, de los sectores `finance`, `ecommerce`, `healthcare` e `industrial`. Es una copia del fichero de datos de la rama oficial `session_07` del curso. Todos los presupuestos MUST validar contra `Budget`.

#### Scenario: Sample válido
- **WHEN** se cargan los 15 presupuestos de `data/budgets_sample.json` como `IngestRequest`
- **THEN** la validación pasa, sin `budget_id` repetidos y con 52 componentes en total

### Requirement: Chunker estructural
`JSONStructuralChunker` SHALL exponer un único método público, `chunk(budgets: list[Budget]) -> list[Chunk]`, que genera **un chunk por componente**. El orden es el de los presupuestos y, dentro de cada uno, el de sus componentes. Un presupuesto sin componentes no genera chunks.

`Chunk` tiene:

| Campo | Tipo |
|---|---|
| `chunk_id` | `str` |
| `text` | `str` |
| `metadata` | `dict[str, str \| int]` |
| `token_count` | `int` |

`EmbeddedChunk` hereda de `Chunk` y añade `embedding: list[float]`.

Reglas de cada chunk:

- `chunk_id` MUST ser `"{budget_id}::{component_id}"`.
- `text` MUST ser exactamente:
  ```
  [Project: {project_summary}]
  [Client sector: {sector} | Year: {year} | Main tech: {main_technology}]

  Component: {name}
  Description: {description}
  Tech stack: {tech_stack unido con ", "}
  Complexity: {complexity}
  Estimated hours: {estimated_hours}
  ```
- `text` MUST NOT incluir `client_metadata.name` ni `country`.
- `metadata` MUST tener exactamente estas claves, que no se embeben y sirven para filtrar después:
  - `budget_id`, `component_id`, `client_sector`, `main_technology`, `complexity`: `str`;
  - `year` y `estimated_hours`: `int`.
- `token_count` MUST ser el número de tokens de `text` con el tokenizador de `text-embedding-3-small` (`tiktoken`, `cl100k_base`). El tokenizador se carga una sola vez por proceso y MUST NOT descargarse. Se lee de la copia de `cl100k_base` que incluye el paquete de LiteLLM: se apunta `TIKTOKEN_CACHE_DIR` a ella si no está definida, sin importar LiteLLM.
- El chunker MUST NOT dividir ni solapar textos por tamaño, y no hace llamadas de red a APIs de modelos.

#### Scenario: Un chunk por componente
- **GIVEN** los 15 presupuestos del sample
- **WHEN** se trocean
- **THEN** se obtienen 52 chunks con `chunk_id` únicos, en el orden de los presupuestos y de sus componentes

#### Scenario: Cabecera de contexto del padre
- **GIVEN** el presupuesto `BUD-2024-001` con el componente `AUTH-001`
- **WHEN** se trocea
- **THEN** el chunk `BUD-2024-001::AUTH-001` empieza por `[Project: Mobile banking API with OAuth 2.0 authentication and PSD2 compliance]`, la segunda línea es `[Client sector: finance | Year: 2024 | Main tech: ruby_on_rails]`, contiene `Tech stack: ruby_on_rails, postgresql, redis` y no contiene `FintechCorp`

#### Scenario: Metadatos filtrables
- **WHEN** se trocea el componente `AUTH-001` de `BUD-2024-001`
- **THEN** `metadata` es `{"budget_id": "BUD-2024-001", "component_id": "AUTH-001", "client_sector": "finance", "main_technology": "ruby_on_rails", "year": 2024, "complexity": "high", "estimated_hours": 120}`

#### Scenario: Recuento de tokens
- **WHEN** se trocea cualquier componente
- **THEN** `token_count` es igual a `len(tiktoken.get_encoding("cl100k_base").encode(text))` y es mayor que 0

#### Scenario: Presupuesto sin componentes
- **GIVEN** un presupuesto con `components = []`
- **WHEN** se trocea
- **THEN** no se genera ningún chunk para él

### Requirement: Embedder de OpenAI
`OpenAIEmbedder` SHALL generar los embeddings con el modelo `text-embedding-3-small` a su dimensión nativa (1536), **llamando directamente al SDK de OpenAI** (`client.embeddings.create(model=..., input=[...])`). No pasa por LiteLLM, no tiene fallback a otro modelo y no envía `dimensions`.

Expone dos métodos:

- `embed_one(text: str) -> list[float]`;
- `embed_many(chunks: list[Chunk]) -> list[EmbeddedChunk]`. Devuelve los chunks en el mismo orden con su `embedding`, enviándolos en **lotes de hasta 100 textos por llamada**. Con una lista vacía MUST NOT llamar a la API.

Comportamiento ante errores y registro:

- **Cliente**: el embedder MUST crear el cliente con un timeout y sin los reintentos propios del SDK (`max_retries=0`), para que los únicos reintentos sean los suyos.
- **Límite de peticiones**: ante `openai.RateLimitError`, el embedder MUST reintentar la llamada del lote hasta 3 veces, esperando 1, 2 y 4 segundos. Si el cuarto intento también falla, propaga el último `RateLimitError`.
- **Otros errores**: cualquier otro error del SDK se propaga sin reintentar.
- **Log por lote**: cada lote completado MUST registrar `embedding_batch_done` con `chunks`, `tokens` (suma de `token_count`), `latency_ms` y `model`.
- **Log por reintento**: cada reintento MUST registrar `embedding_rate_limited` con `attempt` y `retry_in_s`.
- **Contenido de los logs**: ningún log MUST contener los textos, los vectores, la API key ni el mensaje de error del SDK.

El coste se estima con la constante de módulo `PRICE_PER_MILLION_TOKENS_USD = 0.02`, etiquetada como precio que cambia con el tiempo: `estimated_cost_usd(tokens) = tokens / 1_000_000 * 0.02`.

#### Scenario: Lotes de 100
- **GIVEN** 250 chunks y un cliente de OpenAI simulado
- **WHEN** se llama a `embed_many`
- **THEN** se hacen 3 llamadas con 100, 100 y 50 textos, cada una con `model = "text-embedding-3-small"` y sin `dimensions`, y los 250 `EmbeddedChunk` conservan el orden y su `chunk_id`

#### Scenario: Reintento por límite de peticiones
- **GIVEN** un cliente simulado que lanza `RateLimitError` dos veces y responde a la tercera
- **WHEN** se embebe un lote
- **THEN** el embedder espera 1 s y 2 s, devuelve los vectores y registra dos eventos `embedding_rate_limited`

#### Scenario: Reintentos agotados
- **GIVEN** un cliente simulado que siempre lanza `RateLimitError`
- **WHEN** se embebe un lote
- **THEN** se hacen 4 intentos en total, con esperas de 1, 2 y 4 s, y se propaga `RateLimitError`

#### Scenario: Otro error sin reintento
- **GIVEN** un cliente simulado que lanza `openai.AuthenticationError`
- **WHEN** se embebe un lote
- **THEN** se hace un solo intento y el error se propaga

#### Scenario: Lista vacía
- **WHEN** se llama a `embed_many([])`
- **THEN** devuelve `[]` sin llamar al cliente

#### Scenario: Coste estimado
- **WHEN** se estima el coste de 1 000 000 tokens
- **THEN** el resultado es `0.02`

### Requirement: Similitud coseno con la stdlib
El sistema SHALL calcular la similitud coseno en `app/embedding_pipeline/similarity.py` como `cosine_similarity(a, b) = (a · b) / (‖a‖ · ‖b‖)` usando solo la biblioteca estándar. Ningún módulo de `app/embedding_pipeline/` ni de los que carga la API MUST importar `numpy` ni `scikit-learn`. Dos vectores de distinta longitud, vacíos o con norma cero MUST producir `ValueError`.

#### Scenario: Vectores iguales y ortogonales
- **WHEN** se calcula la similitud de `[1, 2, 3]` consigo mismo y la de `[1, 0]` con `[0, 1]`
- **THEN** los resultados son `1.0` y `0.0`, con una tolerancia de 1e-9

#### Scenario: Vectores opuestos
- **WHEN** se calcula la similitud de `[1, 1]` con `[-1, -1]`
- **THEN** el resultado es `-1.0`, con una tolerancia de 1e-9

#### Scenario: Entrada inválida
- **WHEN** se calcula la similitud de `[1, 2]` con `[1, 2, 3]`, o de `[0, 0]` con `[1, 1]`
- **THEN** se lanza `ValueError`

### Requirement: Endpoint de ingesta de embeddings
La API SHALL exponer `POST /api/v1/embeddings/ingest`. La lógica no está en el router: un servicio del pipeline trocea con el chunker, embebe con el embedder y monta la respuesta. El endpoint MUST aparecer en `/docs` con el tag `embeddings`. Los vectores no se persisten.

Petición (`IngestRequest`, que rechaza campos desconocidos):
- `budgets: list[Budget]`, con al menos 1 elemento;
- los `budget_id` MUST ser únicos dentro de la petición.

Antes de llamar a la API, el servicio MUST comprobar que ningún chunk supera `MAX_INPUT_TOKENS = 8191`, el límite de entrada del modelo. Si alguno lo supera, la petición se rechaza sin embeber nada, identificando el primero en el orden de los chunks.

Respuesta 200 (`IngestResponse`):
- `chunks: list[EmbeddedChunk]`;
- `stats: IngestStats`, con:
  - `total_budgets: int`;
  - `total_chunks: int`;
  - `total_tokens: int` (suma de `token_count`);
  - `estimated_cost_usd: float`.

Errores:

| Código | Cuándo | Cuerpo |
|---|---|---|
| 422 | Validación de Pydantic | El de FastAPI |
| 422 | Un chunk supera `MAX_INPUT_TOKENS` | `{"detail": {"reason": "chunk_too_long", "chunk_id": <str>, "token_count": <int>, "max_tokens": 8191}}`, sin llamar a la API |
| 503 | Falta `OPENAI_API_KEY` (se comprueba antes de trocear) | `{"detail": {"reason": "embeddings_unavailable"}}`, sin llamar a ninguna API |
| 500 | Cualquier error de la API de embeddings, incluidos los reintentos agotados | `{"detail": {"reason": "embedding_failed", "message": "Embedding generation failed."}}` |

En el caso 500 se registra `embedding_ingest_failed` con el tipo de error y, si existe, el `status_code`, nunca el mensaje del proveedor.

La API MUST arrancar sin `OPENAI_API_KEY` cuando el modelo primario es de otro proveedor. El pipeline se construye la primera vez que se usa, una sola vez por proceso. Si en ese momento falta la key, MUST registrar una sola vez `embeddings_disabled` con `reason = "no_openai_key"`.

#### Scenario: Ingesta del sample
- **GIVEN** un embedder simulado que devuelve vectores de 1536 dimensiones
- **WHEN** se hace `POST /api/v1/embeddings/ingest` con los 15 presupuestos del sample
- **THEN** responde 200 con 52 chunks de 1536 dimensiones, y `stats` tiene `total_budgets = 15`, `total_chunks = 52`, `total_tokens` igual a la suma de los `token_count` y `estimated_cost_usd = total_tokens / 1_000_000 * 0.02`

#### Scenario: Presupuestos sin componentes
- **GIVEN** una petición con un presupuesto sin componentes
- **WHEN** se ingesta
- **THEN** responde 200 con `chunks = []`, `total_budgets = 1`, `total_chunks = 0`, `total_tokens = 0` y `estimated_cost_usd = 0.0`, sin llamar a la API

#### Scenario: Petición inválida
- **WHEN** se hace la petición con `budgets = []`, con dos presupuestos con el mismo `budget_id` o con un sector desconocido
- **THEN** responde 422 y no se llama a la API

#### Scenario: Chunk demasiado largo
- **GIVEN** un componente cuya descripción hace que su chunk supere los 8191 tokens
- **WHEN** se ingesta su presupuesto
- **THEN** responde 422 con `reason = "chunk_too_long"`, su `chunk_id`, su `token_count` y `max_tokens = 8191`, sin llamar a la API

#### Scenario: Sin API key
- **GIVEN** la API arrancada con `PRIMARY_MODEL=claude-haiku-4-5`, `ANTHROPIC_API_KEY` y sin `OPENAI_API_KEY`
- **WHEN** se hace `POST /api/v1/embeddings/ingest` dos veces con un presupuesto válido
- **THEN** las dos responden 503 con `reason = "embeddings_unavailable"`, se registra `embeddings_disabled` una sola vez y `GET /health` sigue respondiendo 200

#### Scenario: Proveedor caído
- **GIVEN** un embedder simulado que lanza `openai.APIConnectionError`
- **WHEN** se ingesta un presupuesto válido
- **THEN** responde 500 con `{"detail": {"reason": "embedding_failed", "message": "Embedding generation failed."}}`, y se registra `embedding_ingest_failed` con el tipo de error y sin el mensaje del SDK

#### Scenario: Límite de peticiones persistente
- **GIVEN** un embedder simulado que siempre lanza `RateLimitError` y esperas simuladas
- **WHEN** se ingesta un presupuesto válido
- **THEN** responde 500 con `reason = "embedding_failed"`

### Requirement: CLI de similitud
El sistema SHALL ofrecer la CLI `python -m app.embedding_pipeline.compare --text-a <texto> --text-b <texto>`, y `scripts/compare.py` con los mismos argumentos, que delega en ella. La CLI:

- embebe los dos textos con `OpenAIEmbedder.embed_one`;
- imprime los dos textos y la línea `Cosine similarity: <valor con 4 decimales>`;
- termina con código 0.

Si falta un argumento, MUST imprimir el uso y terminar con un código distinto de 0. Sin `OPENAI_API_KEY`, o con una configuración inválida, MUST imprimir un error claro que nombre la variable, sin traza, y terminar con código distinto de 0, sin llamar a la API.

#### Scenario: Comparación con embedder simulado
- **GIVEN** un embedder simulado que devuelve `[1, 0]` para el texto A y `[1, 1]` para el B
- **WHEN** se ejecuta la CLI con `--text-a A --text-b B`
- **THEN** imprime `Cosine similarity: 0.7071` y termina con código 0

#### Scenario: Argumento ausente
- **WHEN** se ejecuta la CLI solo con `--text-a`
- **THEN** imprime el uso y termina con código distinto de 0

#### Scenario: Sin API key
- **GIVEN** un entorno sin `OPENAI_API_KEY`
- **WHEN** se ejecuta la CLI con los dos textos
- **THEN** imprime un error que menciona `OPENAI_API_KEY` y termina con código distinto de 0

### Requirement: Sanity check documentado
El repositorio SHALL incluir `app/embedding_pipeline/SANITY_CHECK.md` con los resultados **reales** de la CLI para las tres parejas del enunciado. Debe incluir:

- el texto de cada pareja, su similitud coseno con 4 decimales y la expectativa:
  - **A, cercanos**: "OAuth 2.0 authentication backend with JWT tokens for fintech mobile app" frente a "Authorization service using JSON Web Tokens for a banking application"; se espera más de 0,6.
  - **B, sin relación**: el mismo primer texto frente a "Database migration from MySQL to PostgreSQL with zero downtime"; se espera menos de 0,4.
  - **C, genéricos**: "Backend services" frente a "API development"; sin expectativa fija.
- un comentario de 3 a 5 líneas sobre si los valores encajan con la intuición;
- el modelo y la fecha de la ejecución.

Generar los valores requiere llamadas reales a OpenAI, que MUST ejecutarse solo con la aprobación explícita del usuario y nunca en CI.

#### Scenario: Fichero completo
- **WHEN** se lee `app/embedding_pipeline/SANITY_CHECK.md`
- **THEN** contiene las tres parejas con un valor numérico cada una, la expectativa de A y de B, el modelo `text-embedding-3-small` y un comentario

