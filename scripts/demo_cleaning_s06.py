"""S06 demo: clean and validate the seed budgets (spec `data-cleaning` / "Demo de limpieza").

Usage::

    uv run python scripts/demo_cleaning_s06.py

Reads every `data/seed/budgets/*.json`, runs `clean_budget_records` and then
`validate_with_policy`, and prints the files read, the rows left after cleaning, the JSON
report and the discarded and quarantined rows. Expected story on the seed: 6 files, 5 rows
(the two versions of `BUDGET-2024-0005` collapse into the latest one) and 4 valid,
0 quarantined and 1 discarded (`BUDGET-2024-0004`, negative amount).

Needs the `data` dependency group (`uv sync`); no `.env`, API keys nor network.
"""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# `uv run python scripts/...` puts `scripts/` first on `sys.path`; `app` lives at the root.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.ingestion.cleaning import clean_budget_records, validate_with_policy  # noqa: E402

BUDGETS_DIR = REPO_ROOT / "data" / "seed" / "budgets"
SHOWN_COLUMNS = ["budget_id", "client_code", "currency", "total_amount", "signed_at"]


def main() -> int:
    paths = sorted(
        path
        for path in BUDGETS_DIR.glob("*.json")
        if path.is_file() and not path.name.startswith(".")
    )
    if not paths:
        print(f"error: no budget JSON files in {BUDGETS_DIR}", file=sys.stderr)
        return 1

    records = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    print(f"Budget files read: {len(records)} ({BUDGETS_DIR.relative_to(REPO_ROOT)})")

    cleaned = clean_budget_records(records)
    print(f"Rows after cleaning and deduplication: {len(cleaned)}")

    result = validate_with_policy(cleaned)
    print("\nValidation report:")
    print(json.dumps(result.report, indent=2, ensure_ascii=False))

    _print_rows("Discarded rows", result.discarded)
    _print_rows("Quarantined rows", result.quarantined)
    return 0


def _print_rows(title: str, rows) -> None:
    print(f"\n{title} ({len(rows)}):")
    if rows.empty:
        print("  (none)")
        return
    columns = [column for column in SHOWN_COLUMNS if column in rows.columns]
    print(rows[columns].to_string(index=False))


if __name__ == "__main__":
    raise SystemExit(main())
