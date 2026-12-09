## MODIFIED Requirements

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
