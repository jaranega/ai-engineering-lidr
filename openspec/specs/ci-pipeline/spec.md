# ci-pipeline Specification

## Purpose
Validar automáticamente, en cada push y pull request, la estructura del proyecto, la calidad del código, el comportamiento del servicio (sin llamadas reales a LLMs) y la coherencia de las specs.
## Requirements
### Requirement: Pipeline de integración continua
El repositorio SHALL incluir un workflow de GitHub Actions que se ejecute en cada push y pull request con dos jobs en paralelo:
- `checks`, en este orden: instalación con `uv sync --locked`, `ruff check`, `ruff format --check`, `pytest` y `openspec validate --all --strict`;
- `docker`: `docker build .` (sin publicar la imagen) y `docker compose config --quiet` (con un `.env` vacío creado en el propio job).

Si cualquier paso falla, el workflow MUST fallar.

#### Scenario: Cambio correcto
- **WHEN** se hace push de código que cumple lint, formato, tests y specs, y cuya imagen se construye
- **THEN** el workflow termina en verde

#### Scenario: Test roto
- **WHEN** un test falla
- **THEN** el workflow termina en rojo e indica el paso de pytest

#### Scenario: Imagen rota
- **WHEN** el `Dockerfile` no se puede construir (p. ej. `uv.lock` desincronizado o un fichero necesario fuera del contexto de build)
- **THEN** el job `docker` termina en rojo

### Requirement: Tests sin coste ni red
La suite de tests MUST ejecutarse sin API keys reales, sin servidor Redis, sin servidor HTTP real y sin ninguna llamada de red (ni a proveedores LLM ni a recursos que LiteLLM pueda descargar, como su mapa de precios), sustituyendo el proveedor por un doble de prueba mediante la inyección de dependencias de FastAPI en la API, la llamada de LiteLLM por un doble en los tests del proveedor, Redis por `fakeredis`, y el cliente HTTP de la app Streamlit por un `httpx.Client` con transporte simulado (`httpx.MockTransport` o el transporte ASGI de la propia app).

#### Scenario: Ejecución en CI
- **GIVEN** un entorno sin API keys reales ni Redis
- **WHEN** se ejecuta `uv run pytest`
- **THEN** todos los tests pasan y no se realiza ninguna llamada de red

#### Scenario: Mapa de precios de LiteLLM local
- **WHEN** se importa la aplicación
- **THEN** LiteLLM carga su mapa de modelos desde la copia local incluida en el paquete, sin descargarlo

#### Scenario: Streamlit sin API real
- **WHEN** se ejecutan los tests de la app Streamlit
- **THEN** todas sus peticiones HTTP las atiende el transporte simulado

### Requirement: Validación de la estructura del proyecto
La suite SHALL incluir un test que verifique la existencia de la estructura del enunciado:

- **Aplicación:**
  - `app/__init__.py`, `app/main.py` y `app/config.py`;
  - `app/routers/{__init__,estimations,sessions}.py`;
  - `app/services/{__init__,llm_service,session_service,memory,critic,boss}.py`;
  - `app/context/{__init__,examples}.py`;
  - `app/sessions/{__init__,models,store,metadata,tier}.py` y `app/sessions/compression/{__init__,anchors,policy}.py`;
  - `app/attachments/{__init__,extractor}.py`.
- **Prompts:**
  - `app/prompts/loader.py`;
  - `app/prompts/estimation/v3/{system,user,examples}.j2`;
  - `app/prompts/estimation/v4/{system,user,examples,project_metadata}.j2`;
  - `app/prompts/estimation/v5/{system,user,examples,project_metadata,conversation_summary,audience}.j2`;
  - `app/prompts/estimation/v6/{system,user,examples,project_metadata,conversation_summary,audience}.j2`;
  - `app/prompts/conversation_summary/v1/{system,user}.j2`, `app/prompts/anchor_classifier/v1/{system,user}.j2` y `app/prompts/critic/v1/{system,user}.j2`.
- **Evals:** `evals/{__init__,dataset,metrics,run}.py` y `evals/golden_dataset.json`.
- **Raíz:** `streamlit_app.py`, `.env.example`, `.gitignore`, `pyproject.toml`, `README.md`, `Dockerfile`, `.dockerignore` y `docker-compose.yml`.

El test MUST comprobar también:
- que `app/sessions` (incluidos `compression/` y `tier.py`) y `app/attachments` no importan `app.services`, `app.prompts`, LiteLLM ni Instructor;
- que ningún módulo de `app/` importa `evals`;
- que `app/services/boss.py` no importa LiteLLM ni Instructor.

#### Scenario: Falta un fichero obligatorio
- **WHEN** se elimina `app/context/examples.py`
- **THEN** el test de estructura falla indicando el fichero ausente

#### Scenario: Falta la app Streamlit
- **WHEN** se elimina `streamlit_app.py`
- **THEN** el test de estructura falla indicando el fichero ausente

#### Scenario: Falta un fichero de Docker
- **WHEN** se elimina `docker-compose.yml`
- **THEN** el test de estructura falla indicando el fichero ausente

#### Scenario: Falta un template
- **WHEN** se elimina `app/prompts/estimation/v6/user.j2` o `app/prompts/critic/v1/system.j2`
- **THEN** el test de estructura falla indicando el fichero ausente

#### Scenario: Falta el golden dataset
- **WHEN** se elimina `evals/golden_dataset.json`
- **THEN** el test de estructura falla indicando el fichero ausente

#### Scenario: Capas sin dependencias del LLM
- **WHEN** un módulo de `app/sessions` (incluido `app/sessions/compression`) o `app/attachments` importa `app.services`, `app.prompts` o LiteLLM
- **THEN** el test de estructura falla

#### Scenario: La aplicación no depende de los evals
- **WHEN** un módulo de `app/` importa `evals`
- **THEN** el test de estructura falla

### Requirement: Tests de comportamiento del servicio
La suite SHALL cubrir, como mínimo: `GET /health` (200, también con Redis caído), `POST /api/v1/estimate` correcto con el proveedor simulado (incluidos `result` y el texto renderizado), el 422 por `description` fuera de límites, enums inválidos o `prompt_version` retirada o desconocida, el 400 de cada guardrail sin llamar al LLM, el 502 por fallo del proveedor o salida estructurada inválida o cortada, los templates de prompt (los tres tests del enunciado de S04 sobre `v3` en `tests/prompts/test_estimation_v3.py`: descripción dentro de `<project_description>`, bloque del formato tabla por fases (el que pide mostrar la `confidence_pct` de cada fase) presente con `phases_table` y ausente con `narrative`, porque `confidence_pct` es un campo del schema y aparece en todos los formatos, e instrucción de supuestos por fase presente con `detailed` y ausente con `summary`; además el loader, los ejemplos como JSON válido y `reference_projects`), el schema estructurado (normalización, coherencia, requisitos por formato y nivel), el cálculo de importes y totales, el filtro de fuera de alcance, el render por formato, nivel e idioma con los ejemplos evaluados con `score = 1.0`, los guardrails de entrada (positivos en español y en inglés, corpus de negativos con las muestras, IBAN con checksum, moderación simulada y fail-open), la generación estructurada con un Router simulado (reintento por validación con tokens sumados, reintentos agotados, salida cortada, error de transporte sin reintento de Instructor, llaves en la descripción sin modificar), la evaluación por formato, el proveedor LiteLLM (generación, streaming, truncado, fallback, errores) con LiteLLM simulado, la caché (acierto, fallo, qué no se guarda, streaming, estructurada con revalidación, Redis caído) con `fakeredis`, los eventos de log y la ausencia de datos sensibles en ellos, y la app Streamlit ejecutada sin navegador (`streamlit.testing.v1.AppTest`) con la API simulada por httpx: envío del formulario con el JSON tipado, validación en cliente, resultado con métricas y validación, aviso de fuera de alcance, 400 por motivo, estado HTTP de error, API no disponible y que la app no importa `app`. Los tests de templates, schema, render y guardrails MUST ejecutarse sin LLM ni red.

#### Scenario: Cobertura mínima
- **WHEN** se ejecuta `uv run pytest`
- **THEN** existen y pasan tests para cada uno de los casos listados

#### Scenario: Tests de template rápidos
- **WHEN** se ejecuta `uv run pytest tests/prompts tests/estimation tests/guardrails`
- **THEN** los tests pasan sin proveedor LLM, sin Redis y sin red

### Requirement: Tests de integración de sesiones
La suite SHALL incluir en `tests/test_sessions_api.py` los tests de integración de sesiones, asíncronos con `httpx.AsyncClient` sobre `httpx.ASGITransport(app=app)` y el plugin de pytest de `anyio` (backend `asyncio`, sin `pytest-asyncio`), con `get_settings`, el proveedor, el moderador, el almacén de sesiones y `get_memory_compression` sustituidos por dobles mediante la inyección de dependencias (un almacén nuevo por test, porque `ASGITransport` no ejecuta el *lifespan*; un compresor determinista con el detector heurístico y un resumen `"S:"` seguido de los números de turno, para que el proveedor simulado solo reciba las llamadas de estimación) y un proveedor simulado que admite una lista de respuestas o una función `(system, messages) -> respuesta`:
1. **Metadata en dos turnos**: tras el turno 1 (título "Clinic booking platform", equipo de 3 personas, `["Twilio"]`) y el turno 2 (equipo de 4, `["Stripe", "twilio"]`), el `project_metadata` de cada respuesta y del `GET` refleja los cambios (`assumed_team_size` 3 → 4, `mentioned_technologies = ["Twilio", "Stripe"]`, `turn_count = 2`), la segunda llamada al proveedor recibe 3 mensajes (`user`, `assistant` con el Markdown del turno 1, `user`) y su system contiene `project_name: Clinic booking platform` dentro de `<project_metadata>`, mientras que el system de la primera tiene el bloque vacío.
2. **PDF que cambia la estimación**: un PDF generado en el test con un marcador que solo está en él hace que el proveedor simulado añada una fila más, de modo que `result.total_hours` con el PDF es mayor que sin él; el texto del PDF aparece entre `--- attachment: spec.pdf ---` y `</attachments>` en el mensaje enviado, y en el turno siguiente el mensaje `user` guardado lleva `[…]` y no el marcador.
3. **Ocho turnos y ventana**: con `MAX_CONVERSATION_TURNS = 6` y turnos sin anclas, la llamada `k` al proveedor recibe `2 × min(k − 1, 6) + 1` mensajes, nunca más de 13; tras el turno 8, el marcador del turno 1 no aparece en ningún mensaje enviado, el system de la llamada 8 contiene `<conversation_summary>`, y el `GET` devuelve `turn_count = 8`, `history_turns = 6`, `anchors_count = 0` y `summary_chars` mayor que 0.
4. **Nueve turnos con un ancla**: con el turno 2 "Hemos firmado un NDA y el presupuesto está cerrado en 40 000 €" y un proveedor simulado que devuelve desde ese turno `explicit_constraints` con el NDA, la llamada 9 recibe `2 × (1 + 6) + 1` mensajes cuyo primer par es el turno 2 literal, su system contiene `<conversation_summary>` y `<audience>`, el `GET` devuelve `anchors_count = 1`, y los turnos 2 a 9 responden `tier = "executive"` y `tier_rule = "nda_detected"`.

#### Scenario: Integración de sesiones
- **WHEN** se ejecuta `uv run pytest tests/test_sessions_api.py`
- **THEN** los cuatro tests pasan sin red, sin keys reales y sin Redis

### Requirement: Cobertura de sesiones y adjuntos
La suite SHALL cubrir, sin LLM ni red: `ConversationHistory` (ventana, pares alternos, sin system, `Turn.number` tras el recorte, `max_turns` inválido); `SessionStore` (creación, 404, LRU, `SessionBusyError` y lock liberado tras un error, creación concurrente sin superar el tope); `update_project_metadata` (reglas de cada campo, fuera de alcance, deduplicación por `casefold`, tope de 30); el normalizador y la posición de `technologies`; el test dorado de `v3` y el render de `v4` (bloque vacío en el primer turno, solo campos con valor, orden de secciones, prefijo estable, adjuntos antes de `<transcript>`, `history_user` con `[…]`, idioma heredado de la sesión, carpetas iguales a `PUBLISHED_PROMPT_VERSIONS`); el extractor (cada `reason`, *magic bytes* frente a extensión, límite total de caracteres entre ficheros, tablas DOCX, nombre saneado, lectura acotada); `mask_pii` (cada tipo, IBAN inválido, idempotencia, corpus de negativos); el servicio de sesión (orden de los guardrails, enmascarado antes del proveedor, una sola moderación, turnos fallidos sin rastro, fuera de alcance sin metadata); la API de sesiones (201, 404, 409, 413, 415, 422 con su forma y sin nombre de fichero, 400 con `field` e `index`, OpenAPI); los eventos de log sin contenido; y la interfaz Streamlit conversacional (sesión al cargar, recreación tras un 404, envío multipart con adjuntos, historial de turnos, panel de memoria, "Nueva conversación" y errores por `reason`). Los PDF y DOCX de prueba MUST generarse en los propios tests (PDF mínimo escrito a mano y validado con pypdf; DOCX con python-docx), sin ficheros binarios descargados.

#### Scenario: Cobertura de sesiones
- **WHEN** se ejecuta `uv run pytest`
- **THEN** existen y pasan tests para cada uno de los casos listados

#### Scenario: Fixture de PDF válido
- **WHEN** se extrae con pypdf un PDF generado por el fixture con dos líneas
- **THEN** el texto extraído contiene las dos líneas

### Requirement: Cobertura de la compresión de la memoria y del tier
La suite SHALL cubrir, sin LLM ni red: el detector de anclas (un positivo en español y otro en inglés por regla, varias reglas a la vez y su orden, mayúsculas de las siglas, el corpus de negativos y las muestras de `samples/`); el modo LLM del detector con un proveedor simulado (positivo heurístico sin llamada, positivo del LLM, fallo con vuelta al heurístico); `ConversationHistory` (`take_evicted`, anclas antes de la ventana, alternancia, `max_anchors` inválido, y los tests de S05 sin cambios); la política de compresión con `detect` y `summarize` locales (nada expulsado, ancla, no ancla con el resumen previo, tope y degradación, `max_anchors = 0`, fallo con backlog, reintento, backlog lleno) y la invariante de conservación con un test de propiedad sobre secuencias aleatorias con semilla fija, sin dependencias nuevas; el resumidor (prompt con y sin resumen previo, idioma, solo los mensajes del cliente, `[…]`, normalizador, `COMPRESSION_MODEL` como override, error propagado); el tier (cada regla en español y en inglés, precedencia, override, también `default`, NDA solo en `explicit_constraints`, umbral de términos técnicos, tamaños de equipo, negativos, las muestras de `samples/` y `prompt_version` con `v4`); las reglas nuevas del metadata (acumulación y tope de restricciones, olvido por `casefold` sin subcadenas, readopción, descarte y adopción en el mismo turno, fuera de alcance); el schema (normalizadores de los dos campos nuevos y orden de las propiedades); los prompts (dorado de `v4` capturado antes de tocar el código, dorado de `v3`, `v5` con y sin resumen y tier, orden de los bloques, prefijo estable, texto por tier, líneas nuevas del metadata solo con valor, ejemplos con los campos nuevos solo en `v5`, carpetas de los prompts de memoria); la regla `prompt_tag` con las etiquetas nuevas; el servicio de sesiones con un compresor falso (compresión tras el turno y dentro del lock, fallos de `summarize` y `detect` con 200, sin compresión tras un turno fallido, `last_tier` solo con éxito, tier en el render); la API (`tier` explícito, 422 con `v4` y con un valor inválido, campos nuevos del `GET`, OpenAPI); los eventos de log con marcadores secretos; y la interfaz Streamlit (paridad de `TIERS` y `TIER_RULE_LABELS` con `Tier` y `TierRule`, `tier` enviado solo fuera de "Automático", selector deshabilitado con `v4`, panel con restricciones, descartes, anclas, resumen y audiencia).

#### Scenario: Cobertura de memoria y tier
- **WHEN** se ejecuta `uv run pytest`
- **THEN** existen y pasan tests para cada uno de los casos listados, sin red ni keys reales

#### Scenario: Suites puras rápidas
- **WHEN** se ejecuta `uv run pytest tests/sessions tests/prompts tests/estimation tests/guardrails`
- **THEN** los tests pasan sin proveedor LLM, sin Redis y sin red

### Requirement: Cobertura del Actor-Critic-Boss y de los evals
La suite SHALL cubrir, sin red ni coste:
- **El Boss:** todas las ramas de `run_review`: aceptación, reintento, rechazo, presupuesto agotado, fuera de alcance, Critic caído, fallo del Actor en el reintento y una sola iteración.
- **La síntesis:** avisos en los dos idiomas, suelo de confianza y tope de supuestos.
- **Los validadores** de `CriticFeedback`.
- **El render:** el de `v6` con y sin feedback y su igualdad con `v5`; el golden de `v5`; el prompt del Critic.
- **El turno con `review=true`** por HTTP con un proveedor simulado: traza, métricas sumadas, historial guardado una vez, 422 con `v5` y eventos sin contenido.
- **Los guardrails** de las etiquetas nuevas.
- **La configuración nueva.**
- **La casilla y la traza de Streamlit.**
- **El dataset, las métricas y el runner de evals** con un proveedor simulado.

CI MUST ejecutar `ruff check` y `ruff format --check` también sobre `evals/`, y MUST NOT ejecutar la CLI de evals.

#### Scenario: Suite verde sin claves
- **WHEN** se ejecuta `uv run pytest` sin API keys ni red
- **THEN** pasan los tests del Actor-Critic-Boss y de los evals sin ninguna llamada externa

#### Scenario: Ruff sobre los evals
- **WHEN** CI ejecuta `ruff check .` con un error de estilo en `evals/metrics.py`
- **THEN** el job falla

### Requirement: Estructura y cobertura del stress test
El test de estructura SHALL exigir:
- `evals/stress/{__init__,scenarios,metrics,run,report}.py`;
- `evals/stress/fixtures/build_pdfs.py`;
- los entregables `evals/stress/REPORT.md` y `evals/stress/results.csv`;
- que `evals/stress/fixtures/*.pdf` esté ignorado por git.

La suite MUST cubrir, sin red ni coste:
- `turn_observed` y `last_observation`;
- el endpoint de depuración, activo e inactivo, y `DEBUG_ENDPOINTS`;
- los escenarios: 20 turnos, hechos declarados y el pivote y la contradicción en los turnos esperados;
- la generación de PDF: determinista y con tamaños de texto extraído dentro de un ±15 % del objetivo;
- las tres métricas: pasa, falla y caso límite;
- el runner, en proceso con un proveedor simulado: columnas del CSV, una fila por turno, error de depuración desactivada con código 2 y tope de coste;
- el generador del informe sobre un CSV de ejemplo.

CI MUST NOT ejecutar el runner del stress test.

#### Scenario: Falta el informe
- **WHEN** se elimina `evals/stress/REPORT.md`
- **THEN** el test de estructura falla indicando el fichero ausente

#### Scenario: Suite sin red
- **WHEN** se ejecuta `uv run pytest` sin API keys
- **THEN** pasan los tests del stress test sin llamadas externas

### Requirement: Estructura y cobertura de la ingesta
El test de estructura SHALL exigir:

- `app/ingestion/__init__.py`, `app/ingestion/{architecture,orchestrator,jobs,service}.py`;
- `app/ingestion/catalog/{__init__,models,loader,inspect}.py`;
- `app/ingestion/documents/{__init__,models}.py`;
- `app/ingestion/loaders/{__init__,filesystem}.py`;
- `app/ingestion/parsers/{__init__,protocol,registry,budget_json,transcript_txt}.py`;
- `app/ingestion/cleaning/{__init__,budget_records,schemas,policy}.py`;
- `app/ingestion/pii/{__init__,analyzer,recognizers,pseudonymizer,mapping_store}.py`;
- `app/routers/ingestion.py`, `data/catalog/catalog.yaml` y `scripts/demo_{cleaning,pii}_s06.py`.

El test MUST comprobar también:
- que ningún módulo de `app/ingestion` importa `app.services`, `app.prompts`, LiteLLM, Instructor, `openai` ni `anthropic`;
- que los módulos que carga la API (`app/main.py`, `app/routers/`, `app/schemas.py`, `app/ingestion/{__init__,orchestrator,jobs,service,architecture}.py` y los subpaquetes `catalog`, `documents`, `loaders` y `parsers`) no importan `app.ingestion.cleaning`, `app.ingestion.pii`, `pandas`, `pandera`, `presidio_analyzer`, `spacy` ni `faker`, porque la imagen Docker no los instala;
- que importar `app.main` en un proceso limpio no carga esos paquetes.

La suite MUST cubrir:
- el catálogo (modelo, reglas, carga, CLIs y arranque con catálogo válido y roto);
- la decisión de arquitectura;
- el loader;
- los parsers JSON y TXT sobre los datos semilla;
- el registro y el orquestador;
- los jobs en memoria (ciclo de vida, tope y concurrencia);
- la API de ingesta (202, 404, 400, 422, 503 y job fallido);
- los eventos sin contenido;
- la limpieza y la política sobre la semilla y sobre casos sintéticos;
- los reconocedores, la seudonimización (consistencia, sal, solapamientos, reproducibilidad y olvido) y el analizador con el modelo spaCy real, cargado una vez por sesión de tests.

Todo ello MUST ejecutarse sin API keys reales y sin red. Si una librería del grupo `data` intenta acceder a la red (por ejemplo, la lista de sufijos de dominio de `tldextract`), los tests MUST impedirlo y usar su copia local.

#### Scenario: Falta un módulo de la ingesta
- **WHEN** se elimina `app/ingestion/parsers/budget_json.py`
- **THEN** el test de estructura falla indicando el fichero ausente

#### Scenario: La API importa una dependencia pesada
- **WHEN** `app/routers/ingestion.py` importa `app.ingestion.pii`
- **THEN** el test de estructura falla

#### Scenario: Suite de la ingesta sin red
- **WHEN** se ejecuta `uv run pytest` sin API keys ni conexión a internet
- **THEN** pasan los tests de la ingesta, la limpieza y la seudonimización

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

