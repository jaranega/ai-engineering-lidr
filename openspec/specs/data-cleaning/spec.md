# data-cleaning Specification

## Purpose
Limpiar y validar los datos tabulares de presupuestos (nulos disfrazados, fechas, importes, moneda y deduplicación por regla de negocio) y repartir las filas en válidas, cuarentena y descartadas con un informe.

## Requirements
### Requirement: Limpieza reparable de presupuestos
`clean_budget_records(records)` SHALL recibir los presupuestos tal como vienen en el JSON (no el markdown de los documentos) y devolver un `DataFrame` de pandas limpio, sin modificar la entrada. Pasos:

1. **Nulos disfrazados:** en `client_name`, `contact`, `contact_email` y `notes`, los valores `TBD`, `N/A`, `n/a`, `tbd`, `null`, `None`, `-` y la cadena vacía (ignorando espacios alrededor) pasan a nulo.
2. **Moneda:** `currency` pasa a mayúsculas. No se descartan otras monedas aquí: lo hace la validación.
3. **Fechas:** `signed_at` se convierte a fecha aceptando ISO (`2024-05-02`) y el formato español día/mes/año (`12/03/2024`). Lo que no se puede interpretar queda como nulo (`NaT`).
4. **Importes:** `total_amount` se convierte a número. Lo que no se puede convertir queda como nulo.
5. **Duplicados:** se añade `content_hash` (SHA-256 del JSON canónico de la fila, con claves ordenadas y nulos normalizados) y, por cada `budget_id`, se conserva solo la fila con el `signed_at` más reciente, con las filas sin fecha por detrás. Las filas sin `budget_id` no se deduplican entre sí: se conservan todas y la validación las manda a cuarentena. Esta regla de negocio queda documentada en el código.

El índice del resultado MUST ser consecutivo desde 0. Con una entrada vacía, devuelve un `DataFrame` vacío.

#### Scenario: Semilla del directo
- **WHEN** se limpian los 6 presupuestos de `data/seed/budgets/`
- **THEN** quedan 5 filas, y la de `BUDGET-2024-0005` es la versión del `2024-04-12` con `total_amount = 32000`

#### Scenario: Nulos disfrazados y moneda
- **WHEN** se limpia un presupuesto con `client_name: "TBD"`, `contact: " N/A "` y `currency: "eur"`
- **THEN** `client_name` y `contact` son nulos y `currency` vale `EUR`

#### Scenario: Fecha en formato español
- **WHEN** se limpia un presupuesto con `signed_at: "12/03/2024"`
- **THEN** `signed_at` es el 12 de marzo de 2024

#### Scenario: Filas sin identificador
- **WHEN** se limpian dos presupuestos distintos sin `budget_id`
- **THEN** se conservan las dos filas

#### Scenario: Valores no interpretables
- **WHEN** `signed_at` vale `"pronto"` y `total_amount` vale `"mucho"`
- **THEN** ambos quedan nulos y la fila se conserva

#### Scenario: Hash determinista
- **WHEN** se limpia dos veces el mismo presupuesto, y una tercera vez con un `total_amount` distinto
- **THEN** las dos primeras ejecuciones dan el mismo `content_hash` y la tercera uno distinto

### Requirement: Esquema de validación de presupuestos
El sistema SHALL definir con pandera (API `pandera.pandas`) el esquema `BudgetRecord` de la vista plana de un presupuesto limpio:

| Columna | Tipo | Nulos | Comprobaciones |
|---|---|---|---|
| `budget_id` | `str` | no | patrón `^BUDGET-\d{4}-\d{4}$` |
| `client_name` | `str` | sí | — |
| `client_code` | `str` | no | patrón `^CLI-\d{4}$` |
| `currency` | `str` | no | `EUR`, `USD` o `GBP` |
| `total_amount` | `float` | no | entre 0 y 10 000 000 |
| `signed_at` | fecha | no | — |

Las columnas que el esquema no declara (fases, contacto, notas, `content_hash`…) MUST NOT provocar fallos de validación.

#### Scenario: Presupuesto correcto
- **WHEN** se valida un presupuesto limpio con todos los campos correctos
- **THEN** no hay fallos

### Requirement: Política válidas, cuarentena y descartadas
`validate_with_policy(df)` SHALL validar todas las filas a la vez (modo *lazy* de pandera) y repartirlas en tres `DataFrame` disjuntos que conservan todas las columnas limpias:

- **`valid`:** pasan todas las comprobaciones.
- **`quarantined`:** fallos recuperables tras revisión: un nulo en una columna no nullable o una columna que falta. Cualquier tipo de fallo desconocido también va a cuarentena.
- **`discarded`:** fallos estructurales: fuera de rango, moneda no admitida o patrón de identificador incorrecto. Una fila con fallos de los dos tipos MUST ir a `discarded`.

El resultado (`ValidationResult`) lleva un `report` serializable a JSON con:
- `input_rows`, `valid_rows`, `quarantined_rows` y `discarded_rows`;
- `failures_by_check`: número de fallos por comprobación.

Una entrada vacía devuelve tres particiones vacías y un informe con todos los contadores a 0.

#### Scenario: Semilla del directo
- **WHEN** se limpian y validan los presupuestos semilla
- **THEN** el informe da `input_rows = 5`, `valid_rows = 4`, `quarantined_rows = 0` y `discarded_rows = 1`, y la fila descartada es `BUDGET-2024-0004` (importe negativo)

#### Scenario: Fecha ilegible a cuarentena
- **WHEN** se valida un presupuesto cuyo `signed_at` quedó nulo en la limpieza
- **THEN** la fila va a `quarantined`

#### Scenario: Moneda no admitida
- **WHEN** se valida un presupuesto con `currency = "JPY"`
- **THEN** la fila va a `discarded`

#### Scenario: Identificador mal formado
- **WHEN** se valida un presupuesto con `budget_id = "B-1"`
- **THEN** la fila va a `discarded`

#### Scenario: Fallo de los dos tipos
- **WHEN** una fila tiene la fecha nula y un importe negativo
- **THEN** la fila va solo a `discarded`

#### Scenario: Informe serializable
- **WHEN** se serializa `report` con `json.dumps`
- **THEN** no hay error

### Requirement: Demo de limpieza
`scripts/demo_cleaning_s06.py` SHALL limpiar y validar los presupuestos de `data/seed/budgets/` e imprimir:
- el número de ficheros leídos y de filas tras la limpieza;
- el informe;
- las filas descartadas y en cuarentena.

Se ejecuta con `uv run python scripts/demo_cleaning_s06.py`, sin API keys ni red.

#### Scenario: Ejecución de la demo
- **WHEN** se ejecuta la demo sin `.env`
- **THEN** imprime 6 ficheros leídos, 5 filas tras la limpieza y `BUDGET-2024-0004` como descartada, y sale con código 0

