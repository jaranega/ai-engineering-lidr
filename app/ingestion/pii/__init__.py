"""Consistent pseudonymization of personal data with Presidio + spaCy + Faker (design D11).

- `analyzer`: `build_analyzer`, Presidio wired to a Spanish spaCy model, without
  implicit network (no model download, no public suffix list download).
- `recognizers`: `BUDGET_ID` and `CLIENT_CODE` pattern recognizers (`DOMAIN_ID_ENTITIES`,
  which win every overlap).
- `pseudonymizer`: `ConsistentPseudonymizer`, salted HMAC + `MappingStore`, so the same
  value always gets the same pseudonym and the original is never stored; leftovers of
  clipped or overlapped spans are analyzed again, never dropped unseen.
- `mapping_store`: the `MappingStore` protocol and `InMemoryMappingStore` (with
  `contains` and `forget`), unique pseudonyms per entity type and
  `PseudonymPoolExhaustedError`.

Needs the `data` dependency group, which the API image does not install: only tests and
`scripts/` import this package. It imports nothing from `app` outside itself (no
`app.config`: salt, locale and model are explicit parameters) and logs nothing.
"""

from app.ingestion.pii.analyzer import (
    DEFAULT_SPACY_MODEL,
    SpacyModelNotInstalledError,
    build_analyzer,
)
from app.ingestion.pii.mapping_store import (
    InMemoryMappingStore,
    MappingStore,
    PseudonymPoolExhaustedError,
)
from app.ingestion.pii.pseudonymizer import (
    DEFAULT_ENTITIES,
    AppliedMapping,
    ConsistentPseudonymizer,
    PseudonymizationResult,
)
from app.ingestion.pii.recognizers import BudgetIdRecognizer, ClientCodeRecognizer

__all__ = [
    "DEFAULT_ENTITIES",
    "DEFAULT_SPACY_MODEL",
    "AppliedMapping",
    "BudgetIdRecognizer",
    "ClientCodeRecognizer",
    "ConsistentPseudonymizer",
    "InMemoryMappingStore",
    "MappingStore",
    "PseudonymPoolExhaustedError",
    "PseudonymizationResult",
    "SpacyModelNotInstalledError",
    "build_analyzer",
]
