# container-runtime Specification

## Purpose
Ejecutar la API en contenedores de forma reproducible: imagen Docker multi-stage con `uv`, ligera (sin dependencias de la interfaz), sin secrets y con usuario no root, y un docker-compose que la levanta junto a Redis con healthchecks y puertos ligados a `127.0.0.1`.
## Requirements
### Requirement: Imagen Docker de la API
El repositorio SHALL incluir un `Dockerfile` multi-stage que construya la API con `uv` a partir de `uv.lock` (`uv sync --locked`), con la versión de la imagen de `uv` fijada (nunca `latest`).

La imagen final:
- MUST contener solo el entorno virtual, `app/` y `data/` (el catálogo y los datos semilla de la ingesta), estos dos de solo lectura para el usuario de la aplicación;
- MUST ejecutarse con un usuario no root;
- MUST exponer el puerto 8000, arrancar `uvicorn app.main:app` y declarar un `HEALTHCHECK` contra `/health`;
- MUST NOT incluir las dependencias de la interfaz (grupo `ui`: `streamlit`, `httpx`), las de desarrollo, las del grupo `data` (`pandas`, `pandera`, `presidio-analyzer`, `faker` y el modelo spaCy, que la API no importa), ningún secret ni ningún fichero `.env`.

#### Scenario: Construcción
- **WHEN** se ejecuta `docker build .` en la raíz del repositorio
- **THEN** la imagen se construye sin errores con las versiones de `uv.lock`

#### Scenario: Usuario no root
- **WHEN** se inspecciona la imagen
- **THEN** el usuario configurado no es `root`

#### Scenario: Sin dependencias de la interfaz
- **WHEN** se ejecuta `python -c "import streamlit"` dentro de la imagen
- **THEN** falla porque `streamlit` no está instalado

#### Scenario: Sin dependencias del grupo data
- **WHEN** se ejecuta `python -c "import presidio_analyzer"` o `python -c "import pandas"` dentro de la imagen
- **THEN** falla porque el paquete no está instalado

#### Scenario: Catálogo en la imagen
- **GIVEN** un `.env` con la API key del modelo primario
- **WHEN** se arranca el contenedor y se lanza la ingesta de `presupuestos_json`
- **THEN** el job termina `completed` con `documents_count = 6`

### Requirement: Contexto de build en lista blanca
El repositorio SHALL incluir un `.dockerignore` que excluya todo por defecto y solo permita `pyproject.toml`, `uv.lock`, `app/` y `data/` (sin `__pycache__`), de modo que `.env` y cualquier fichero nuevo no entren en el contexto de build.

#### Scenario: .env fuera de la imagen
- **GIVEN** un `.env` con API keys en la raíz del repositorio
- **WHEN** se construye la imagen
- **THEN** el fichero `.env` no existe dentro de la imagen

#### Scenario: Scripts fuera de la imagen
- **WHEN** se construye la imagen
- **THEN** `scripts/`, `tests/` y `evals/` no existen dentro de ella

### Requirement: docker-compose con Redis
El repositorio SHALL incluir un `docker-compose.yml` con dos servicios: `api` (construida con el `Dockerfile`, configuración desde `env_file: .env` y `REDIS_URL` apuntando al servicio `redis`, que prevalece sobre `.env`) y `redis` (imagen con versión fijada, sin persistencia en disco, con healthcheck). `api` MUST esperar a que `redis` esté sano. Los puertos publicados MUST estar ligados a `127.0.0.1`. Streamlit MUST NOT formar parte del compose.

#### Scenario: Arranque completo
- **GIVEN** un `.env` con la API key del modelo primario
- **WHEN** se ejecuta `docker compose up`
- **THEN** `GET http://localhost:8000/health` responde 200 con `cache = "ok"`

#### Scenario: Caché sin persistencia
- **GIVEN** respuestas guardadas en la caché del compose
- **WHEN** se reinicia el servicio `redis`
- **THEN** la caché está vacía

#### Scenario: Puertos locales
- **WHEN** se inspecciona `docker compose config`
- **THEN** los puertos publicados de `api` (8000) y `redis` (6379) están ligados a `127.0.0.1`

