"""S07 embedding pipeline: JSON budgets -> structural chunks -> OpenAI embeddings.

In memory only: nothing is persisted and nothing is searched (S08 adds pgvector).
Modules: `schemas` (models and vector-contract constants), `chunker` (one chunk per
component, offline tiktoken), `embedder` (the only `openai` import), `similarity`
(stdlib cosine), `service` (the use case behind the HTTP API) and `compare` (CLI).

This file imports nothing on purpose: `python -m app.embedding_pipeline.compare` must not
load `compare` twice (runpy warns when the package already imported it).
"""
