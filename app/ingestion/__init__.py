"""Data ingestion (S06 live session): catalog, extraction to `Document`, cleaning and PII.

Subpackages and modules:

- `catalog`: the versioned source catalog (code, not documentation) and its CLIs.
- `documents`, `loaders`, `parsers`: raw bytes to the common `Document` contract.
- `jobs`, `orchestrator`, `service`: the in-memory ingestion jobs behind the HTTP API.
- `architecture`: the CAG / Hybrid / RAG decision as an offline CLI.
- `cleaning` (pandas + pandera) and `pii` (Presidio + spaCy + Faker): used only by tests
  and scripts; their libraries live in the `data` dependency group, outside the image.

This module never imports its subpackages: importing `app.ingestion.<anything>` must not
pull `cleaning` or `pii` (the API image does not install them), and nothing here imports
`fastapi`, `app.services`, `app.prompts` nor any LLM SDK. Only `service` reads `app.config`.
"""
