## Why

La revisión de código de la rama `session-07` (puesta al día con el directo de la **sesión 06**, change archivado `s06-add-data-ingestion-catalog-and-pii`) encontró seis defectos. Los tres más graves están en la seudonimización: se escapan nombres reales, dos originales distintos pueden compartir seudónimo y un tramo de spaCy puede tapar un identificador del dominio. El usuario pidió corregirlos todos antes de abrir el PR de `session-07` a `main`, mientras `app/ingestion/pii/` aún no está conectado a la ingesta.

Material de referencia: `aiengineer-notes/06_Data_driven_IA/` (sobre todo `03_pipeline-de-extraccion-multi-formato.md` y `05_pii-anonimizacion-gdpr.md`).

## What Changes

- **Restos re-analizados (seudonimización).** El texto que queda fuera de un tramo detectado, porque se recorta en `:` o en un salto de línea o porque pierde un solape, se vuelve a analizar en lugar de descartarse. Así `Laura` en `Diego Marín: Hola Laura` y `Ana` en `Ana Gil Pardo` / `Gil Pardo adiós` también se sustituyen. **Cambia una garantía de la spec** (antes el resto se descartaba).
- **Prioridad de los identificadores del dominio.** En un solape, `BUDGET_ID` y `CLIENT_CODE` ganan siempre; después, la longitud y la puntuación.
- **Seudónimos únicos.** El almacén nunca asigna a un original un seudónimo que ya tenga otro original del mismo tipo, ni uno que coincida con un original ya visto. Reintenta con un límite y, si se agota, lanza un error. Un seudónimo olvidado no se reutiliza. Se mantiene la semilla fija de Faker.
- **`location` relativa.** El catálogo rechaza una `location` absoluta (la spec ya decía «ruta relativa»).
- **Mensajes de error del job.** El loader lista los ficheros antes de leerlos: un fallo de la ubicación y uno del primer fichero se distinguen. El mensaje dice qué cuenta el ordinal (`json file #2`).
- **Catálogo.** Los comentarios de `data/catalog/catalog.yaml` pasan al inglés; los valores (`description`, `decision_reason`) siguen en español.

## Capabilities

### New Capabilities

### Modified Capabilities
- `pii-pseudonymization`: restos re-analizados, prioridad de los identificadores del dominio y unicidad de seudónimos en el almacén.
- `document-ingestion`: el loader lista antes de leer, con una fase de listado en el orquestador y mensajes que nombran el formato.
- `data-catalog`: `location` relativa obligatoria.

## Impact

- Código: `app/ingestion/pii/{pseudonymizer,mapping_store,recognizers}.py`, `app/ingestion/loaders/filesystem.py`, `app/ingestion/orchestrator.py`, `app/ingestion/catalog/models.py`, `data/catalog/catalog.yaml` y sus tests en `tests/ingestion/`.
- `MappingStore` (`Protocol`): se añade `contains(entity_type, original_hash)` y `lookup_or_create` garantiza la unicidad. La implementación de Postgres de S08 tendrá que cumplir lo mismo.
- Sin dependencias nuevas, sin cambios en la API HTTP y sin llamadas reales a LLM.

## Desviaciones respecto al enunciado

Ninguna nueva. El directo descartaba igualmente los restos y no comprobaba la unicidad; este change va más allá en privacidad, en la línea de la nota 05.

## Fuera de alcance

- Conectar la seudonimización a la ingesta y configurar la sal en `Settings` (change con consumidor, S07/S08).
- Persistencia y concurrencia del almacén (Postgres, S08).
- Evitar que un seudónimo ya emitido coincida con un original que aparezca **después** (no se puede saber de antemano; ver design).
