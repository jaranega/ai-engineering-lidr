## 1. Dependencias y datos

- [x] 1.1 (backend-engineer) Declarar `openai>=2.54` y `tiktoken>=0.14` en `pyproject.toml` con `uv add` y comprobar que `uv.lock` solo cambia en las dependencias directas, sin cambiar versiones (D1)
- [x] 1.2 (ai-engineer) Copiar `data/budgets_sample.json` tal cual de `origin/session_07:estimator/data/budgets_sample.json` del repo oficial clonado en `/Users/javiaranega/claude/AIEngineer-LIDR-Project/ai-engineering` (solo el fichero de datos) (D1)
- [x] 1.3 Verificación: `uv sync`, y el JSON tiene 15 presupuestos y 52 componentes

## 2. Núcleo del pipeline (ai-engineer, `app/embedding_pipeline/`)

- [x] 2.1 `__init__.py` (solo docstring) y `schemas.py`: `ClientMetadata`, `BudgetComponent`, `Budget`, `Chunk`, `EmbeddedChunk`, `IngestRequest`, `IngestStats` e `IngestResponse`, con `extra="forbid"` en los modelos de entrada. Validaciones: patrón de ids, `component_id` y `budget_id` únicos, `budgets` con al menos 1 elemento. Constantes `EMBEDDING_MODEL`, `EMBEDDING_DIM` y `MAX_INPUT_TOKENS` (D3)
- [x] 2.2 `chunker.py`: `get_token_encoding()` sin red, que fija `TIKTOKEN_CACHE_DIR` con `setdefault` hacia la copia de LiteLLM, localizada con `find_spec` y sin importarlo, y `JSONStructuralChunker.chunk()` con el formato exacto de texto y metadatos (D4, D5)
- [x] 2.3 `embedder.py`, el único import de `openai`. Contiene:
  - el `Protocol` `Embedder` y `OpenAIEmbedder` con `embed_one` y `embed_many`;
  - lotes de 100 ordenados por `index`;
  - reintentos ante `RateLimitError` con esperas de 1, 2 y 4 s y `sleep` inyectable;
  - el log `embedding_batch_done` y `embedding_rate_limited`;
  - `build_embedder` con `timeout` y `max_retries=0`, y `EmbeddingsUnavailableError`;
  - `PROVIDER_ERRORS` y `estimated_cost_usd` (D6)
- [x] 2.4 `similarity.py`: `cosine_similarity` con `math.fsum` y `math.sqrt`, que lanza `ValueError` si las longitudes difieren, el vector está vacío o la norma es cero (D8)
- [x] 2.5 `service.py`: `EmbeddingPipeline.ingest` en este orden: 503, troceo, `chunk_too_long`, embeber y `stats`. Contiene además:
  - `ChunkTooLongError` y `EmbeddingFailedError`, que traduce los errores del SDK con `from None` y registra `embedding_ingest_failed` con el tipo de error y el `status_code`;
  - `get_embedding_pipeline()` con `lru_cache`, que registra `embeddings_disabled` una vez si falta la key (D7)
- [x] 2.6 `compare.py`: `main(argv, *, embedder=None) -> int` con argparse. Imprime los dos textos y `Cosine similarity: x.xxxx`. Códigos de salida: 2 para error de configuración o falta de key (nombrando la variable, sin traza) y 1 para error del proveedor. Logs a stderr. Añadir `scripts/compare.py` como envoltorio fino (D9)
- [x] 2.7 Verificación: `uv run ruff check . && uv run ruff format --check .` y, con un embedder falso en el REPL, el sample produce 52 chunks

## 3. API (backend-engineer)

- [x] 3.1 `app/routers/embeddings.py`: `POST /embeddings/ingest` (tag `embeddings`) que solo mapea errores: `ChunkTooLongError` a 422, `EmbeddingsUnavailableError` a 503 y `EmbeddingFailedError` a 500 con el cuerpo genérico de la spec. Sin importar `openai` (D7)
- [x] 3.2 Registrar el router en `app/main.py` con el prefijo `/api/v1`. El pipeline no se construye en el *lifespan*
- [x] 3.3 Verificación: la ruta aparece en `/openapi.json` y la API arranca sin `OPENAI_API_KEY` cuando el primario es de Anthropic

## 4. Tests (qa-engineer, nunca la API real)

- [x] 4.1 `tests/test_structure.py`:
  - ficheros obligatorios del delta de `ci-pipeline`;
  - excepción `{"app/embedding_pipeline/embedder.py": {"openai"}}` en los dos tests de imports;
  - test nuevo de imports de `app/embedding_pipeline`;
  - `app/embedding_pipeline` en `API_LOADED_PACKAGES`;
  - prohibición de numpy y sklearn en el pipeline y en los módulos que carga la API (D13)
- [x] 4.2 `tests/conftest.py`: `get_embedding_pipeline.cache_clear()` en la limpieza de cachés (`get_token_encoding` no se limpia)
- [x] 4.3 `tests/embedding_pipeline/test_schemas.py`: sample válido, sector, complejidad, componente repetido, campo desconocido, ids con `::`, espacios o vacíos, y `budget_id` repetido en la petición
- [x] 4.4 `tests/embedding_pipeline/test_chunker.py`: 52 chunks en orden, cabecera exacta y sin `FintechCorp`, metadatos exactos, `token_count` igual a `cl100k_base`, presupuesto sin componentes y tokenizador cargado con los sockets bloqueados
- [x] 4.5 `tests/embedding_pipeline/test_embedder.py` con un cliente falso y errores reales del SDK construidos con `httpx`: lotes de 100/100/50 sin `dimensions`, orden, dos reintentos con esperas de 1 y 2 s, reintentos agotados (4 intentos y esperas de 1, 2 y 4 s), `AuthenticationError` sin reintento, lista vacía y coste
- [x] 4.6 `tests/embedding_pipeline/test_similarity.py`: vectores iguales, ortogonales y opuestos, y `ValueError`
- [x] 4.7 `tests/embedding_pipeline/test_embedding_ingest_api.py` (no `test_api.py`: chocaría con `tests/test_api.py`, porque las carpetas de tests no tienen `__init__.py`):
  - 200 con el sample (52 chunks de 1536 dimensiones y `stats` exactas);
  - presupuesto sin componentes sin llamar a la API;
  - 422 de validación;
  - 422 `chunk_too_long` sin llamar a la API;
  - 503 con primario de Anthropic y `embeddings_disabled` registrado una vez, con `/health` en 200, y 503 antes que `chunk_too_long`;
  - 500 genérico por `APIConnectionError` y por `RateLimitError` persistente
- [x] 4.8 `tests/embedding_pipeline/test_compare.py`: salida `Cosine similarity: 0.7071` con un embedder falso, argumento ausente, sin key y error del proveedor
- [x] 4.9 Test de logs: con marcadores secretos en los textos y en el mensaje del error simulado, ningún evento del pipeline los contiene
- [x] 4.10 Verificación: `uv run pytest` en verde y sin red, y `ruff` limpio

## 5. Documentación y harness

- [x] 5.1 (ai-engineer) README: sección S07 con la llamada al endpoint (sample, `curl` y `/docs`), la CLI dentro (`docker compose exec api python -m app.embedding_pipeline.compare …`) y fuera (`uv run python scripts/compare.py …`) de Docker, y las desviaciones respecto al enunciado
- [x] 5.2 (orquestador) `CLAUDE.md`:
  - ruta de las notas y fila de S07;
  - `embedding_pipeline/` en el árbol de arquitectura y en la fila de `ai-engineer`;
  - excepción del SDK de OpenAI para los embeddings junto a la de la moderación
- [x] 5.3 (orquestador) `.claude/agents/ai-engineer.md`: añadir `app/embedding_pipeline/`, `data/budgets_sample.json` y su regla de imports
- [x] 5.4 (orquestador) `openspec/config.yaml`: ruta de las notas y línea del stack (LiteLLM con primario y respaldo, Instructor, excepción de los embeddings)
- [x] 5.5 Verificación: `openspec validate --all --strict` en verde

## 6. Sanity check con llamadas reales (requiere aprobación explícita del usuario)

- [x] 6.1 Pedir aprobación al usuario para las llamadas reales a OpenAI: 3 parejas con la CLI y una ingesta del sample, de menos de 0,001 $ en total
- [x] 6.2 (ai-engineer) Ejecutar la CLI con las parejas A, B y C y escribir `app/embedding_pipeline/SANITY_CHECK.md` con los valores con 4 decimales, las expectativas, el modelo, la fecha y un comentario de 3 a 5 líneas
- [x] 6.3 Prueba manual de `POST /api/v1/embeddings/ingest` con el sample (52 chunks de 1536 dimensiones) y anotar `total_tokens` y `estimated_cost_usd` en el README o en el sanity check
- [x] 6.4 Verificación final: `uv run pytest`, `ruff check`, `ruff format --check` y `openspec validate --all --strict` en verde
