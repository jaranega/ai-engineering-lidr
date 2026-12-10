"""Cleaning and validation of the budget records with pandas + pandera (design D10).

Two passes with separate responsibilities:

- `clean_budget_records` shapes the raw JSON records (disguised nulls, currency, dates,
  amounts, `content_hash` and the latest-version deduplication rule);
- `validate_with_policy` gatekeeps them with the `BudgetRecord` schema and routes every
  row to valid, quarantined or discarded, with a value-free report.

Needs the `data` dependency group, which the API image does not install: only tests and
`scripts/` import this package. It imports nothing from `app` outside itself.
"""

from app.ingestion.cleaning.budget_records import (
    NULL_PLACEHOLDERS,
    clean_budget_records,
    content_hash,
)
from app.ingestion.cleaning.policy import (
    DISCARD_CHECKS,
    ValidationResult,
    validate_with_policy,
)
from app.ingestion.cleaning.schemas import BudgetRecord

__all__ = [
    "DISCARD_CHECKS",
    "NULL_PLACEHOLDERS",
    "BudgetRecord",
    "ValidationResult",
    "clean_budget_records",
    "content_hash",
    "validate_with_policy",
]
