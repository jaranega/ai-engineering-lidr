"""Consistent pseudonymization: same original value, same pseudonym (design D11).

`ConsistentPseudonymizer.pseudonymize(text)`:

1. Analyzes the text for the requested entity types (`DEFAULT_ENTITIES` when none are
   given: the personal data and domain identifiers, not `ORGANIZATION`, `URL`,
   `DATE_TIME`, `NRP`..., which would only degrade the text).
2. Clips every detected span before its first `:` or newline (dropping trailing spaces,
   and the span if nothing is left): spaCy merges a speaker with its turn
   (`Diego Marín: Hola Laura`), which would erase the `[hh:mm] Speaker:` format.
3. Resolves overlaps: by length, then score, then position and type, a span is kept only
   if it does not overlap one already kept. Presidio only deduplicates within a type; an
   email that also contains a domain or a name would otherwise be replaced twice.
4. Walks the kept spans in document order: computes the HMAC-SHA256 of the original value
   with the salt and asks the `MappingStore` for its pseudonym, generated on first sight.
5. Rebuilds the text by segments (no offset arithmetic over a mutating string).

All generators draw from the instance's Faker RNG, seeded with a constant: two
pseudonymizers with empty stores and the same inputs produce the same pseudonyms.
Consistency comes from the store, not the RNG. Neither the store nor the result holds the
original values (only their salted hashes), and nothing is logged.
"""

import hashlib
import hmac
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from faker import Faker
from presidio_analyzer import AnalyzerEngine, RecognizerResult

from app.ingestion.pii.mapping_store import MappingStore

DEFAULT_ENTITIES: tuple[str, ...] = (
    "PERSON",
    "EMAIL_ADDRESS",
    "LOCATION",
    "PHONE_NUMBER",
    "ES_NIF",
    "ES_NIE",
    "IBAN_CODE",
    "BUDGET_ID",
    "CLIENT_CODE",
)
FAKER_SEED = 0
# A detected entity never crosses a speaker separator nor a line break.
_SEPARATOR = re.compile(r"[:\n]")


@dataclass(frozen=True)
class AppliedMapping:
    """One replaced entity; `start`/`end` refer to the original text."""

    entity_type: str
    original_hash: str
    pseudonym: str
    start: int
    end: int


@dataclass(frozen=True)
class PseudonymizationResult:
    pseudonymized_text: str
    applied: list[AppliedMapping]


@dataclass(frozen=True)
class _Span:
    entity_type: str
    start: int
    end: int
    score: float

    @property
    def length(self) -> int:
        return self.end - self.start

    def overlaps(self, other: "_Span") -> bool:
        return self.start < other.end and other.start < self.end


class ConsistentPseudonymizer:
    """Replaces detected entities with consistent, format-preserving fake values."""

    def __init__(
        self,
        *,
        analyzer: AnalyzerEngine,
        mapping_store: MappingStore,
        salt: str,
        faker_locale: str = "es_ES",
        language: str = "es",
    ) -> None:
        # An HMAC with an empty key is a plain hash: a dictionary of names would reveal it.
        if not salt:
            raise ValueError("salt must not be empty")
        self._analyzer = analyzer
        self._store = mapping_store
        self._salt = salt.encode("utf-8")
        self._language = language
        self._faker = Faker(faker_locale)
        self._faker.seed_instance(FAKER_SEED)
        faker = self._faker
        self._generators: dict[str, Callable[[], str]] = {
            "PERSON": faker.name,
            "EMAIL_ADDRESS": faker.ascii_company_email,
            "LOCATION": faker.city,
            # Same shape as the real identifiers: recognizers and schemas still apply.
            "BUDGET_ID": lambda: (
                f"BUDGET-{faker.random_int(2020, 2029)}-{faker.random_int(0, 9999):04d}"
            ),
            "CLIENT_CODE": lambda: f"CLI-{faker.random_int(0, 9999):04d}",
        }

    def pseudonymize(
        self, text: str, entities: Sequence[str] | None = None
    ) -> PseudonymizationResult:
        """Replace the `entities` found in `text` (`DEFAULT_ENTITIES` when `None`)."""
        requested = DEFAULT_ENTITIES if entities is None else tuple(entities)
        # Presidio reads an empty list as "every entity": nothing requested, nothing to do.
        if not requested:
            return PseudonymizationResult(pseudonymized_text=text, applied=[])
        results = self._analyzer.analyze(
            text=text, language=self._language, entities=list(requested)
        )
        spans = _resolve_overlaps(
            clipped
            for result in results
            if (clipped := _clip_at_separator(text, result)) is not None
        )

        pieces: list[str] = []
        applied: list[AppliedMapping] = []
        cursor = 0
        for span in spans:
            original_hash = self._hash(text[span.start : span.end])
            pseudonym = self._store.lookup_or_create(
                entity_type=span.entity_type,
                original_hash=original_hash,
                new_pseudonym_factory=self._generators.get(span.entity_type, self._redacted),
            )
            pieces.append(text[cursor : span.start])
            pieces.append(pseudonym)
            cursor = span.end
            applied.append(
                AppliedMapping(
                    entity_type=span.entity_type,
                    original_hash=original_hash,
                    pseudonym=pseudonym,
                    start=span.start,
                    end=span.end,
                )
            )
        pieces.append(text[cursor:])
        return PseudonymizationResult(pseudonymized_text="".join(pieces), applied=applied)

    def _hash(self, value: str) -> str:
        return hmac.new(self._salt, value.encode("utf-8"), hashlib.sha256).hexdigest()

    def _redacted(self) -> str:
        return f"REDACTED-{self._faker.hexify('^^^^^^^^')}"


def _clip_at_separator(text: str, result: RecognizerResult) -> _Span | None:
    """Cut a detected span before its first `:` or newline, without trailing spaces."""
    start, end = int(result.start), int(result.end)
    separator = _SEPARATOR.search(text, start, end)
    if separator is not None:
        end = separator.start()
        while end > start and text[end - 1].isspace():
            end -= 1
    if end <= start:
        return None
    return _Span(entity_type=result.entity_type, start=start, end=end, score=float(result.score))


def _resolve_overlaps(spans: Iterable[_Span]) -> list[_Span]:
    """Keep the longest (then highest-scoring) of overlapping spans, in document order."""
    ranked = sorted(spans, key=lambda s: (-s.length, -s.score, s.start, s.entity_type))
    kept: list[_Span] = []
    for span in ranked:
        if not any(span.overlaps(other) for other in kept):
            kept.append(span)
    return sorted(kept, key=lambda s: s.start)
