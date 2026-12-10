## MODIFIED Requirements

### Requirement: Seudonimización consistente
`ConsistentPseudonymizer(analyzer, mapping_store, salt, faker_locale="es_ES", language="es", faker_seed=0)` SHALL sustituir cada entidad detectada por un seudónimo. Con una sal vacía, el constructor MUST lanzar `ValueError`.

`pseudonymize(text, entities=None)` analiza el texto buscando las entidades de `entities` o, si es `None`, las de `DEFAULT_ENTITIES`: `PERSON`, `EMAIL_ADDRESS`, `LOCATION`, `PHONE_NUMBER`, `ES_NIF`, `ES_NIE`, `IBAN_CODE`, `BUDGET_ID` y `CLIENT_CODE`. Las demás entidades que Presidio soporta (`ORGANIZATION`, `URL`, `DATE_TIME`, `NRP`…) no se seudonimizan salvo que se pidan.

Una entidad detectada MUST NOT cruzar `:` ni un salto de línea: se recorta al fragmento anterior al primer separador (sin los espacios finales) y, si queda vacía, no se sustituye. Así se conserva el formato `[hh:mm] Hablante:` de las transcripciones.

Ningún texto detectado se descarta sin volver a mirarlo: lo que queda tras el separador de una entidad recortada, y la parte de una entidad perdedora de un solape que no cubre ninguna entidad aceptada, MUST volver a analizarse (sin los espacios de los extremos) con las mismas reglas. Con más de 4 niveles de re-análisis, el resto se sustituye entero como la entidad de la que procede.

Por cada entidad resultante:
1. calcula el HMAC-SHA256 del valor original con la sal (en hexadecimal);
2. obtiene de `mapping_store` el seudónimo asociado a `(entity_type, hash)` o crea uno nuevo con el generador de su tipo. Un candidato cuyo HMAC coincida con el del original o con el de un original ya guardado de ese tipo MUST descartarse y generarse otro, con un máximo de 100 intentos; agotados, se lanza `PseudonymPoolExhaustedError`.

Generadores, todos con el RNG de Faker sembrado con `faker_seed` (sin sembrar si es `None`):

| Tipo | Seudónimo |
|---|---|
| `PERSON` | un nombre |
| `EMAIL_ADDRESS` | un email de empresa |
| `LOCATION` | una ciudad |
| `BUDGET_ID` | `BUDGET-YYYY-NNNN` |
| `CLIENT_CODE` | `CLI-NNNN` |
| Cualquier otro | `REDACTED-` seguido de 8 caracteres |

Devuelve un `PseudonymizationResult` con `pseudonymized_text` y `applied`: una lista de `AppliedMapping` (`entity_type`, `original_hash`, `pseudonym`, `start`, `end`), con las posiciones referidas al texto original.

Garantías:
- **Consistencia:** el mismo valor original recibe siempre el mismo seudónimo, dentro de un texto y entre llamadas que compartan `mapping_store`.
- **Sin valores originales:** ni `mapping_store` ni `applied` contienen el valor original, solo su hash.
- **Solapamientos:** si dos entidades se solapan, solo se sustituye una: un identificador del dominio (`BUDGET_ID`, `CLIENT_CODE`) gana siempre; si no, la de mayor longitud; a igual longitud, la de mayor puntuación. El resto de la perdedora se vuelve a analizar. El texto resultante nunca mezcla fragmentos de dos sustituciones.
- **Unicidad:** dos originales distintos del mismo tipo nunca reciben el mismo seudónimo, y un seudónimo nunca coincide con un original ya visto de su tipo.
- **Reproducibilidad:** dos seudonimizadores con la misma `faker_seed` (no `None`), almacenes vacíos y la misma entrada producen los mismos seudónimos.
- **Sin entidades:** el texto se devuelve igual y `applied` está vacío.

#### Scenario: Mismo nombre, mismo seudónimo
- **WHEN** se seudonimiza un texto en el que `Laura Fernández` aparece dos veces
- **THEN** las dos apariciones se sustituyen por el mismo seudónimo y `Laura Fernández` no aparece en el resultado

#### Scenario: Consistencia entre documentos
- **GIVEN** dos textos que mencionan `CLI-0042` seudonimizados con el mismo `mapping_store`
- **WHEN** se comparan los resultados
- **THEN** `CLI-0042` recibe el mismo seudónimo en ambos, con formato `CLI-NNNN`

#### Scenario: El hash depende de la sal
- **WHEN** se seudonimiza el mismo valor con dos sales distintas
- **THEN** los `original_hash` son distintos

#### Scenario: Email que contiene un dominio
- **GIVEN** un texto con `laura.fernandez@acme.es` en el que también se detecta el dominio `acme.es`
- **WHEN** se seudonimiza
- **THEN** solo se sustituye el email completo, y el resultado no contiene restos de la dirección original

#### Scenario: Transcripción del directo
- **WHEN** se seudonimiza `transcripcion_2025-02-03_betanorte.txt`
- **THEN** el resultado no contiene `Javier Romero`, `j.romero@betanorte.com`, `BUDGET-2024-0002` ni `CLI-0078`, y cada línea conserva el formato `[hh:mm:ss] Hablante: texto`

#### Scenario: Hablante pegado al texto
- **GIVEN** un analizador que devuelve un `PERSON` que cubre `Diego Marín: Hola Laura` y, al re-analizar `Hola Laura`, un `PERSON` que cubre `Laura`
- **WHEN** se seudonimiza la línea `[09:15:40] Diego Marín: Hola Laura`
- **THEN** se sustituyen `Diego Marín` y `Laura`, se conservan el `:` y `Hola`, y ninguno de los dos nombres aparece en el resultado

#### Scenario: Entidades fuera de la lista por defecto
- **GIVEN** un texto con `addenda LOPDGDD` en el que se detecta `ORGANIZATION`
- **WHEN** se seudonimiza sin `entities`
- **THEN** `LOPDGDD` se mantiene, y con `entities=["ORGANIZATION"]` se sustituye

#### Scenario: Sal vacía
- **WHEN** se construye el seudonimizador con `salt=""`
- **THEN** se lanza `ValueError`

#### Scenario: Resto de un solape parcial
- **GIVEN** un analizador que detecta `PERSON` en `Ana Gil Pardo` y en `Gil Pardo adiós`, y `PERSON` en `Ana` al re-analizar
- **WHEN** se seudonimiza `Hola Ana Gil Pardo adiós`
- **THEN** se sustituyen `Gil Pardo adiós` y `Ana`, y el resultado empieza por `Hola `

#### Scenario: El identificador del dominio gana a un tramo más largo
- **GIVEN** un analizador que detecta `LOCATION` en `presupuesto BUDGET-2024-0002` y `BUDGET_ID` en `BUDGET-2024-0002`
- **WHEN** se seudonimiza `El presupuesto BUDGET-2024-0002 está firmado`
- **THEN** solo se sustituye `BUDGET-2024-0002`, por un seudónimo con formato `BUDGET-YYYY-NNNN`, y `presupuesto` se conserva

#### Scenario: Seudónimo que coincide con un original
- **GIVEN** un `CLI-0078` ya seudonimizado y un generador cuyo primer candidato para `CLI-0042` es `CLI-0078`
- **WHEN** se seudonimiza `CLI-0042`
- **THEN** su seudónimo no es `CLI-0078`

#### Scenario: Pool agotado
- **GIVEN** un generador que siempre devuelve un seudónimo ya asignado
- **WHEN** se seudonimiza un valor nuevo de ese tipo
- **THEN** se lanza `PseudonymPoolExhaustedError` con un mensaje que no contiene el valor original

### Requirement: Almacén de mappings y olvido
El sistema SHALL definir la interfaz `MappingStore` con:
- `lookup_or_create(entity_type, original_hash, new_pseudonym_factory) -> str`: solo llama a la factoría cuando no existe un mapping. MUST descartar un seudónimo que ya esté en uso para ese `entity_type` y volver a llamar a la factoría, con un máximo de 100 llamadas; agotadas, lanza `PseudonymPoolExhaustedError`, cuyo mensaje solo nombra el tipo;
- `contains(entity_type, original_hash) -> bool`: si existe un mapping para ese par;
- `forget(entity_type, original_hash) -> bool`: devuelve `True` si el mapping existía.

La implementación `InMemoryMappingStore` guarda los mappings en un diccionario.

Olvidar un mapping MUST romper la reversibilidad (RGPD art. 17): la siguiente aparición del mismo valor genera un seudónimo nuevo, porque vuelve a llamar a la factoría. El seudónimo olvidado sigue en uso: MUST NOT asignarse a otro original.

#### Scenario: Factoría perezosa
- **GIVEN** un mapping existente para `("PERSON", h)`
- **WHEN** se llama a `lookup_or_create` con el mismo par
- **THEN** devuelve el seudónimo guardado sin llamar a la factoría

#### Scenario: Derecho al olvido
- **GIVEN** `Laura Fernández` ya seudonimizada
- **WHEN** se olvida su mapping y se vuelve a seudonimizar el texto
- **THEN** `forget` devuelve `True`, la factoría se vuelve a llamar y, con la semilla fija del seudonimizador, el nuevo seudónimo es distinto del anterior

#### Scenario: Olvidar algo inexistente
- **WHEN** se olvida un mapping que no existe
- **THEN** `forget` devuelve `False`

#### Scenario: Seudónimo en uso
- **GIVEN** un mapping `("CLIENT_CODE", h1) → CLI-0001`
- **WHEN** se crea el de `("CLIENT_CODE", h2)` con una factoría que devuelve `CLI-0001` y después `CLI-0002`
- **THEN** el nuevo seudónimo es `CLI-0002` y la factoría se ha llamado dos veces

#### Scenario: Seudónimo olvidado
- **GIVEN** el mapping `("PERSON", h1) → Ana Ruiz` olvidado
- **WHEN** se crea el de `("PERSON", h2)` con una factoría que devuelve `Ana Ruiz` y después `Eva Sanz`
- **THEN** el nuevo seudónimo es `Eva Sanz`

#### Scenario: Comprobar un mapping
- **WHEN** se llama a `contains` antes y después de crear el mapping de `("PERSON", h)`
- **THEN** devuelve `False` y después `True`
