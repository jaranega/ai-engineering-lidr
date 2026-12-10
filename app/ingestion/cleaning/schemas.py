"""pandera schema of the flat, cleaned budget record (design D10, spec `data-cleaning`).

pandera >= 0.24 API: `import pandera.pandas`, not the deprecated top-level `pandera`.

- `strict="filter"`: columns the schema does not declare (`phases`, `contact`, `notes`,
  `content_hash`...) never fail validation, while a declared column that is missing still
  fails (`column_in_dataframe`) and the dtypes are still checked. The notes' `strict=True`
  would report every extra column as a row-less failure.
- `coerce=False`: validating is not repairing; repairs belong to `budget_records`.
"""

from pandera.pandas import Check, Column, DataFrameSchema

BUDGET_ID_PATTERN = r"^BUDGET-\d{4}-\d{4}$"
CLIENT_CODE_PATTERN = r"^CLI-\d{4}$"
SUPPORTED_CURRENCIES = ("EUR", "USD", "GBP")
MIN_TOTAL_AMOUNT = 0
MAX_TOTAL_AMOUNT = 10_000_000

BudgetRecord = DataFrameSchema(
    columns={
        "budget_id": Column(str, Check.str_matches(BUDGET_ID_PATTERN), nullable=False),
        # Nullable: cleaning turns `TBD`/`N/A` into null and a budget without a client name
        # is still usable.
        "client_name": Column(str, nullable=True),
        "client_code": Column(str, Check.str_matches(CLIENT_CODE_PATTERN), nullable=False),
        "currency": Column(str, Check.isin(list(SUPPORTED_CURRENCIES)), nullable=False),
        "total_amount": Column(
            float,
            [Check.ge(MIN_TOTAL_AMOUNT), Check.le(MAX_TOTAL_AMOUNT)],
            nullable=False,
        ),
        "signed_at": Column("datetime64[ns]", nullable=False),
    },
    strict="filter",
    coerce=False,
)
