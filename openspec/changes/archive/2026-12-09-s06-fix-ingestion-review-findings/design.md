## Context

Hallazgos de `/code-review` sobre la rama `session-07` (change archivado `s06-add-data-ingestion-catalog-and-pii`). El usuario aprobó corregir los seis y eligió las opciones de D1, D2, D3 y D4. La seudonimización (`app/ingestion/pii/`) todavía no tiene consumidor: hoy solo la usan los tests y `scripts/demo_pii_s06.py`, así que los cambios de contrato no rompen nada en ejecución.

Referencias del change original: D7 (errores sin contenido), D9 (loader), D11 (seudonimización) y D15 (cómo habilita S07 y S08).

## Goals / Non-Goals

**Goals:**
- Ningún resto de un tramo detectado se descarta sin volver a analizarlo.
- Un identificador del dominio nunca queda tapado por un tramo de spaCy.
- Dos originales distintos del mismo tipo nunca comparten seudónimo.
- Los mensajes de un job fallido distinguen la ubicación del fichero y dicen qué cuenta el ordinal.

**Non-Goals:**
- Conectar la seudonimización a la ingesta, mover la sal a `Settings` o hacer el almacén persistente o seguro entre hilos (S07/S08).
- Cambiar el modelo spaCy o los reconocedores.

## Decisions

### D1. Restos re-analizados (hallazgos 1 y 3)

`pseudonymize` deja de hacer una sola pasada. Una función recursiva detecta entidades en una **región** del texto (`start`, `end`):

1. Analiza `text[start:end]` y desplaza los resultados al texto completo.
2. **Recorte.** Si un resultado cruza un separador (`:` o salto de línea), el fragmento anterior al primero (sin espacios finales) es el candidato. Lo que va **tras el separador**, hasta el final del resultado, pasa a ser un **resto**. Si el fragmento anterior queda vacío, no hay candidato y todo lo demás es resto.
3. **Solapes** (D2). Los candidatos que pierden aportan como resto su parte que no cubre ningún candidato aceptado.
4. Los restos se unen (intervalos solapados o contiguos se funden), se recortan los espacios de los extremos, se descartan los vacíos y cada uno se analiza de nuevo como región (vuelta al paso 1).

**Terminación.** Cada resto es estrictamente más corto que la región que lo produjo: o está tras un separador dentro de un resultado, o excluye al menos un candidato aceptado. Aun así, la profundidad se limita a `MAX_REANALYSIS_DEPTH = 4`. Al alcanzarla, cada resto se sustituye entero como la entidad que lo produjo (**se falla cerrado**: se sobrerredacta antes que dejar pasar un dato). En la práctica no ocurre.

- *Coste:* una llamada extra al analizador por resto, y solo cuando hay recortes o solapes.
- *Alternativa descartada:* re-analizar solo tras un separador. La fuga de `Ana` en `Ana Gil Pardo` / `Gil Pardo adiós` o de `Laura` en `Laura CLI-0078` seguiría.
- *Alternativa descartada:* sustituir el resto entero sin analizarlo. Sobrerredacta (`Hola Laura` → un nombre falso) y rompe el texto de las transcripciones.
- *Alternativa descartada:* analizar cada turno por separado tras quitar `[hh:mm] Hablante:`. Pierde contexto para spaCy, multiplica las llamadas y no resuelve los solapes.
- **Riesgo aceptado:** spaCy detecta peor en fragmentos cortos y sin contexto. Un resto puede no detectarse, pero nunca empeora respecto a hoy, que lo descarta sin mirar.

Precisiones tomadas durante la implementación:
- Los candidatos aceptados se recortan de **todos** los restos, también de los que van tras un separador; si no, una entidad ya aceptada en la misma pasada se volvería a sustituir.
- Si hay que sustituir entero un resto que procede de varias detecciones, toma el tipo de la mejor según el orden de D2.

Los tests que daban la fuga por buena (`test_speaker_glued_to_the_text_is_clipped_at_the_colon`, `test_partial_overlap_keeps_the_longest_and_never_mixes_fragments`) pasan a comprobar que el resto se sustituye.

### D2. Prioridad de los identificadores del dominio (hallazgo 3)

Orden de los solapes: **identificador del dominio** (`BUDGET_ID`, `CLIENT_CODE`) → longitud → puntuación → posición → tipo. `recognizers.py` exporta `DOMAIN_ID_ENTITIES` y `pseudonymizer.py` la usa en la clave de orden. Con D1, el resto del tramo de spaCy (`presupuesto ` en `presupuesto BUDGET-2024-0002`) se re-analiza y, si no contiene nada, se deja igual.

- *Alternativa descartada* (usuario): puntuación antes que longitud. Afecta a todos los reconocedores; por ejemplo, un teléfono con puntuación baja perdería frente a un tramo de spaCy.

### D3. Seudónimos únicos (hallazgo 2)

**Almacén** (`MappingStore`, `Protocol`):

- `lookup_or_create(entity_type, original_hash, new_pseudonym_factory)`: si hay mapping, lo devuelve sin llamar a la factoría. Si no, llama a la factoría hasta obtener un seudónimo que no esté **en uso** para ese `entity_type`, con un máximo de `MAX_PSEUDONYM_ATTEMPTS = 100` llamadas. Si se agota, lanza `PseudonymPoolExhaustedError(entity_type)`, cuyo mensaje solo nombra el tipo y el número de intentos.
- Nuevo `contains(entity_type, original_hash) -> bool`.
- `forget` borra el mapping, pero el seudónimo **sigue en uso** (retirado): no se reasigna a otro original, porque los textos ya emitidos lo usan para el olvidado. El conjunto de seudónimos retirados no contiene datos personales.

**Seudonimizador.** La factoría que pasa al almacén descarta un candidato cuyo HMAC coincida con el `original_hash` actual o con un original ya guardado de ese tipo (`store.contains`). Así un seudónimo nunca es igual a un valor real ya visto (el falso `CLI-0078` de un cliente no puede ser el `CLI-0078` real de otro). Usa el mismo límite de intentos y lanza el mismo error.

- **Límite de 100.** Con el pool de `CLIENT_CODE` (10.000 valores) ocupado al 90 %, la probabilidad de agotar 100 intentos es de unos 3·10⁻⁵. Un pool lleno es un error explícito, no un bucle infinito.
- **Semilla.** Se mantiene `FAKER_SEED = 0` por defecto (decisión del usuario): conserva la reproducibilidad de la spec. Se añade el parámetro `faker_seed: int | None = FAKER_SEED` al constructor (con `None`, Faker no se siembra). Hoy no cambia nada, y deja a S08 la decisión sin tocar el código: con un almacén persistente y compartido, la semilla fija haría que cada proceso nuevo repitiera la secuencia y tuviera que saltarse todos los seudónimos ya asignados, hasta agotar los intentos.
- *Alternativa descartada* (usuario): semilla aleatoria por instancia. Rompe la garantía de reproducibilidad y el escenario del olvido que la usa.
- *Alternativa descartada:* pools más grandes (`CLI-NNNNNN`). Rompe el formato del identificador, que es lo que se quería conservar.
- **Límite conocido:** un seudónimo ya emitido puede coincidir con un original que aparezca **después**. Prevenirlo exigiría conocer todos los originales de antemano. Queda en Risks.

### D4. `location` relativa (hallazgo 4)

Un `field_validator` de `CatalogSource.location` rechaza rutas absolutas, tanto POSIX (`/srv/data`) como Windows (`C:\data`, `\\server\share`): `PurePosixPath(v).is_absolute()` o `PureWindowsPath(v).anchor`. También se rechaza `C:data` (relativa a la unidad, pero con ancla). `..` se sigue admitiendo, porque el catálogo es código revisado (D9) y `relative_to` es léxico. El docstring del loader deja de mencionar rutas absolutas.

- *Alternativa descartada* (usuario): admitir rutas absolutas en el loader. La spec ya decía «ruta relativa a `INGESTION_DATA_ROOT`» y una ruta absoluta en el catálogo no se puede mover entre máquinas.

### D5. Fase de listado y mensajes (hallazgo 5)

`FileSystemLoader` separa listar de leer:

- `list_files(location, formats) -> list[str]`: rutas POSIX relativas a `data_root`, en orden alfabético y ya filtradas por formato, calculadas antes de leer nada. Lanza `FileNotFoundError` si la ubicación no existe.
- `read(relative_path) -> LoadedBlob`.
- `iter_blobs` se mantiene (lista y luego lee), así que su contrato no cambia.

El orquestador pasa por las fases `setup` → `list` → `load` → `parse`. Mensajes nuevos de la tabla D7:

| Fase | `error_message` |
|---|---|
| `list`, `FileNotFoundError` | `FileNotFoundError: source location 'budgets' not found under the data root` |
| `list`, otro error | `PermissionError: could not list source location 'budgets'` |
| `load` | `PermissionError: could not read json file #1 of the source (sorted order)` |
| `parse` | `JSONDecodeError: could not parse json file #3 of the source (sorted order)` |

El ordinal cuenta los ficheros del formato de la fuente en orden alfabético recursivo, y el mensaje lo dice nombrando el formato. Sigue sin llevar rutas ni contenido (D7).

- *Alternativa descartada:* contar todos los ficheros visibles, de cualquier formato. Obligaría al loader a devolver también los que no se leen, solo para numerar.
- **Carpeta ilegible** (decidido durante la implementación). `Path.rglob` se salta en silencio una carpeta que no puede abrir: con una `location` sin permisos, el job acababa `completed` con 0 documentos y la fila «otro fallo al listar» nunca se daba. `list_files` usa `os.walk(onerror=raise)`: poda las carpetas ocultas, no sigue los enlaces a carpetas y mantiene los enlaces a ficheros, igual que `rglob` en 3.12. El listado de `data/seed` no cambia.

### D6. Comentarios del catálogo (hallazgo 6)

Los comentarios YAML de `data/catalog/catalog.yaml` pasan al inglés. Los valores (`description`, `decision_reason`, `refresh_*`, `lineage`) son datos y se quedan en español; el test que comprueba el catálogo del proyecto no cambia.

### Cómo habilita S07 y S08

- El `Protocol` del almacén ya fija lo que deberá cumplir `PostgresMappingStore`: unicidad por `(entity_type, pseudonym)` (una restricción única), seudónimos retirados y `contains`.
- `faker_seed` permite a S08 cambiar la semilla sin tocar el seudonimizador.
- Cuando S07/S08 conecten la PII a la ingesta, el texto de las transcripciones ya no filtra nombres tras el `:` del hablante.

## Risks / Trade-offs

- [spaCy en fragmentos cortos] → puede no detectar un nombre aislado; nunca es peor que el comportamiento actual. Los tests con el analizador real cubren la línea `Diego Marín: Hola Laura` si spaCy la fusiona.
- [Más llamadas al analizador] → solo con recortes o solapes; la demo y los tests lo acotan.
- [Seudónimo que coincide con un original posterior] → no se puede prevenir sin conocer los originales; el formato de dominio con pools pequeños lo hace posible. Se documenta en el docstring del seudonimizador.
- [Semilla fija con almacén persistente] → se agotarían los intentos; `faker_seed` es la salida, y la decisión queda para S08.
- [Cambio del `Protocol`] → solo existe `InMemoryMappingStore`; no hay otra implementación que adaptar.

## Migration Plan

Sin datos persistentes que migrar. Un catálogo con una `location` absoluta deja de cargar al arrancar, pero el del proyecto no tiene ninguna.

## Open Questions

Ninguna. El parámetro `faker_seed` (D3) es una decisión menor tomada por defecto: se puede quitar si el usuario lo prefiere.
