# document-ingestion Specification

## Purpose
Convertir las fuentes incluidas en el catálogo en documentos (`Document`) con linaje y metadatos, mediante loaders y parsers por formato, y exponer la ingesta como API asíncrona con jobs en memoria, sin registrar contenido de los documentos.
## Requirements
### Requirement: Contrato `Document`
Todo parser SHALL producir instancias de `Document`, un modelo Pydantic v2 plano que rechaza campos desconocidos:

- `id: str`: determinista, estable entre ingestas de la misma fuente;
- `text: str`;
- `metadata: DocumentMetadata`, con:
  - `source_name: str` y `source_version: str` (la versión del catálogo);
  - `ingested_at: datetime`;
  - `lineage: list[str]`;
  - `sensitivity_pii_flags: list[str]` y `sensitivity_access_level: str`;
  - `location: str` (ruta relativa al directorio de datos);
  - `extra: dict[str, Any]` (campos propios del formato).

Todos los documentos de una misma ingesta MUST compartir `ingested_at` y `source_version`.

#### Scenario: Campos heredados del catálogo
- **WHEN** se parsea un presupuesto de `presupuestos_json`
- **THEN** el documento lleva `source_name = "presupuestos_json"`, la versión del catálogo, su linaje, `sensitivity_pii_flags` y `sensitivity_access_level = "confidential"`

#### Scenario: Campo desconocido
- **WHEN** se construye un `Document` con un campo no declarado
- **THEN** la validación falla

### Requirement: Loader de ficheros
`FileSystemLoader(data_root)` SHALL resolver la `location` de una fuente contra `data_root` y separar el listado de la lectura:

- `list_files(location, formats) -> list[str]` devuelve, antes de leer ningún fichero, las rutas relativas a `data_root` de los ficheros cuya extensión (sin distinguir mayúsculas) esté entre los formatos pedidos;
- `read(relative_path) -> LoadedBlob` lee un fichero listado y devuelve `LoadedBlob(relative_path, bytes_)`;
- `iter_blobs(location, formats)` lista y después produce un `LoadedBlob` por fichero, en el mismo orden.

Los ficheros listados son:

- si `location` es un fichero, ese fichero;
- si es una carpeta, sus ficheros de forma recursiva, en orden alfabético, ignorando los ocultos (los que empiezan por `.`, como `.DS_Store` o `.gitkeep`).

`relative_path` MUST usar separadores POSIX. Una carpeta que no se puede listar MUST lanzar su error desde `list_files`, no saltarse en silencio. Una `location` que no existe MUST lanzar `FileNotFoundError` desde `list_files`: un catálogo que apunta a la nada es un error, no una fuente vacía.

#### Scenario: Carpeta con formatos mezclados
- **GIVEN** una carpeta con `a.json`, `b.JSON` y `c.txt`
- **WHEN** se piden los blobs con el formato `json`
- **THEN** se devuelven `a.json` y `b.JSON`, en ese orden, con rutas relativas a `data_root`

#### Scenario: Fichero oculto
- **GIVEN** una carpeta con `a.json` y `.DS_Store`
- **WHEN** se piden los blobs con el formato `json`
- **THEN** solo se devuelve `a.json`

#### Scenario: Ubicación inexistente
- **WHEN** la `location` no existe bajo `data_root`
- **THEN** se lanza `FileNotFoundError` con la ubicación en el mensaje

#### Scenario: Listado antes de leer
- **GIVEN** una carpeta con `a.json` ilegible y `b.json`
- **WHEN** se llama a `list_files` con el formato `json`
- **THEN** devuelve `a.json` y `b.json` sin leer su contenido, y el error de lectura solo aparece al llamar a `read` sobre `a.json`

### Requirement: Registro de parsers
Un parser SHALL ser cualquier objeto que cumpla el `Protocol` `Parser`:
- `supported_formats: ClassVar[set[str]]`;
- `parse(blob, context) -> Iterable[Document]`, donde `context` es un `ParseContext` con `source`, `source_version` e `ingested_at`.

`ParserRegistry` MUST admitir un único parser por formato: registrar un segundo parser para un formato ya registrado lanza `ValueError`, y pedir un formato sin parser lanza `KeyError`. `default_registry()` registra los parsers de JSON y TXT.

#### Scenario: Formato duplicado
- **WHEN** se registra un segundo parser para `json`
- **THEN** se lanza `ValueError`

#### Scenario: Formato sin parser
- **WHEN** se pide el parser de `xlsx` al registro por defecto
- **THEN** se lanza `KeyError`

### Requirement: Parser de presupuestos JSON
`BudgetJsonParser` (`json`) SHALL producir un documento por fichero:

- `id`: `{source_name}:{budget_id}:{relative_path}`;
- `text`: markdown estructurado, no el JSON serializado, con:
  - `# Presupuesto {budget_id}`;
  - `## Cliente`: nombre, código interno y, si existen, contacto y email;
  - `## Total`: importe con moneda y fecha de firma;
  - `## Fases`: una línea por fase con nombre, semanas e importe, o `(sin fases declaradas)`;
  - `## Notas`, solo si hay notas;
- `metadata.extra`: `budget_id`, `client_code`, `currency`, `total_amount` y `signed_at`, tal como vienen en el fichero.

Un JSON mal formado MUST lanzar una excepción.

#### Scenario: Presupuesto completo
- **WHEN** se parsea `BUDGET-2024-0001.json`
- **THEN** el texto empieza por `# Presupuesto BUDGET-2024-0001`, contiene las secciones `## Cliente`, `## Total`, `## Fases` (con 4 fases) y `## Notas`, y `extra.total_amount` vale 45000

#### Scenario: Presupuesto sin fases
- **WHEN** se parsea un presupuesto con `phases: []`
- **THEN** la sección `## Fases` contiene `(sin fases declaradas)`

#### Scenario: Mismo id en dos versiones
- **WHEN** se parsean `BUDGET-2024-0005-v1.json` y `BUDGET-2024-0005-v2.json`
- **THEN** los dos `id` son distintos porque incluyen la ruta del fichero

### Requirement: Parser de transcripciones TXT
`TranscriptTxtParser` (`txt`) SHALL detectar el formato de cada fichero. Una transcripción está **marcada** si al menos 3 líneas siguen el patrón `[hh:mm(:ss)] Hablante: texto`.

- **Marcada:** un documento por turno con texto no vacío, con `id` `{source_name}:{relative_path}:turn-NNNN` y `extra` con `speaker`, `timestamp` y `format_mode = "tagged"`. Las líneas que no siguen el patrón se ignoran.
- **Heredada:** un documento por bloque separado por líneas en blanco, con `id` `{source_name}:{relative_path}:block-NNNN` y `extra` con `format_mode = "legacy"` y `block_index`. Nunca inventa un `speaker`.

Los bytes MUST decodificarse como UTF-8, sustituyendo los caracteres inválidos.

#### Scenario: Transcripción marcada
- **WHEN** se parsea `transcripcion_2025-01-15_acme.txt`
- **THEN** se obtienen 7 documentos, el primero con `speaker = "Laura Fernández"` y `timestamp = "10:00:12"`

#### Scenario: Transcripción heredada
- **WHEN** se parsea `transcripcion_2023-09-08_legacy.txt`
- **THEN** se obtiene un documento por párrafo, con `format_mode = "legacy"` y sin `speaker`

#### Scenario: Pocas marcas
- **GIVEN** un texto con solo 2 líneas con marca
- **WHEN** se parsea
- **THEN** se trata como heredado

### Requirement: Orquestación de una ingesta
`ingest_source(catalog, source_name, loader, registry, jobs_repo, job_id)` SHALL ejecutar la ingesta de una fuente de forma síncrona:

1. Si la fuente no existe o no es `include`, MUST lanzar `IngestionRejected` sin tocar el job.
2. Marca el job como `running`.
3. Lista los ficheros de la `location` (fase de listado) y después lee y parsea cada uno, en orden, con el parser de su formato y un único `ParseContext` (versión del catálogo e instante de la ingesta).
4. Al terminar, marca el job `completed` con el número de documentos y los devuelve.

Si no hay parser para el formato, o el loader o el parser fallan, MUST marcar el job `failed` con un mensaje que contenga el tipo de error y ningún texto ni ruta de los documentos, y relanzar la excepción. El mensaje MUST distinguir la fase:

| Fallo | `error_message` |
|---|---|
| Formato sin parser | `KeyError: no parser registered for format '<format>'` |
| Ubicación inexistente | `FileNotFoundError: source location '<location>' not found under the data root` |
| Otro fallo al listar | `<Tipo>: could not list source location '<location>'` |
| Al leer el fichero *n* | `<Tipo>: could not read <format> file #<n> of the source (sorted order)` |
| Al parsear el fichero *n* | `<Tipo>: could not parse <format> file #<n> of the source (sorted order)` |
| Cualquier otro | `<Tipo>: ingestion failed` |

*n* cuenta, desde 1, los ficheros del formato de la fuente en el orden del listado. `<location>` y `<format>` salen del catálogo.

La tarea en segundo plano (`IngestionService.run`) MUST NOT propagar excepciones. Si recibe un `IngestionRejected` (el orquestador no toca el job en ese caso), MUST marcar el job `failed`, para que no quede `pending` para siempre.

#### Scenario: Ingesta correcta
- **WHEN** se ingesta `presupuestos_json` del catálogo del proyecto
- **THEN** se devuelven 6 documentos y el job queda `completed` con `documents_count = 6`

#### Scenario: Fuente en revisión
- **WHEN** se ingesta `transcripciones_txt`
- **THEN** se lanza `IngestionRejected` y el job no cambia de estado

#### Scenario: Fichero corrupto
- **GIVEN** una fuente `include` con un JSON mal formado
- **WHEN** se ingesta
- **THEN** el job queda `failed` con un mensaje que nombra el tipo de error y no contiene ni el contenido ni el nombre del fichero

#### Scenario: Formato sin parser
- **GIVEN** una fuente `include` con `format: xlsx`
- **WHEN** se ingesta
- **THEN** el job queda `failed` con un mensaje que nombra `KeyError`, no `running`

#### Scenario: Primer fichero ilegible
- **GIVEN** una fuente `include` cuya carpeta existe y cuyo primer fichero `json` no se puede leer
- **WHEN** se ingesta
- **THEN** el job queda `failed` con `PermissionError: could not read json file #1 of the source (sorted order)`, no con un error de la ubicación

#### Scenario: Ordinal por formato
- **GIVEN** una fuente `json` con `a.md`, `b.json` y `c.json`, y `c.json` mal formado
- **WHEN** se ingesta
- **THEN** el mensaje dice `could not parse json file #2 of the source (sorted order)`

#### Scenario: Carpeta sin permisos
- **GIVEN** una fuente `include` cuya carpeta existe pero no se puede listar
- **WHEN** se ingesta
- **THEN** el job queda `failed` con `PermissionError: could not list source location '<location>'`, no `completed` con 0 documentos

### Requirement: Jobs de ingesta en memoria
El estado de los jobs SHALL guardarse tras la interfaz `JobsRepository`, con las operaciones:
- `create(source_name) -> Job`;
- `get(job_id) -> Job | None`;
- `mark_running(job_id)`;
- `mark_completed(job_id, documents_count)`;
- `mark_failed(job_id, error_message)`.

`Job` es inmutable y lleva `job_id: UUID`, `source_name`, `status` (`pending`, `running`, `completed` o `failed`), `documents_count`, `error_message`, `started_at` y `finished_at`.

La implementación `InMemoryJobsRepository` MUST:
- ser segura entre hilos;
- conservar como máximo los 1000 jobs más recientes, desalojando los más antiguos;
- ignorar las transiciones de un `job_id` desconocido.

El estado se pierde al reiniciar el proceso.

#### Scenario: Ciclo de vida
- **WHEN** se crea un job y se marca `running` y después `completed` con 6 documentos
- **THEN** `get` devuelve el job `completed`, con `documents_count = 6` y `finished_at` definido

#### Scenario: Tope de jobs
- **GIVEN** 1000 jobs creados
- **WHEN** se crea uno más
- **THEN** el primero deja de existir y el nuevo existe

### Requirement: API de ingesta
El sistema SHALL exponer `POST /api/v1/ingestion/runs`.

**Petición:** `IngestionRunRequest` `{"source_name": str}`, de 1 a 128 caracteres, sin campos adicionales.

**Respuestas:**
- **202:** `IngestionRunResponse` `{"job_id": UUID, "source_name": str, "status": "pending"}`. La ingesta se ejecuta después, en una `BackgroundTask`.
- **404:** `{"detail": {"reason": "unknown_source", "source_name": str}}` si la fuente no está en el catálogo.
- **400:** `{"detail": {"reason": "source_not_included", "source_name": str, "decision": "review" | "exclude", "decision_reason": str}}` si la fuente no es `include`.
- **503:** `{"detail": {"reason": "catalog_unavailable"}}` si el catálogo no se pudo cargar.
- **422:** si el cuerpo no es válido.

El sistema SHALL exponer también `GET /api/v1/ingestion/jobs/{job_id}`:
- **200:** `IngestionJobView` `{"job_id": UUID, "source_name": str, "status": "pending" | "running" | "completed" | "failed", "documents_count": int, "error_message": str | null, "started_at": datetime, "finished_at": datetime | null}`;
- **404:** `{"detail": "job not found"}`;
- **422:** si `job_id` no es un UUID.

Las respuestas MUST NOT incluir el texto de los documentos. Los routers solo validan y mapean errores: la lógica vive en un `IngestionService` que se inyecta con `Depends`.

#### Scenario: Ingesta lanzada y completada
- **WHEN** se hace `POST /api/v1/ingestion/runs` con `{"source_name": "presupuestos_json"}` y después `GET` del `job_id` devuelto
- **THEN** el POST responde 202 con `status = "pending"` y el GET responde 200 con `status = "completed"` y `documents_count = 6`

#### Scenario: Fuente desconocida
- **WHEN** se lanza la ingesta de `no_existe`
- **THEN** responde 404 con `reason = "unknown_source"` y no se crea ningún job

#### Scenario: Fuente excluida
- **WHEN** se lanza la ingesta de `rate_card_xlsx`
- **THEN** responde 400 con `reason = "source_not_included"`, `decision = "exclude"` y el `decision_reason` del catálogo

#### Scenario: Campo adicional
- **WHEN** el cuerpo es `{"source_name": "presupuestos_json", "force": true}`
- **THEN** responde 422

#### Scenario: Job inexistente
- **WHEN** se consulta un UUID que no corresponde a ningún job
- **THEN** responde 404

#### Scenario: Ingesta fallida
- **GIVEN** una fuente `include` cuya ubicación no existe
- **WHEN** se lanza la ingesta y se consulta el job
- **THEN** el POST responde 202 y el job queda `failed` con un `error_message` que nombra `FileNotFoundError`

### Requirement: Datos semilla de la ingesta
El repositorio SHALL incluir los datos semilla del directo en `data/seed/`:

- `budgets/`: `BUDGET-2024-0001` a `0004` y las dos versiones de `BUDGET-2024-0005` (`-v1` y `-v2`). Llevan suciedad deliberada:
  - moneda `eur` en minúsculas;
  - fecha `12/03/2024`;
  - `client_name: "TBD"` y `contact: "N/A"`;
  - importes negativos;
  - un duplicado por `budget_id`;
- `transcripts/`: dos transcripciones marcadas (2025) y una heredada (2023);
- `rate_card_2024.xlsx`.

Todos los nombres, emails y códigos son ficticios.

#### Scenario: Semilla completa
- **WHEN** se inspecciona `data/seed`
- **THEN** existen 6 presupuestos JSON válidos como JSON, 3 transcripciones y la *rate card*

