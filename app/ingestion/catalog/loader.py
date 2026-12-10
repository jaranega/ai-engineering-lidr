"""Load and validate the YAML catalog, and the CLI that checks it (design D5).

`load_catalog` is deliberately thin: every rule (decisions, unique names, ranges) lives
in the models. It uses `yaml.safe_load`, never `yaml.load`: the catalog is data, and an
empty file (`None`) or a non-mapping fails in validation.

Usage::

    uv run python -m app.ingestion.catalog.loader data/catalog/catalog.yaml

Exit codes: 0 valid, 1 unreadable or invalid catalog, 2 usage error. The CLI prints the
full Pydantic detail without a traceback: the catalog is repository code, not client data.
"""

import sys
from collections.abc import Sequence
from pathlib import Path

import yaml
from pydantic import ValidationError

from app.ingestion.catalog.models import DataCatalog

USAGE = "usage: python -m app.ingestion.catalog.loader <catalog.yaml>"


def load_catalog(path: str | Path) -> DataCatalog:
    """Parse `path` as YAML and validate it as a `DataCatalog`.

    Raises `OSError` (unreadable file), `yaml.YAMLError` (malformed YAML) or
    `pydantic.ValidationError` (invalid catalog).
    """
    with Path(path).open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return DataCatalog.model_validate(raw)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    path = Path(args[0])
    try:
        catalog = load_catalog(path)
    except OSError as exc:
        print(f"error: cannot read {path}: {exc.strerror or type(exc).__name__}", file=sys.stderr)
        return 1
    except yaml.YAMLError as exc:
        print(f"error: malformed YAML in {path}:\n{exc}", file=sys.stderr)
        return 1
    except ValidationError as exc:
        print(f"error: invalid catalog {path}:\n{exc}", file=sys.stderr)
        return 1

    included = catalog.included_sources()
    print(f"Catalog version: {catalog.version}")
    print(f"Sources total: {len(catalog.sources)}")
    print(f"Sources included: {len(included)}")
    for source in included:
        print(f"  - {source.name} ({source.format})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
