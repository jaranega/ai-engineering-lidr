"""Filesystem loader: catalog `location` to raw bytes (design D9).

The loader enumerates and reads; it never looks into the bytes (that is the parser's
job). A location that does not exist is a hard error: a catalog pointing nowhere is
wrong, not an empty source.

Folders are walked recursively in alphabetical order, which makes the file ordinal of a
failed job (design D7) enough to find the file locally. Hidden files and folders
(`.DS_Store`, `.gitkeep`) are skipped, and `relative_path` is POSIX so document ids stay
stable across operating systems. The location is not confined to the data root (`..`,
absolute paths): the catalog is reviewed code.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LoadedBlob:
    """One file's bytes and its POSIX path relative to the data root."""

    relative_path: str
    bytes_: bytes


def _is_hidden(relative: Path) -> bool:
    return any(part.startswith(".") for part in relative.parts)


class FileSystemLoader:
    """Stateless apart from its root, so it is safe to share between threads."""

    def __init__(self, data_root: Path | str) -> None:
        self._data_root = Path(data_root)

    def iter_blobs(self, location: str, formats: set[str]) -> Iterator[LoadedBlob]:
        """Yield the files of `location` whose extension (case-insensitive) is in
        `formats`, reading each one as it is reached.

        Raises `FileNotFoundError` (on the first iteration, it is a generator) if the
        location does not exist under the data root.
        """
        path = self._data_root / location
        if not path.exists():
            raise FileNotFoundError(f"source location {location!r} not found under the data root")
        wanted = {fmt.lower() for fmt in formats}
        if path.is_file():
            candidates = [path]
        else:
            candidates = sorted(
                (p for p in path.rglob("*") if p.is_file() and not _is_hidden(p.relative_to(path))),
                key=lambda p: p.relative_to(path).parts,
            )
        for candidate in candidates:
            if candidate.suffix.lower().removeprefix(".") not in wanted:
                continue
            yield LoadedBlob(
                relative_path=candidate.relative_to(self._data_root).as_posix(),
                bytes_=candidate.read_bytes(),
            )
