## ADDED Requirements

### Requirement: Eventos del catálogo y de la ingesta
El sistema SHALL registrar estos eventos, sin contenido:

- `catalog_loaded`: `version`, `sources_total` y `sources_included`.
- `catalog_load_failed`: `error_type`.
- `ingestion_job_created`: `job_id` y `source_name`.
- `ingestion_started`: `job_id`, `source_name` y `format`.
- `ingestion_completed`: `job_id`, `source_name`, `documents_count` y `latency_ms`.
- `ingestion_failed`: `job_id`, `source_name` y `error_type`.
- `ingestion_rejected`: `source_name` y `reason` (`unknown_source` o `source_not_included`).

Ningún evento MUST contener el texto ni los campos `extra` de los documentos, el contenido de los ficheros ni el mensaje literal de una excepción de un parser. La limpieza y la seudonimización MUST NOT registrar valores originales ni seudónimos.

#### Scenario: Ingesta registrada
- **WHEN** se completa la ingesta de `presupuestos_json`
- **THEN** se registran `ingestion_started` e `ingestion_completed` con `documents_count = 6`

#### Scenario: Ingesta sin contenido en los logs
- **GIVEN** `LOG_LEVEL=DEBUG` y una fuente cuyo JSON contiene `CONTENIDO-SECRETO-789`, en un caso válido y en otro con el JSON mal formado justo después de ese texto
- **WHEN** se ingesta la fuente en los dos casos
- **THEN** ningún log contiene `CONTENIDO-SECRETO-789`

#### Scenario: Fuente rechazada
- **WHEN** se lanza la ingesta de `rate_card_xlsx`
- **THEN** se registra `ingestion_rejected` con `reason = "source_not_included"`
