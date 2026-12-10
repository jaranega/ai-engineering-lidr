"""Consistent pseudonymization: same original value, same pseudonym (design D11).

`ConsistentPseudonymizer.pseudonymize(text)`:

1. Detects entities in a region of the text (the whole text first) for the requested
   entity types (`DEFAULT_ENTITIES` when none are given: the personal data and domain
   identifiers, not `ORGANIZATION`, `URL`, `DATE_TIME`, `NRP`..., which would only
   degrade the text). Offsets are shifted back to the full text.
2. Clips every detected span before its first `:` or newline (dropping trailing spaces,
   and the span if nothing is left): spaCy merges a speaker with its turn
   (`Diego Marín: Hola Laura`), which would erase the `[hh:mm] Speaker:` format. What
   follows the separator, up to the end of the span, is a *leftover*.
3. Resolves overlaps: domain identifiers (`DOMAIN_ID_ENTITIES`) first, then by length,
   score, position and type, a span is kept only if it does not overlap one already
   kept. Presidio only deduplicates within a type; an email that also contains a domain
   or a name would otherwise be replaced twice. The parts of a losing span not covered by
   any kept span are leftovers too.
4. Leftovers are never dropped unseen (fix change D1): overlapping or adjacent ones are
   merged, kept spans are cut out, edge whitespace is stripped, empty ones are dropped,
   and each one is analyzed again as a region (back to step 1), so `Laura` in
   `Diego Marín: Hola Laura` is replaced too. Every leftover is strictly shorter than its
   region, but the recursion is still capped at `MAX_REANALYSIS_DEPTH` re-analyses:
   beyond it, each leftover is replaced whole as the entity type it came from (fail
   closed: over-redact rather than leak).
5. Walks the resulting spans in document order: computes the HMAC-SHA256 of the original
   value with the salt and asks the `MappingStore` for its pseudonym, generated on first
   sight. The store keeps pseudonyms unique per entity type, and the generator discards a
   candidate whose HMAC is the current original's or a stored original's of that type, so
   a fake `CLI-0078` is never a real, already seen `CLI-0078` (fix change D3). Both loops
   are capped at `MAX_PSEUDONYM_ATTEMPTS`, then `PseudonymPoolExhaustedError`.
6. Rebuilds the text by segments (no offset arithmetic over a mutating string).

All generators draw from the instance's Faker RNG, seeded with `faker_seed` (`FAKER_SEED`
by default; `None` leaves it unseeded): two pseudonymizers with the same seed, empty
stores and the same inputs produce the same pseudonyms. Consistency comes from the store,
not the RNG. Neither the store nor the result holds the original values (only their
salted hashes), and nothing is logged.

Known limitation: a pseudonym already emitted can still match an original value that
shows up *later* (small pools such as `CLI-NNNN` make it possible). Preventing it would
require knowing every original in advance.
"""

import hashlib
import hmac
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from faker import Faker
from presidio_analyzer import AnalyzerEngine

from app.ingestion.pii.mapping_store import (
    MAX_PSEUDONYM_ATTEMPTS,
    MappingStore,
    PseudonymPoolExhaustedError,
)
from app.ingestion.pii.recognizers import DOMAIN_ID_ENTITIES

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
# Re-analysis levels of leftovers before failing closed (fix change D1).
MAX_REANALYSIS_DEPTH = 4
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


@dataclass(frozen=True)
class _Leftover:
    """Detected text left out of a kept span; `origin` is the detection it came from."""

    start: int
    end: int
    origin: _Span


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
        faker_seed: int | None = FAKER_SEED,
    ) -> None:
        # An HMAC with an empty key is a plain hash: a dictionary of names would reveal it.
        if not salt:
            raise ValueError("salt must not be empty")
        self._analyzer = analyzer
        self._store = mapping_store
        self._salt = salt.encode("utf-8")
        self._language = language
        self._faker = Faker(faker_locale)
        if faker_seed is not None:
            self._faker.seed_instance(faker_seed)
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
        spans = sorted(
            self._detect(text, 0, len(text), list(requested), depth=0), key=lambda s: s.start
        )

        pieces: list[str] = []
        applied: list[AppliedMapping] = []
        cursor = 0
        for span in spans:
            original_hash = self._hash(text[span.start : span.end])
            pseudonym = self._store.lookup_or_create(
                entity_type=span.entity_type,
                original_hash=original_hash,
                new_pseudonym_factory=self._pseudonym_factory(span.entity_type, original_hash),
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

    def _detect(
        self, text: str, start: int, end: int, entities: list[str], depth: int
    ) -> list[_Span]:
        """Spans to replace in `text[start:end]`, with offsets into `text` (steps 1-4).

        The spans never overlap each other; their order is not defined.
        """
        results = self._analyzer.analyze(
            text=text[start:end], language=self._language, entities=entities
        )
        candidates: list[_Span] = []
        leftovers: list[_Leftover] = []
        for result in results:
            detected = _Span(
                entity_type=result.entity_type,
                start=start + int(result.start),
                end=start + int(result.end),
                score=float(result.score),
            )
            candidate, after_separator = _clip_at_separator(text, detected)
            if candidate is not None:
                candidates.append(candidate)
            if after_separator is not None:
                leftovers.append(after_separator)
        kept, losers = _resolve_overlaps(candidates)
        leftovers.extend(_Leftover(start=s.start, end=s.end, origin=s) for s in losers)

        spans = list(kept)
        for region in _leftover_regions(text, leftovers, kept):
            if depth >= MAX_REANALYSIS_DEPTH:
                # Fail closed: replace the whole leftover rather than leave it unseen.
                spans.append(replace(region.origin, start=region.start, end=region.end))
            else:
                spans.extend(self._detect(text, region.start, region.end, entities, depth + 1))
        return spans

    def _pseudonym_factory(self, entity_type: str, original_hash: str) -> Callable[[], str]:
        """The generator of `entity_type`, skipping candidates that are a known original.

        A candidate is discarded if its HMAC is the current original's or that of an
        original already stored for the type; after `MAX_PSEUDONYM_ATTEMPTS` candidates,
        `PseudonymPoolExhaustedError`. The store then rejects pseudonyms already in use.
        """
        generate = self._generators.get(entity_type, self._redacted)

        def factory() -> str:
            for _ in range(MAX_PSEUDONYM_ATTEMPTS):
                candidate = generate()
                candidate_hash = self._hash(candidate)
                if candidate_hash != original_hash and not self._store.contains(
                    entity_type, candidate_hash
                ):
                    return candidate
            raise PseudonymPoolExhaustedError(entity_type)

        return factory

    def _hash(self, value: str) -> str:
        return hmac.new(self._salt, value.encode("utf-8"), hashlib.sha256).hexdigest()

    def _redacted(self) -> str:
        return f"REDACTED-{self._faker.hexify('^^^^^^^^')}"


def _rank(span: _Span) -> tuple[bool, int, float, int, str]:
    """Overlap ranking, best first: domain identifier, length, score, position, type."""
    return (
        span.entity_type not in DOMAIN_ID_ENTITIES,
        -span.length,
        -span.score,
        span.start,
        span.entity_type,
    )


def _clip_at_separator(text: str, detected: _Span) -> tuple[_Span | None, _Leftover | None]:
    """Cut a detected span before its first `:` or newline, without trailing spaces.

    Returns the clipped candidate (`None` if nothing is left) and the leftover after the
    separator, up to the end of the detected span (`None` if there is no separator or
    nothing follows it).
    """
    separator = _SEPARATOR.search(text, detected.start, detected.end)
    if separator is None:
        return detected, None
    end = separator.start()
    while end > detected.start and text[end - 1].isspace():
        end -= 1
    candidate = replace(detected, end=end) if end > detected.start else None
    leftover = (
        _Leftover(start=separator.end(), end=detected.end, origin=detected)
        if separator.end() < detected.end
        else None
    )
    return candidate, leftover


def _resolve_overlaps(spans: Iterable[_Span]) -> tuple[list[_Span], list[_Span]]:
    """Split spans into kept (no two overlap, in document order) and losers, by `_rank`."""
    kept: list[_Span] = []
    losers: list[_Span] = []
    for span in sorted(spans, key=_rank):
        if any(span.overlaps(other) for other in kept):
            losers.append(span)
        else:
            kept.append(span)
    return sorted(kept, key=lambda s: s.start), losers


def _leftover_regions(
    text: str, leftovers: Iterable[_Leftover], kept: Sequence[_Span]
) -> list[_Leftover]:
    """Regions to analyze again: merged leftovers minus kept spans, without edge spaces.

    Overlapping or adjacent leftovers merge into one, whose `origin` is the best ranked of
    theirs (the entity type used if the region has to fail closed).
    """
    merged: list[_Leftover] = []
    for leftover in sorted(leftovers, key=lambda lo: (lo.start, lo.end)):
        if merged and leftover.start <= merged[-1].end:
            last = merged[-1]
            merged[-1] = _Leftover(
                start=last.start,
                end=max(last.end, leftover.end),
                origin=min(last.origin, leftover.origin, key=_rank),
            )
        else:
            merged.append(leftover)

    regions: list[_Leftover] = []
    for leftover in merged:
        for start, end in _subtract(leftover.start, leftover.end, kept):
            while start < end and text[start].isspace():
                start += 1
            while end > start and text[end - 1].isspace():
                end -= 1
            if start < end:
                regions.append(_Leftover(start=start, end=end, origin=leftover.origin))
    return regions


def _subtract(start: int, end: int, spans: Sequence[_Span]) -> list[tuple[int, int]]:
    """The parts of `[start, end)` not covered by `spans` (sorted by start)."""
    pieces: list[tuple[int, int]] = []
    cursor = start
    for span in spans:
        if span.end <= cursor or span.start >= end:
            continue
        if span.start > cursor:
            pieces.append((cursor, span.start))
        cursor = max(cursor, span.end)
    if cursor < end:
        pieces.append((cursor, end))
    return pieces
