# data-catalog Specification

## Purpose
Gobernar qué fuentes de datos entran en el sistema mediante un catálogo versionado con reglas de decisión (include / review / exclude), validado al arrancar, con CLIs para inspeccionar los datos, validar el catálogo y decidir entre CAG, híbrido o RAG.
## Requirements
### Requirement: Modelo del catálogo de fuentes
El sistema SHALL describir las fuentes de datos en un catálogo versionado (`DataCatalog`), validado con Pydantic v2 y que rechaza campos desconocidos. El catálogo tiene:

- `version: str`;
- `description: str` (por defecto `""`);
- `sources: list[CatalogSource]`.

Cada `CatalogSource` tiene:

| Campo | Tipo | Default |
|---|---|---|
| `name` | `str`, *snake_case* en minúsculas (letras, dígitos y `_`) | obligatorio |
| `description` | `str` | `""` |
| `location` | `str` (ruta relativa a `INGESTION_DATA_ROOT`) | obligatorio |
| `owners` | `list[str]` | `[]` |
| `format` | `Literal["json", "txt", "xlsx", "docx", "pdf", "csv"]` | obligatorio |
| `volume_estimate`, `refresh_declared`, `refresh_observed` | `str` | `""` |
| `quality` | `QualityScore`: `completeness`, `consistency`, `actuality` y `reliability`, enteros de 1 a 5 | obligatorio |
| `sensitivity` | `Sensitivity`: `has_pii: bool`, `pii_flags: list[str] = []` y `access_level: Literal["public", "internal", "confidential"] = "internal"` | obligatorio |
| `lineage` | `list[str]` | `[]` |
| `decision` | `CatalogDecision`: `include`, `review` o `exclude` | obligatorio |
| `decision_reason` | `str` | `""` |
| `last_audited` | `datetime \| None` | `None` |

Reglas:

- Una fuente con `decision` distinta de `include` MUST tener un `decision_reason` no vacío.
- Los nombres de fuente MUST ser únicos en el catálogo.
- `location` MUST ser una ruta relativa: una ruta absoluta, POSIX (`/srv/data`) o Windows (`C:\data`, `\\server\share`), MUST fallar la validación. `..` se admite.
- El catálogo SHALL ofrecer `included_sources()` (solo las `include`) y `find(name)`, que devuelve `None` si la fuente no existe.

#### Scenario: Catálogo válido
- **GIVEN** un YAML con tres fuentes: una `include`, una `review` y una `exclude`, las dos últimas con motivo
- **WHEN** se valida
- **THEN** el catálogo se carga y `included_sources()` devuelve solo la fuente `include`

#### Scenario: Exclusión sin motivo
- **GIVEN** una fuente con `decision: exclude` y sin `decision_reason`
- **WHEN** se valida el catálogo
- **THEN** la validación falla indicando que la decisión requiere un motivo

#### Scenario: Nombre duplicado
- **GIVEN** dos fuentes con el mismo `name`
- **WHEN** se valida el catálogo
- **THEN** la validación falla indicando el nombre duplicado

#### Scenario: Nombre que no es snake_case
- **GIVEN** una fuente con `name: Presupuestos-JSON`
- **WHEN** se valida el catálogo
- **THEN** la validación falla

#### Scenario: Calidad fuera de rango o campo desconocido
- **WHEN** una fuente tiene `completeness: 6` o un campo no declarado
- **THEN** la validación falla

#### Scenario: Ubicación absoluta
- **GIVEN** una fuente con `location: /srv/data/budgets`
- **WHEN** se valida el catálogo
- **THEN** la validación falla indicando que `location` debe ser relativa

### Requirement: Catálogo del proyecto
El repositorio SHALL incluir `data/catalog/catalog.yaml`, comentado en español, con las tres fuentes del directo sobre `data/seed/`:

- `presupuestos_json` (`budgets`, `json`): `include`, con PII y acceso `confidential`;
- `transcripciones_txt` (`transcripts`, `txt`): `review`, porque el fichero heredado sin marcas necesita *sign-off*;
- `rate_card_xlsx` (`rate_card_2024.xlsx`, `xlsx`): `exclude`, por `actuality: 1` (tarifas obsoletas).

#### Scenario: Catálogo del repositorio válido
- **WHEN** se carga `data/catalog/catalog.yaml`
- **THEN** es válido, tiene 3 fuentes y solo `presupuestos_json` es `include`

### Requirement: Carga del catálogo
El sistema SHALL cargar el catálogo con `load_catalog(path)`, que lee el YAML con `yaml.safe_load` y lo valida contra `DataCatalog`. Un fichero inexistente, un YAML mal formado o un catálogo inválido MUST lanzar una excepción.

La CLI `python -m app.ingestion.catalog.loader <ruta>` SHALL validar el catálogo e imprimir:
- la versión;
- el total de fuentes;
- las fuentes `include` con su formato.

Sin argumentos, MUST imprimir el uso y salir con código distinto de 0.

#### Scenario: CLI sobre el catálogo del proyecto
- **WHEN** se ejecuta `python -m app.ingestion.catalog.loader data/catalog/catalog.yaml`
- **THEN** imprime la versión, "3" fuentes en total y `presupuestos_json` como incluida, y sale con código 0

#### Scenario: YAML mal formado
- **WHEN** se carga un fichero que no es YAML válido
- **THEN** `load_catalog` lanza una excepción

### Requirement: Validación del catálogo en el arranque
Al arrancar, la aplicación SHALL cargar el catálogo de `CATALOG_PATH`:

- si es válido, MUST registrar `catalog_loaded` con `version`, `sources_total` y `sources_included`;
- si no se puede cargar, MUST registrar `catalog_load_failed` con el tipo de error, sin el contenido del fichero, y la aplicación MUST arrancar igualmente: la API de estimación no depende del catálogo.

El catálogo se lee una sola vez por proceso y no se recarga en caliente: para aplicar o corregir un catálogo hay que reiniciar el servicio (y, en Docker, reconstruir la imagen). Mientras el catálogo no esté disponible, `POST /api/v1/ingestion/runs` responde 503 y `GET /api/v1/ingestion/jobs/{job_id}` sigue funcionando.

#### Scenario: Arranque con catálogo válido
- **WHEN** arranca la aplicación con el catálogo del proyecto
- **THEN** se registra `catalog_loaded` con `sources_total = 3` y `sources_included = 1`

#### Scenario: Arranque con catálogo roto
- **GIVEN** `CATALOG_PATH` apunta a un fichero inexistente
- **WHEN** arranca la aplicación
- **THEN** se registra `catalog_load_failed`, `GET /health` responde 200 y la ingesta responde 503

#### Scenario: Sin recarga en caliente
- **GIVEN** la aplicación arrancada con el catálogo roto
- **WHEN** se corrige el fichero sin reiniciar y se lanza una ingesta
- **THEN** la ingesta sigue respondiendo 503 hasta que se reinicia el servicio

### Requirement: Inspección de hechos de las fuentes
La CLI `python -m app.ingestion.catalog.inspect <carpeta>` SHALL imprimir una fila por cada subcarpeta inmediata y otra para los ficheros sueltos de la raíz, con:
- número de ficheros;
- tamaño total en MB;
- última modificación (UTC);
- formatos detectados por extensión.

Ignora los ficheros ocultos (los que empiezan por `.`). Solo mide hechos: MUST NOT puntuar la calidad ni escribir el catálogo. Con una carpeta inexistente MUST salir con código distinto de 0.

#### Scenario: Inspección de los datos semilla
- **WHEN** se ejecuta sobre `data/seed`
- **THEN** imprime una fila para `budgets` (6 ficheros, formato `json`), otra para `transcripts` (3 ficheros, `txt`) y otra para los ficheros de la raíz (`xlsx`)

#### Scenario: Carpeta inexistente
- **WHEN** se ejecuta sobre una ruta que no existe
- **THEN** imprime un error y sale con código distinto de 0

### Requirement: Decisión de arquitectura CAG, híbrido o RAG
El módulo `app.ingestion.architecture` SHALL modelar la decisión del artículo 1 del material.

`assess_cag_viability(corpus, model)` devuelve las cuatro restricciones del CAG:
- `context_window_ok`: el corpus cabe en el 70 % de la ventana;
- `cost_ok`: el modelo tiene *prefix caching* y el refresco es de al menos 7 días;
- `latency_ok` y `lost_in_the_middle_ok`: el corpus no pasa de 100 000 tokens.

`viable` MUST ser la conjunción (AND) de las cuatro, y `failing_constraints()` MUST nombrar las que fallan.

`recommend_architecture(corpus, model)` devuelve:
- `"CAG"` si caben en la ventana, el refresco lo permite y no se exige trazabilidad ni control de acceso;
- `"Hybrid"` si cabe y es estable, pero se exige trazabilidad o control de acceso;
- `"RAG"` en otro caso.

La CLI `python -m app.ingestion.architecture` SHALL imprimir el diagnóstico del corpus del proyecto (250 000 tokens, refresco semanal, trazabilidad y control de acceso) frente a `gpt-4o-mini` (128 000 tokens de ventana, con *prefix caching*).

#### Scenario: Corpus del proyecto
- **WHEN** se evalúa el corpus del proyecto con `gpt-4o-mini`
- **THEN** el CAG no es viable, fallan al menos `context_window`, `latency` y `lost_in_the_middle`, y la recomendación es `"RAG"`

#### Scenario: Corpus pequeño y estable
- **GIVEN** un corpus de 20 000 tokens, refresco de 30 días y sin trazabilidad ni control de acceso, con un modelo de 128 000 tokens con *prefix caching*
- **WHEN** se evalúa
- **THEN** el CAG es viable y la recomendación es `"CAG"`

#### Scenario: Cabe pero exige trazabilidad
- **GIVEN** el corpus pequeño anterior, pero con trazabilidad obligatoria
- **WHEN** se evalúa
- **THEN** la recomendación es `"Hybrid"`

