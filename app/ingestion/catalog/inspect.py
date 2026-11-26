"""Facts-only inspection of a raw data folder (design D5, spec `data-catalog`).

Measures facts that ground a catalog entry: file count, total size, latest modification
(UTC) and formats by extension, one row per immediate subfolder plus one for the loose
files of the root. It never scores quality nor writes the catalog: opinions live in the
YAML, facts in code. Hidden files and folders (`.DS_Store`, `.gitkeep`) are ignored, or
the seed counts would depend on the operating system.

Usage::

    uv run python -m app.ingestion.catalog.inspect data/seed

Exit codes: 0 done, 1 the folder does not exist (or is not a folder), 2 usage error.
Modification times come from the checkout: git does not keep them.
"""

import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

USAGE = "usage: python -m app.ingestion.catalog.inspect <folder>"
ROOT_FILES_LABEL = "(root)"
_BYTES_PER_MB = 1024 * 1024


@dataclass(frozen=True)
class FolderFacts:
    """Measured facts of one folder (or of the root's loose files)."""

    label: str
    file_count: int
    total_bytes: int
    latest_modified: datetime | None  # UTC
    formats: tuple[str, ...]  # lowercase extensions without the dot, sorted

    @property
    def total_size_mb(self) -> float:
        return self.total_bytes / _BYTES_PER_MB


def is_hidden(relative: Path) -> bool:
    """A path is hidden when any of its parts (relative to the inspected root) starts
    with a dot, so files inside hidden folders are skipped too."""
    return any(part.startswith(".") for part in relative.parts)


def _facts(label: str, files: Iterable[Path]) -> FolderFacts:
    count = 0
    total = 0
    latest: datetime | None = None
    formats: set[str] = set()
    for path in files:
        stat = path.stat()
        count += 1
        total += stat.st_size
        modified = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
        if latest is None or modified > latest:
            latest = modified
        if path.suffix:
            formats.add(path.suffix.lower().removeprefix("."))
    return FolderFacts(label, count, total, latest, tuple(sorted(formats)))


def inspect_folder(folder: Path) -> FolderFacts:
    """Facts of every visible file under `folder`, recursively."""
    files = (p for p in folder.rglob("*") if p.is_file() and not is_hidden(p.relative_to(folder)))
    return _facts(folder.name, files)


def inspect_root(root: Path) -> list[FolderFacts]:
    """One row per visible immediate subfolder (sorted) and one for the root's loose
    files, if any."""
    children = sorted(p for p in root.iterdir() if not p.name.startswith("."))
    rows = [inspect_folder(child) for child in children if child.is_dir()]
    loose = [child for child in children if child.is_file()]
    if loose:
        rows.append(_facts(ROOT_FILES_LABEL, loose))
    return rows


def format_row(facts: FolderFacts) -> str:
    latest = facts.latest_modified.isoformat(timespec="seconds") if facts.latest_modified else "-"
    formats = ",".join(facts.formats) or "-"
    return (
        f"{facts.label:<20} {facts.file_count:>5} files  {facts.total_size_mb:>9.3f} MB  "
        f"latest={latest:<25}  formats={formats}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    root = Path(args[0])
    if not root.is_dir():
        print(f"error: {root} does not exist or is not a folder", file=sys.stderr)
        return 1
    rows = inspect_root(root)
    print(f"Inspection of {root} (modification times in UTC)")
    if not rows:
        print("(no files)")
    for facts in rows:
        print(format_row(facts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
