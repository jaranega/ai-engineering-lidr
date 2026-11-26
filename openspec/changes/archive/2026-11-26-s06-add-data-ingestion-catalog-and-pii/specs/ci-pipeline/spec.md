## ADDED Requirements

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
