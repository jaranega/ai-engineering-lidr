"""Reparable cleaning of the raw budget records (design D10, spec `data-cleaning`).

`clean_budget_records` receives the budgets as parsed from their JSON files (not the
markdown of the ingested `Document`s) and returns a flat pandas `DataFrame`. It shapes the
data so that validation (`policy.validate_with_policy`) can judge it row by row; it never
drops a row because a value is wrong, only because it is an older version of a budget.

Steps, in order:

1. **Disguised nulls**: in `client_name`, `contact`, `contact_email` and `notes`, the
   strings of `NULL_PLACEHOLDERS` (compared after `strip()`) become null.
2. **Currency**: `currency` is upper-cased. Unsupported currencies stay: validation
   discards them.
3. **Dates**: `signed_at` accepts exactly two formats, ISO `2024-05-02` and Spanish
   `12/03/2024`, each parsed with an explicit format so the result never depends on the
   order of the rows. Anything else (other separators, a time, a zone, a non-string,
   a date outside the `datetime64[ns]` range) becomes `NaT`.
4. **Amounts**: `total_amount` becomes `float64`; what cannot be converted becomes `NaN`.
5. **Duplicates**: `content_hash` (SHA-256 of the canonical JSON of the cleaned row,
   without its null keys) is added, and then the business rule below keeps one row per
   `budget_id`.

**Business rule (deduplication).** A budget can be re-issued under the same `budget_id`
(e.g. `BUDGET-2024-0005-v1.json` and `-v2.json`). Only the version with the most recent
`signed_at` is kept; rows whose date is null rank below any dated row, and among rows with
the same date the last one in the input wins. Rows without `budget_id` are never
deduplicated against each other: they are all kept and validation quarantines them.

Pure function: no I/O and no logging (spec `observability`), and the input records are
never mutated (nested lists such as `phases` are shared, never modified).
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
import pandas as pd

NULL_PLACEHOLDER_COLUMNS = ("client_name", "contact", "contact_email", "notes")
NULL_PLACEHOLDERS = frozenset({"TBD", "N/A", "n/a", "tbd", "null", "None", "-", ""})

ISO_DATE_FORMAT = "%Y-%m-%d"
SPANISH_DATE_FORMAT = "%d/%m/%Y"
DATE_FORMATS = (ISO_DATE_FORMAT, SPANISH_DATE_FORMAT)
CANONICAL_DATE_FORMAT = "%Y-%m-%d"

CONTENT_HASH_COLUMN = "content_hash"

# Whole days representable as `datetime64[ns]` (1677-09-21 00:12:43 .. 2262-04-11 23:47:16).
_NS_FIRST_DAY = pd.Timestamp("1677-09-22")
_NS_LAST_DAY = pd.Timestamp("2262-04-11")


def clean_budget_records(records: Iterable[Mapping[str, Any]]) -> pd.DataFrame:
    """Clean the raw budget records into a flat `DataFrame` with a 0-based index.

    The columns are the union of the records' keys plus `content_hash`. An empty input
    returns an empty `DataFrame`.
    """
    rows = [dict(record) for record in records]
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)

    for column in NULL_PLACEHOLDER_COLUMNS:
        if column in df.columns:
            df[column] = df[column].mask(df[column].map(_is_null_placeholder).astype(bool))

    if "currency" in df.columns:
        # Only strings are upper-cased: any other value reaches validation unchanged.
        df["currency"] = df["currency"].map(_upper_if_str)

    if "signed_at" in df.columns:
        df["signed_at"] = parse_signed_at(df["signed_at"])

    if "total_amount" in df.columns:
        df["total_amount"] = pd.to_numeric(df["total_amount"], errors="coerce").astype("float64")

    df[CONTENT_HASH_COLUMN] = [content_hash(row) for row in df.to_dict(orient="records")]

    if "budget_id" in df.columns:
        df = _keep_latest_per_budget(df)
    return df.reset_index(drop=True)


def parse_signed_at(raw: pd.Series) -> pd.Series:
    """Parse ISO and `dd/mm/yyyy` dates into `datetime64[ns]`, anything else into `NaT`.

    Each format is parsed on its own with `errors="coerce"`; the two never match the same
    string (different separators), so combining them does not depend on the row order.
    Only strings are parsed (stripped): pandas would read numbers as epochs in the future.
    """
    text = raw.map(lambda value: value.strip() if isinstance(value, str) else None).astype(object)
    parsed = [_to_ns(pd.to_datetime(text, format=fmt, errors="coerce")) for fmt in DATE_FORMATS]
    result = parsed[0]
    for other in parsed[1:]:
        result = result.fillna(other)
    return result


def content_hash(row: Mapping[str, Any]) -> str:
    """SHA-256 (hex) of the canonical JSON of a cleaned row.

    Canonical form: sorted keys, compact separators, UTF-8 without escaping; timestamps as
    `YYYY-MM-DD` and numpy scalars as Python values, recursively. Keys whose value is null
    (`None`, `NaN`, `NA`, `NaT`) are left out, so a null and an absent key hash alike and
    the hash depends only on the record itself, never on the keys other records in the
    same batch add to the `DataFrame`. Nulls inside lists stay as `null` (position
    matters). Any existing `content_hash` key is ignored.
    """
    payload = _canonical(dict(row))
    payload.pop(CONTENT_HASH_COLUMN, None)
    encoded = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _keep_latest_per_budget(df: pd.DataFrame) -> pd.DataFrame:
    """Apply the deduplication business rule (module docstring), preserving input order."""
    has_id = df["budget_id"].notna()
    keyed = df[has_id]
    if "signed_at" in df.columns:
        # Stable sort: equal dates keep their input order, so `keep="last"` picks the last.
        keyed = keyed.sort_values("signed_at", na_position="first", kind="stable")
    latest = keyed.drop_duplicates(subset="budget_id", keep="last").index
    return df[~has_id | df.index.isin(latest)]


def _is_null_placeholder(value: object) -> bool:
    return isinstance(value, str) and value.strip() in NULL_PLACEHOLDERS


def _upper_if_str(value: object) -> object:
    return value.upper() if isinstance(value, str) else value


def _to_ns(parsed: pd.Series) -> pd.Series:
    """Cast to `datetime64[ns]`, turning dates outside its range into `NaT` (no overflow)."""
    in_range = parsed.between(_NS_FIRST_DAY, _NS_LAST_DAY)
    return parsed.where(in_range).astype("datetime64[ns]")


def _is_null(value: Any) -> bool:
    return value is None or (pd.api.types.is_scalar(value) and bool(pd.isna(value)))


def _canonical(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _canonical(item) for key, item in value.items() if not _is_null(item)}
    if isinstance(value, list | tuple):
        return [_canonical(item) for item in value]
    if isinstance(value, np.ndarray):
        return [_canonical(item) for item in value.tolist()]
    if _is_null(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.strftime(CANONICAL_DATE_FORMAT)
    if isinstance(value, np.generic):
        return value.item()
    return value
