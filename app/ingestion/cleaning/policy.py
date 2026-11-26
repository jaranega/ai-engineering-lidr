"""Validation policy: valid / quarantined / discarded (design D10, spec `data-cleaning`).

`validate_with_policy` validates every row at once (`lazy=True`) against `BudgetRecord`
and routes each failing row by the *base name* of the failed check (the text before `(`,
since pandera appends the arguments, e.g. `isin(['EUR', 'USD', 'GBP'])`):

- **discarded**: structural failures, the row is wrong (`DISCARD_CHECKS`: pattern, set
  membership and range checks);
- **quarantined**: recoverable after an owner's review (`not_nullable`, a missing
  column) and, to be safe, any failure this policy does not know (e.g. a dtype).

A failure without a row (a missing column, a column-level dtype) applies to every row and
quarantines all of them. When a row has failures of both kinds, discarding wins.

The `report` is JSON-serializable and never contains values: only counters and the number
of failures per `"<column>.<check>"` (`"schema.<check>"` when pandera gives no column).
Pure function: no I/O and no logging.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Any

import pandas as pd
from pandera.errors import SchemaErrors

from app.ingestion.cleaning.schemas import BudgetRecord

DISCARD_CHECKS = frozenset(
    {
        "str_matches",
        "isin",
        "greater_than_or_equal_to",
        "less_than_or_equal_to",
        "in_range",
    }
)
# Documented for readers: any check outside `DISCARD_CHECKS` also goes to quarantine.
QUARANTINE_CHECKS = frozenset({"not_nullable", "column_in_dataframe"})

SCHEMA_LEVEL_KEY = "schema"
SCHEMA_CONTEXT = "DataFrameSchema"
UNKNOWN_CHECK = "unknown"


@dataclass(frozen=True)
class ValidationResult:
    """Three disjoint partitions of the input rows, with every cleaned column kept."""

    valid: pd.DataFrame
    quarantined: pd.DataFrame
    discarded: pd.DataFrame
    report: dict[str, Any]


def validate_with_policy(df: pd.DataFrame) -> ValidationResult:
    """Validate `df` with `BudgetRecord` and split it into valid / quarantined / discarded.

    The partitions are slices of `df` (original index labels and all columns), so the index
    must be unique; `clean_budget_records` guarantees it. Raises `ValueError` otherwise.
    """
    if not df.index.is_unique:
        raise ValueError("validate_with_policy needs a DataFrame with a unique index")
    if len(df) == 0:
        return ValidationResult(
            valid=df.copy(),
            quarantined=df.copy(),
            discarded=df.copy(),
            report=_report(rows=0, valid=0, quarantined=0, discarded=0, failures=Counter()),
        )

    try:
        BudgetRecord.validate(df, lazy=True)
    except SchemaErrors as err:
        failure_cases = err.failure_cases
    else:
        failure_cases = None

    to_discard: set[Any] = set()
    to_quarantine: set[Any] = set()
    quarantine_all = False
    failures: Counter[str] = Counter()
    if failure_cases is not None:
        cases = failure_cases[["schema_context", "column", "check", "index"]]
        for context, column, check, index in cases.itertuples(index=False, name=None):
            check_name = _check_base_name(check)
            failures[f"{_column_key(context, column)}.{check_name}"] += 1
            if _is_null(index):
                quarantine_all = True
            elif check_name in DISCARD_CHECKS:
                to_discard.add(index)
            else:
                to_quarantine.add(index)

    discard_mask = df.index.isin(list(to_discard))
    if quarantine_all:
        quarantine_mask = ~discard_mask
    else:
        quarantine_mask = df.index.isin(list(to_quarantine)) & ~discard_mask
    valid_mask = ~(discard_mask | quarantine_mask)

    return ValidationResult(
        valid=df.loc[valid_mask].copy(),
        quarantined=df.loc[quarantine_mask].copy(),
        discarded=df.loc[discard_mask].copy(),
        report=_report(
            rows=len(df),
            valid=int(valid_mask.sum()),
            quarantined=int(quarantine_mask.sum()),
            discarded=int(discard_mask.sum()),
            failures=failures,
        ),
    )


def _report(
    *, rows: int, valid: int, quarantined: int, discarded: int, failures: Counter[str]
) -> dict[str, Any]:
    return {
        "input_rows": rows,
        "valid_rows": valid,
        "quarantined_rows": quarantined,
        "discarded_rows": discarded,
        "failures_by_check": {key: int(count) for key, count in sorted(failures.items())},
    }


def _check_base_name(check: object) -> str:
    if _is_null(check):
        return UNKNOWN_CHECK
    return str(check).split("(", 1)[0].strip() or UNKNOWN_CHECK


def _column_key(context: object, column: object) -> str:
    # Schema-level failures (e.g. a missing column) carry no column, or the schema's name.
    if context == SCHEMA_CONTEXT or _is_null(column):
        return SCHEMA_LEVEL_KEY
    return str(column)


def _is_null(value: object) -> bool:
    return value is None or (pd.api.types.is_scalar(value) and bool(pd.isna(value)))
