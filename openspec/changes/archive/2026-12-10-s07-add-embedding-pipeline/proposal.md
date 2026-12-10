## Why

El ejercicio de la **sesión 07** da el primer paso hacia la búsqueda semántica: convertir los presupuestos en JSON en vectores. Hoy el servicio no tiene embeddings ni chunking. La sesión en directo parte de este pipeline mínimo para comparar otras estrategias de chunking, y la sesión 08 lo persistirá en pgvector.

Enunciado de referencia: `AIEngineer-notas/07_Embeddings/00_ejercicio-pipeline-embeddings-chunking.md` (y `grabacion-y-material-sesion-7.md`, `03_estrategias-chunking.md`).

## What Changes

- **Módulo nuevo `app/embedding_pipeline/`**:
  - **Modelos Pydantic v2** del presupuesto con componentes (`Budget`, `BudgetComponent`), del chunk (`Chunk`, `EmbeddedChunk`) y del contrato de ingesta (`IngestRequest`, `IngestResponse` con `stats`).
  - **Chunker estructural** (`JSONStructuralChunker`):
    - un componente es un chunk;
    - el texto antepone la cabecera de contexto del presupuesto padre (*contextual chunk header*);
    - cada chunk lleva metadatos filtrables y `chunk_id = {budget_id}::{component_id}`;
    - `token_count` se calcula con tiktoken;
    - sin solapamiento ni troceo por tamaño.
  - **Embedder** (`OpenAIEmbedder`):
    - usa `text-embedding-3-small` a 1536 dimensiones;
    - llama en lotes de 100 con el **cliente de OpenAI directamente**;
    - ante `RateLimitError` reintenta 3 veces (1, 2 y 4 s);
    - registra un log por lote y estima el coste con una constante de 0,02 $ por millón de tokens.
  - **Similitud coseno** calculada a mano con la stdlib.
- **Endpoint `POST /api/v1/embeddings/ingest`**: trocea, embebe y devuelve los chunks con sus vectores y las estadísticas. Los vectores **no se persisten**. Responde:
  - 200 si todo va bien;
  - 422 si la validación falla o si un chunk supera los 8191 tokens del modelo (`chunk_too_long`), en ambos casos antes de llamar a la API;
  - 503 sin `OPENAI_API_KEY`;
  - 500 con mensaje genérico si falla la API de embeddings.
- **Tokenizador sin red**: `cl100k_base` se lee de la copia que trae el paquete de LiteLLM, sin importarlo. Hoy tiktoken la descargaría en el primer uso.
- **CLI `scripts/compare.py --text-a … --text-b …`** que imprime la similitud coseno. Dentro del contenedor se ejecuta como módulo de `app`.
- **`app/embedding_pipeline/SANITY_CHECK.md`** con las tres parejas del enunciado (cercana, no relacionada y genérica), sus valores reales y un comentario.
- **Datos**: `data/budgets_sample.json` (15 presupuestos, 52 componentes). Se copia de la rama oficial `session_07`: solo el fichero de datos, no la solución.
- **Dependencias**: se declaran explícitas `openai` y `tiktoken`, que hoy llegan de forma transitiva por LiteLLM. Sin numpy ni scikit-learn.
- **Excepción a la regla de proveedores**: los embeddings usan el SDK de OpenAI fuera de `app/services`. El chat, Instructor y la moderación siguen con LiteLLM. Se actualizan la spec `llm-provider`, el test de estructura y `CLAUDE.md`.
- **`CLAUDE.md`**:
  - se corrige la ruta de las notas del curso (`/Users/javiaranega/claude/AIEngineer-notas/`);
  - se añaden la fila de S07, `app/embedding_pipeline/` al árbol de arquitectura y a las rutas de `ai-engineer`, y la excepción del SDK.
- **Harness y contexto de OpenSpec**:
  - `.claude/agents/ai-engineer.md` incluye `app/embedding_pipeline/` entre sus rutas;
  - en `openspec/config.yaml` se corrigen la ruta de las notas y la línea desfasada del stack (los SDK seleccionables con `LLM_PROVIDER`).
- **README**: se documenta cómo llamar al endpoint y cómo ejecutar `compare.py` dentro y fuera de Docker.
- **Tests** con un cliente de OpenAI simulado: chunker, coseno, lotes, reintentos, endpoint y CLI. Nunca se llama a la API real.

## Capabilities

### New Capabilities
- `embedding-pipeline`: chunking estructural de presupuestos JSON, generación de embeddings con OpenAI, endpoint de ingesta en memoria, CLI de similitud coseno y *sanity check*.

### Modified Capabilities
- `llm-provider`: la regla «ningún módulo fuera de `app/services` importa los SDK de los proveedores» admite una excepción: el embedder de `app/embedding_pipeline/` usa el SDK de OpenAI para los embeddings, sin LiteLLM ni fallback.
- `ci-pipeline`: estructura, reglas de imports y cobertura del pipeline de embeddings, con el tokenizador cargado sin red en los tests.

## Impact

- **Código nuevo**:
  - `app/embedding_pipeline/{__init__,schemas,chunker,embedder,similarity,service,compare}.py` y `SANITY_CHECK.md` (ai-engineer);
  - `app/routers/embeddings.py` y su registro en `app/main.py` (backend-engineer);
  - `scripts/compare.py` y `data/budgets_sample.json` (ai-engineer);
  - `tests/embedding_pipeline/` (qa-engineer).
- **Código modificado**:
  - `pyproject.toml` y `uv.lock` (`openai`, `tiktoken`);
  - `tests/test_structure.py` (excepción del SDK y ficheros nuevos) y `tests/conftest.py` (limpieza de la dependencia del pipeline);
  - `README.md`, `CLAUDE.md`, `.claude/agents/ai-engineer.md` y `openspec/config.yaml`.
- **API**: ruta nueva `POST /api/v1/embeddings/ingest`. Las rutas existentes no cambian.
- **Imagen Docker**: no cambia. `app/` y `data/` ya entran en la imagen, y `scripts/` sigue fuera.
- **Coste**: el *sanity check* y la prueba manual del endpoint con el sample hacen llamadas reales a OpenAI, de menos de 0,001 $ en total. Se ejecutan solo con aprobación explícita del usuario.

## Desviaciones respecto al enunciado

| Enunciado | Este change | Motivo |
|---|---|---|
| `POST /embeddings/ingest` | `POST /api/v1/embeddings/ingest` | Todas las rutas de negocio del proyecto cuelgan de `/api/v1` (decisión del usuario). |
| `embedding_pipeline/router.py` | `app/routers/embeddings.py` | Los routers del proyecto viven en `app/routers/` (decisión del usuario). La orquestación va en un servicio, no en el router. |
| `docker compose exec servicio_ia python scripts/compare.py` | `docker compose exec api python -m app.embedding_pipeline.compare` | `scripts/` está fuera de la imagen por spec (`container-runtime`). `scripts/compare.py` delega en el módulo. |
| Tests no requeridos | Tests con cliente simulado | Convención del proyecto (decisión del usuario). |
| Rama `session-07/pre-exercise` | Rama `session-07` | Una rama por sesión (decisión del usuario). |
| Sin respuesta sin API key | 503 si falta `OPENAI_API_KEY` | La API arranca sin key, como la moderación, y el endpoint lo indica en vez de dar un 500. |

## Fuera de alcance

- Otras estrategias de chunking (recursive, semantic, hierarchical, late chunking, contextual retrieval), que se ven en directo.
- Comparar modelos de embeddings y reducir dimensiones (Matryoshka), también en directo.
- Enriquecer los chunks con contexto generado por un LLM.
- Persistencia en una base de datos vectorial y búsqueda (S08, PostgreSQL + pgvector).
- Métricas formales de recuperación (recall@k, NDCG).
- Conectar este pipeline con la ingesta de S06 (`app/ingestion/`) o con la seudonimización.
- Cambios en la UI de Streamlit.
- Límites de tamaño por petición y caché de embeddings.
