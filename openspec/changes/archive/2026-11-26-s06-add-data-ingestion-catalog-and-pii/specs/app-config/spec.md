## ADDED Requirements

### Requirement: Configuración de la ingesta
El sistema SHALL admitir, además de las variables existentes:

| Variable | Tipo | Default |
|---|---|---|
| `CATALOG_PATH` | `Path` (relativa al directorio de trabajo) | `data/catalog/catalog.yaml` |
| `INGESTION_DATA_ROOT` | `Path` (raíz contra la que se resuelve la `location` de cada fuente) | `data/seed` |

Que las rutas no existan MUST NOT impedir el arranque: el catálogo se valida al arrancar y su fallo solo desactiva la ingesta (spec `data-catalog`).

La configuración de la seudonimización (modelo spaCy, *locale* de Faker y sal del HMAC) MUST NOT formar parte de `Settings` mientras la seudonimización no esté conectada a la API. Los scripts la reciben como parámetros o variables de entorno propias.

`.env.example` MUST documentar las dos variables, comentadas con su valor por defecto.

#### Scenario: Valores por defecto
- **WHEN** se arranca sin definir las variables
- **THEN** `CATALOG_PATH = data/catalog/catalog.yaml` e `INGESTION_DATA_ROOT = data/seed`

#### Scenario: Ruta configurada
- **WHEN** se arranca con `CATALOG_PATH=/tmp/otro.yaml`
- **THEN** la ingesta usa ese catálogo

#### Scenario: Variables documentadas
- **WHEN** se inspecciona `.env.example`
- **THEN** contiene `CATALOG_PATH` e `INGESTION_DATA_ROOT`
