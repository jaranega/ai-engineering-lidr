# Sanity check del pipeline de embeddings (S07)

- **Modelo:** `text-embedding-3-small`, 1536 dimensiones, con el SDK de OpenAI.
- **Fecha de la ejecución:** 2026-12-10.
- **Llamadas reales:** ejecutadas con la aprobación explícita del usuario. Nunca se ejecutan en CI.

## Similitud coseno de las tres parejas del enunciado

Cada pareja se ejecutó con la CLI, fuera de Docker:

```bash
uv run python scripts/compare.py --text-a "<texto A>" --text-b "<texto B>"
```

Dentro del contenedor, el equivalente es `docker compose exec api python -m app.embedding_pipeline.compare --text-a "..." --text-b "..."`. Los valores son los que imprime la CLI (`Cosine similarity: 0.xxxx`).

| Pareja | Texto A | Texto B | Similitud | Expectativa | ¿Se cumple? |
|---|---|---|---|---|---|
| A, cercanos | OAuth 2.0 authentication backend with JWT tokens for fintech mobile app | Authorization service using JSON Web Tokens for a banking application | 0.5957 | > 0.6 | No, por poco (queda 0,004 por debajo) |
| B, sin relación | OAuth 2.0 authentication backend with JWT tokens for fintech mobile app | Database migration from MySQL to PostgreSQL with zero downtime | 0.1919 | < 0.4 | Sí |
| C, genéricos | Backend services | API development | 0.5407 | Sin expectativa fija | — |

## Comentario

Los valores encajan con la intuición en lo que importa, el orden: A no llega por muy poco al umbral orientativo de 0,6, pero la pareja cercana (0,60) triplica a la no relacionada (0,19), y esa separación es la que demuestra que el pipeline discrimina.
Es conocido que los modelos `text-embedding-3` dan similitudes coseno en un rango más comprimido que los modelos anteriores, así que los umbrales absolutos son orientativos y lo que cuenta es la ordenación relativa.
La pareja C, dos textos cortos y genéricos, puntúa casi como A (0,54): sin más contexto, un texto corto y genérico es ambiguo y se parece a muchas cosas.
Eso es lo que justifica la cabecera de contexto del chunker: cada componente se embebe con el resumen del proyecto, el sector, el año y la tecnología, no solo con su nombre.

## Prueba manual del endpoint

El mismo día se llamó a `POST /api/v1/embeddings/ingest` con el sample completo (`data/budgets_sample.json` dentro de `{"budgets": [...]}`, como en el ejemplo del README):

- Respuesta **200** con **52 chunks**, todos con vectores de **1536 dimensiones**.
- `stats`: `total_budgets` = 15, `total_chunks` = 52, `total_tokens` = 4126 y `estimated_cost_usd` = 0.00008252 (unos 0,00008 USD, al precio de lista de 0,02 USD por millón de tokens).
