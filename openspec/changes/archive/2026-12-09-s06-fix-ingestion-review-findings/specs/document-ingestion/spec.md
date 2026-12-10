## MODIFIED Requirements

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
