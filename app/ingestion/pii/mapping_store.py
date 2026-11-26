"""Where pseudonyms live: `MappingStore` and its in-memory implementation (design D11).

A mapping links `(entity_type, original_hash)` to a pseudonym. The key is the salted HMAC
of the original value, never the value itself: the store can be audited and shared
without holding personal data. Deleting a mapping (`forget`) breaks the link for good
(GDPR art. 17): the next occurrence of that value gets a new pseudonym.

S08 adds a persistent implementation behind the same `Protocol` (a unique constraint on
the key handles concurrency there); nothing that uses the store changes.
"""

from collections.abc import Callable
from typing import Protocol, runtime_checkable


@runtime_checkable
class MappingStore(Protocol):
    """Pseudonym mappings keyed by entity type and the salted hash of the original."""

    def lookup_or_create(
        self,
        entity_type: str,
        original_hash: str,
        new_pseudonym_factory: Callable[[], str],
    ) -> str:
        """Return the stored pseudonym, calling the factory only when there is none."""
        ...

    def forget(self, entity_type: str, original_hash: str) -> bool:
        """Delete the mapping; `True` if it existed."""
        ...


class InMemoryMappingStore:
    """Dict-backed `MappingStore` for tests and scripts.

    Volatile and not thread-safe: there is no concurrent consumer today.
    """

    def __init__(self) -> None:
        self._mappings: dict[tuple[str, str], str] = {}

    def lookup_or_create(
        self,
        entity_type: str,
        original_hash: str,
        new_pseudonym_factory: Callable[[], str],
    ) -> str:
        key = (entity_type, original_hash)
        pseudonym = self._mappings.get(key)
        if pseudonym is None:
            pseudonym = new_pseudonym_factory()
            self._mappings[key] = pseudonym
        return pseudonym

    def forget(self, entity_type: str, original_hash: str) -> bool:
        return self._mappings.pop((entity_type, original_hash), None) is not None
