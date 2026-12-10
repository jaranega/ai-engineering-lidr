"""Presidio recognizers for the project's own identifiers (spec `pii-pseudonymization`).

Presidio knows names, emails or IBANs, but not the domain identifiers that link a text to
a client: `BUDGET-YYYY-NNNN` budgets and `CLI-NNNN` client codes. Both are exact patterns
with a high score (0.95), and the pseudonymizer gives `DOMAIN_ID_ENTITIES` priority over
any other entity when spans overlap, whatever their length or score (fix change D2): spaCy
tags `BUDGET-2024-0005` as `LOCATION` or `CLI-0288` as `PERSON`, and may also return a
longer span that swallows the identifier (`presupuesto BUDGET-2024-0002`).
"""

from presidio_analyzer import Pattern, PatternRecognizer

BUDGET_ID_ENTITY = "BUDGET_ID"
CLIENT_CODE_ENTITY = "CLIENT_CODE"
# Win every overlap in the pseudonymizer (fix change D2).
DOMAIN_ID_ENTITIES: frozenset[str] = frozenset({BUDGET_ID_ENTITY, CLIENT_CODE_ENTITY})
BUDGET_ID_REGEX = r"\bBUDGET-\d{4}-\d{4}\b"
CLIENT_CODE_REGEX = r"\bCLI-\d{4}\b"
DOMAIN_ID_SCORE = 0.95
RECOGNIZER_LANGUAGE = "es"


class BudgetIdRecognizer(PatternRecognizer):
    """Detects `BUDGET-YYYY-NNNN` budget identifiers as `BUDGET_ID`."""

    def __init__(self) -> None:
        super().__init__(
            supported_entity=BUDGET_ID_ENTITY,
            name="BudgetIdRecognizer",
            patterns=[Pattern(name="budget_id", regex=BUDGET_ID_REGEX, score=DOMAIN_ID_SCORE)],
            supported_language=RECOGNIZER_LANGUAGE,
        )


class ClientCodeRecognizer(PatternRecognizer):
    """Detects `CLI-NNNN` client codes as `CLIENT_CODE`."""

    def __init__(self) -> None:
        super().__init__(
            supported_entity=CLIENT_CODE_ENTITY,
            name="ClientCodeRecognizer",
            patterns=[Pattern(name="client_code", regex=CLIENT_CODE_REGEX, score=DOMAIN_ID_SCORE)],
            supported_language=RECOGNIZER_LANGUAGE,
        )
