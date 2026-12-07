"""Find byte-identical files: size first, SHA-256 only where sizes match."""

import hashlib
import os
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from exif_renamer.capture import TimeSource

Hasher = Callable[[Path], str]


@dataclass(frozen=True)
class Candidate:
    """A source file that would be transferred or renamed."""

    path: Path
    time_source: TimeSource | None
    capture_time: datetime
    relative_path: str


@dataclass(frozen=True)
class DuplicateResult:
    duplicates: Mapping[Path, Path]  # duplicate -> keeper
    errors: Mapping[Path, str]  # unreadable file -> message


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _message(exc: OSError) -> str:
    return exc.strerror or str(exc)


def find_duplicates(
    destination_files: Sequence[Path],
    candidates: Sequence[Candidate],
    *,
    hasher: Hasher = sha256,
) -> DuplicateResult:
    """Map each candidate whose bytes match a higher-ranked file to that file.

    Destination files always outrank candidates and are never duplicates; a
    candidate that is also a destination file counts only as the latter.
    Within one identical set the rest rank by real metadata, earlier capture
    time, relative path, then absolute path.
    """
    dest_paths = list(dict.fromkeys(destination_files))
    dest_set = set(dest_paths)
    sources = [c for c in candidates if c.path not in dest_set]

    def rank(path: Path) -> tuple:
        if path in dest_set:
            return (0, path.name.casefold(), path.name)
        c = by_path[path]
        return (1, c.time_source != "metadata", c.capture_time, c.relative_path, path.as_posix())

    by_path = {c.path: c for c in sources}
    errors: dict[Path, str] = {}
    buckets: dict[int, list[Path]] = defaultdict(list)
    for path in [*dest_paths, *by_path]:
        try:
            buckets[os.stat(path).st_size].append(path)
        except OSError as exc:
            errors[path] = _message(exc)

    duplicates: dict[Path, Path] = {}
    for paths in buckets.values():
        if len(paths) < 2 or not any(path in by_path for path in paths):
            continue
        by_digest: dict[str, list[Path]] = defaultdict(list)
        for path in paths:
            try:
                by_digest[hasher(path)].append(path)
            except OSError as exc:
                errors[path] = _message(exc)
        for same in by_digest.values():
            keeper, *rest = sorted(same, key=rank)
            for path in rest:
                if path in by_path:
                    duplicates[path] = keeper
    return DuplicateResult(duplicates, errors)
