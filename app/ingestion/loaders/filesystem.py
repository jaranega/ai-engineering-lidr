"""Filesystem loader: catalog `location` to raw bytes (design D9; listing, fix change D5).

The loader lists and reads; it never looks into the bytes (that is the parser's job).
Listing comes first and reads nothing (`list_files`), so a missing or unlistable location
and an unreadable file are told apart, and `read` loads one listed file. `iter_blobs`
lists and then reads, for callers that want both. A location that does not exist is a
hard error: a catalog pointing nowhere is wrong, not an empty source.

Folders are walked recursively in alphabetical order and filtered by format, which makes
the per-format file ordinal of a failed job (design D7) enough to find the file locally.
Hidden files and folders (`.DS_Store`, `.gitkeep`) are skipped, and `relative_path` is
POSIX so document ids stay stable across operating systems. The location is relative to
the data root (the catalog rejects absolute ones) but not confined to it (`..` is
allowed): the catalog is reviewed code.
"""

import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LoadedBlob:
    """One file's bytes and its POSIX path relative to the data root."""

    relative_path: str
    bytes_: bytes


def _raise(error: OSError) -> None:
    raise error


def _visible_files(folder: Path) -> list[Path]:
    """Files under `folder`, recursively and in alphabetical order, skipping hidden ones.

    Unlike `Path.rglob`, which silently skips a folder it cannot open, a listing error
    (`PermissionError`...) is raised: an unlistable folder must not look like an empty
    source. Symlinked folders are not followed and symlinked files are kept, as `rglob`
    does on Python 3.12.
    """
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(folder, onerror=_raise):
        dirnames[:] = [name for name in dirnames if not name.startswith(".")]
        found.extend(Path(dirpath) / name for name in filenames if not name.startswith("."))
    return sorted((p for p in found if p.is_file()), key=lambda p: p.relative_to(folder).parts)


class FileSystemLoader:
    """Stateless apart from its root, so it is safe to share between threads."""

    def __init__(self, data_root: Path | str) -> None:
        self._data_root = Path(data_root)

    def list_files(self, location: str, formats: set[str]) -> list[str]:
        """POSIX paths, relative to the data root, of the files of `location` whose
        extension (case-insensitive) is in `formats`, in alphabetical order.

        Reads no file. Raises `FileNotFoundError` if the location does not exist under
        the data root, and the `OSError` of a folder that cannot be listed.
        """
        path = self._data_root / location
        if not path.exists():
            raise FileNotFoundError(f"source location {location!r} not found under the data root")
        wanted = {fmt.lower() for fmt in formats}
        candidates = [path] if path.is_file() else _visible_files(path)
        return [
            candidate.relative_to(self._data_root).as_posix()
            for candidate in candidates
            if candidate.suffix.lower().removeprefix(".") in wanted
        ]

    def read(self, relative_path: str) -> LoadedBlob:
        """Read one file returned by `list_files`."""
        return LoadedBlob(
            relative_path=relative_path,
            bytes_=(self._data_root / relative_path).read_bytes(),
        )

    def iter_blobs(self, location: str, formats: set[str]) -> Iterator[LoadedBlob]:
        """Yield `read` of every file of `list_files(location, formats)`, in order.

        Lists before reading the first file; raises `FileNotFoundError` (on the first
        iteration, it is a generator) if the location does not exist under the data root.
        """
        for relative_path in self.list_files(location, formats):
            yield self.read(relative_path)
