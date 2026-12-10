## 1. Catálogo (`ai-engineer`)

- [x] 1.1 `app/ingestion/catalog/models.py`: `field_validator` de `CatalogSource.location` que rechaza rutas absolutas POSIX y Windows (D4), con mensaje que dice que debe ser relativa
- [x] 1.2 `data/catalog/catalog.yaml`: comentarios al inglés, valores sin tocar (D6)
- [x] 1.3 Verificar: `uv run python -m app.ingestion.catalog.loader data/catalog/catalog.yaml` valida el catálogo

## 2. Loader y orquestador (`ai-engineer`)

- [x] 2.1 `app/ingestion/loaders/filesystem.py`: `list_files(location, formats) -> list[str]` y `read(relative_path) -> LoadedBlob`; `iter_blobs` sobre ambos; docstring sin rutas absolutas (D4, D5)
- [x] 2.2 `app/ingestion/orchestrator.py`: fases `setup` → `list` → `load` → `parse` y mensajes de la tabla D5 con el formato en el ordinal; docstring actualizado
- [x] 2.3 Verificar: `uv run pytest tests/ingestion -q` (los tests que cambian de mensaje se actualizan en el grupo 4)

## 3. Seudonimización (`ai-engineer`)

- [x] 3.1 `app/ingestion/pii/recognizers.py`: exportar `DOMAIN_ID_ENTITIES`; docstring alineado con D2
- [x] 3.2 `app/ingestion/pii/mapping_store.py`: `PseudonymPoolExhaustedError`, `MAX_PSEUDONYM_ATTEMPTS = 100`, unicidad por tipo con seudónimos retirados tras `forget`, y `contains` en el `Protocol` y en `InMemoryMappingStore` (D3)
- [x] 3.3 `app/ingestion/pii/pseudonymizer.py`: detección recursiva por regiones con restos re-analizados, unión de restos y `MAX_REANALYSIS_DEPTH = 4` con fallo cerrado (D1); orden de solapes con prioridad del dominio (D2); factoría que descarta candidatos cuyo HMAC es un original conocido y parámetro `faker_seed` (D3); docstring del módulo actualizado (incluido el límite del original posterior)
- [x] 3.4 Exportar `PseudonymPoolExhaustedError` desde `app/ingestion/pii/__init__.py` si el paquete reexporta su API
- [x] 3.5 Verificar: `uv run python scripts/demo_pii_s06.py` sale con código 0 y sin `Javier Romero`

## 4. Tests (`qa-engineer`)

- [x] 4.1 Catálogo: escenario «Ubicación absoluta» (POSIX y Windows) y `..` admitido
- [x] 4.2 Loader: «Listado antes de leer»; los escenarios existentes del loader siguen pasando por `iter_blobs`
- [x] 4.3 Orquestador: «Primer fichero ilegible», «Ordinal por formato», «Otro fallo al listar»; actualizar los mensajes existentes (`json file #N`)
- [x] 4.4 PII con `FakeAnalyzer`: invertir los tests que daban la fuga por buena («Hablante pegado al texto», «Resto de un solape parcial»); «El identificador del dominio gana a un tramo más largo»; restos unidos y el límite de profundidad (fallo cerrado)
- [x] 4.5 Almacén y unicidad: «Seudónimo en uso», «Seudónimo olvidado», «Comprobar un mapping», «Seudónimo que coincide con un original», «Pool agotado» (mensaje sin el original), y reproducibilidad con `faker_seed`
- [x] 4.6 PII con el analizador real (si los tests existentes ya lo cargan): la transcripción del directo sigue sin nombres y con el formato `[hh:mm:ss] Hablante: texto`
- [x] 4.7 Verificar: `uv run pytest` completo en verde

## 5. Cierre

- [x] 5.1 `uv run ruff check . && uv run ruff format --check .`
- [x] 5.2 `openspec validate --all --strict`
