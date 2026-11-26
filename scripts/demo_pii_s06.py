"""S06 demo: pseudonymize a seed transcript (spec `pii-pseudonymization` / "Demo").

Usage::

    uv run python scripts/demo_pii_s06.py
    PSEUDONYM_HASH_SALT=my-secret uv run python scripts/demo_pii_s06.py

Runs `ConsistentPseudonymizer` (Spanish Presidio analyzer + `InMemoryMappingStore`) over
`data/seed/transcripts/transcripcion_2025-02-03_betanorte.txt` and prints the first 400
characters of the pseudonymized text and the applied mappings as (type, pseudonym) pairs:
never an original value, its hash nor the salt.

The salt comes from `PSEUDONYM_HASH_SALT` or, if unset or empty, from a fixed demo salt.
The script reads neither `app.config` nor `.env`. Needs the `data` dependency group
(`uv sync`, which installs `es_core_news_md`); no API keys nor network.
"""

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# `uv run python scripts/...` puts `scripts/` first on `sys.path`; `app` lives at the root.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.ingestion.pii import (  # noqa: E402
    ConsistentPseudonymizer,
    InMemoryMappingStore,
    SpacyModelNotInstalledError,
    build_analyzer,
)

TRANSCRIPT = REPO_ROOT / "data" / "seed" / "transcripts" / "transcripcion_2025-02-03_betanorte.txt"
SALT_ENV_VAR = "PSEUDONYM_HASH_SALT"
DEMO_SALT = "s06-demo-salt-not-for-production"
PREVIEW_CHARS = 400


def main() -> int:
    if not TRANSCRIPT.is_file():
        print(f"error: transcript not found: {TRANSCRIPT}", file=sys.stderr)
        return 1

    env_salt = os.environ.get(SALT_ENV_VAR)
    try:
        analyzer = build_analyzer()
    except SpacyModelNotInstalledError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    pseudonymizer = ConsistentPseudonymizer(
        analyzer=analyzer,
        mapping_store=InMemoryMappingStore(),
        salt=env_salt or DEMO_SALT,
    )
    result = pseudonymizer.pseudonymize(TRANSCRIPT.read_text(encoding="utf-8-sig"))

    salt_source = f"${SALT_ENV_VAR}" if env_salt else f"demo salt (set {SALT_ENV_VAR})"
    print(f"Transcript: {TRANSCRIPT.name}")
    print(f"Salt: {salt_source}")
    print(f"\n--- Pseudonymized text (first {PREVIEW_CHARS} characters) ---")
    print(result.pseudonymized_text[:PREVIEW_CHARS])
    print(f"\n--- Applied mappings ({len(result.applied)}, document order) ---")
    for mapping in result.applied:
        print(f"  {mapping.entity_type:<14} -> {mapping.pseudonym}")
    print("\nThe same original value always gets the same pseudonym (salted HMAC + store).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
