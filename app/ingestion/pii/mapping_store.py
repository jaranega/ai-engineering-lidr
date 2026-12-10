"""Where pseudonyms live: `MappingStore` and its in-memory implementation (design D11).

A mapping links `(entity_type, original_hash)` to a pseudonym. The key is the salted HMAC
of the original value, never the value itself: the store can be audited and shared
without holding personal data. Deleting a mapping (`forget`) breaks the link for good
(GDPR art. 17): the next occurrence of that value gets a new pseudonym.

Pseudonyms are unique per entity type (fix change D3): `lookup_or_create` never gives a
new original a pseudonym already in use for its type, and retries the factory up to
`MAX_PSEUDONYM_ATTEMPTS` times before raising `PseudonymPoolExhaustedError`. A forgotten
pseudonym stays in use (retired): texts already emitted use it for the forgotten value,
so handing it to another original would merge two people. Retired pseudonyms are fake
values, not personal data.

S08 adds a persistent implementation behind the same `Protocol` (unique constraints on
the key and on `(entity_type, pseudonym)` handle concurrency there); nothing that uses
the store changes.
"""

from collections.abc import Callable
from typing import Protocol, runtime_checkable

MAX_PSEUDONYM_ATTEMPTS = 100


class PseudonymPoolExhaustedError(RuntimeError):
    """No unused pseudonym after `attempts` tries for `entity_type`.

    The message names only the entity type and the number of attempts: never the original
    value, its hash nor the rejected candidates.
    """

    def __init__(self, entity_type: str, attempts: int = MAX_PSEUDONYM_ATTEMPTS) -> None:
        super().__init__(
            f"no unused pseudonym for entity type '{entity_type}' after {attempts} attempts"
        )
        self.entity_type = entity_type
        self.attempts = attempts


@runtime_checkable
class MappingStore(Protocol):
    """Pseudonym mappings keyed by entity type and the salted hash of the original."""

    def lookup_or_create(
        self,
        entity_type: str,
        original_hash: str,
        new_pseudonym_factory: Callable[[], str],
    ) -> str:
        """Return the stored pseudonym, calling the factory only when there is none.

        A new pseudonym must not be in use for `entity_type` (assigned to another original
        or retired by `forget`): the factory is called again, at most
        `MAX_PSEUDONYM_ATTEMPTS` times in total, then `PseudonymPoolExhaustedError`.
        """
        ...

    def contains(self, entity_type: str, original_hash: str) -> bool:
        """Whether a mapping exists for `(entity_type, original_hash)`."""
        ...

    def forget(self, entity_type: str, original_hash: str) -> bool:
        """Delete the mapping; `True` if it existed. Its pseudonym is never reassigned."""
        ...


class InMemoryMappingStore:
    """Dict-backed `MappingStore` for tests and scripts.

    Volatile and not thread-safe: there is no concurrent consumer today.
    """

    def __init__(self) -> None:
        self._mappings: dict[tuple[str, str], str] = {}
        # Pseudonyms assigned or retired, per entity type: never handed out again.
        self._in_use: dict[str, set[str]] = {}

    def lookup_or_create(
        self,
        entity_type: str,
        original_hash: str,
        new_pseudonym_factory: Callable[[], str],
    ) -> str:
        key = (entity_type, original_hash)
        pseudonym = self._mappings.get(key)
        if pseudonym is not None:
            return pseudonym
        in_use = self._in_use.setdefault(entity_type, set())
        for _ in range(MAX_PSEUDONYM_ATTEMPTS):
            candidate = new_pseudonym_factory()
            if candidate not in in_use:
                in_use.add(candidate)
                self._mappings[key] = candidate
                return candidate
        raise PseudonymPoolExhaustedError(entity_type)

    def contains(self, entity_type: str, original_hash: str) -> bool:
        return (entity_type, original_hash) in self._mappings

    def forget(self, entity_type: str, original_hash: str) -> bool:
        # The pseudonym stays in `_in_use` (retired).
        return self._mappings.pop((entity_type, original_hash), None) is not None
