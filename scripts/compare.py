"""S07 CLI: cosine similarity between the embeddings of two texts.

Usage::

    uv run python scripts/compare.py --text-a "..." --text-b "..."

Thin wrapper over `app.embedding_pipeline.compare` (same arguments, output and exit
codes). Inside the container `scripts/` is not available: use
`docker compose exec api python -m app.embedding_pipeline.compare --text-a ... --text-b ...`.
Makes two real (billed) embedding calls and needs `OPENAI_API_KEY`.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# `uv run python scripts/...` puts `scripts/` first on `sys.path`; `app` lives at the root.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.embedding_pipeline.compare import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
