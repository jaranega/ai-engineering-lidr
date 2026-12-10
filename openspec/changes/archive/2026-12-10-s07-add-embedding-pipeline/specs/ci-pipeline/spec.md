## ADDED Requirements

### Requirement: Estructura y cobertura del pipeline de embeddings
El test de estructura SHALL exigir:

- `app/embedding_pipeline/{__init__,schemas,chunker,embedder,similarity,service,compare}.py` y `app/embedding_pipeline/SANITY_CHECK.md`;
- `app/routers/embeddings.py`, `scripts/compare.py` y `data/budgets_sample.json`.

El test MUST comprobar también:
- que, de `app/embedding_pipeline/`, solo `embedder.py` importa `openai`, y que ningún módulo del paquete importa `litellm`, `instructor`, `anthropic`, `app.services`, `app.ingestion`, `numpy` ni `scikit-learn` (`sklearn`);
- que `app/routers/embeddings.py` no importa `openai`;
- que ningún módulo que carga la API importa `numpy` ni `sklearn`.

La suite MUST cubrir:
- los modelos (sample válido, sector, complejidad, identificadores con patrón, repetidos y campos desconocidos);
- el chunker (un chunk por componente, cabecera, metadatos, recuento de tokens y presupuesto sin componentes);
- el embedder con un cliente de OpenAI simulado (lotes, orden, reintentos con esperas simuladas, reintentos agotados, error sin reintento y lista vacía);
- la similitud coseno;
- el endpoint (200, 422, `chunk_too_long`, 503 y 500);
- la CLI;
- los eventos sin textos, vectores, key ni mensajes del SDK.

Todo ello MUST ejecutarse sin API keys reales y sin red. El tokenizador `cl100k_base` de tiktoken MUST cargarse desde una copia local, nunca descargarse.

#### Scenario: Falta un módulo del pipeline
- **WHEN** se elimina `app/embedding_pipeline/chunker.py`
- **THEN** el test de estructura falla indicando el fichero ausente

#### Scenario: SDK fuera del embedder
- **WHEN** `app/embedding_pipeline/service.py` o `app/routers/embeddings.py` importa `openai`
- **THEN** el test de estructura falla

#### Scenario: Tokenizador sin red
- **GIVEN** los sockets bloqueados por la suite
- **WHEN** se cuenta los tokens de un chunk en un proceso donde aún no se ha cargado el tokenizador
- **THEN** el recuento funciona sin intentar ninguna conexión
