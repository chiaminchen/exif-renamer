"""Scan directories (optionally recursively) and match sidecars to renamed media."""

import os
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from exif_renamer.media import media_kind

SIDECAR_EXTENSIONS = frozenset({".aae", ".xmp"})
LIBRARY_SUFFIXES = (
    ".photoslibrary",
    ".photolibrary",
    ".migratedphotolibrary",
    ".aplibrary",
    ".imovielibrary",
    ".fcpbundle",
)


@dataclass(frozen=True)
class DirectoryScan:
    directory: Path
    media: tuple[Path, ...]
    sidecars: tuple[Path, ...]
    existing_names: tuple[str, ...]
    ignored: int


@dataclass(frozen=True)
class ScanError:
    path: Path
    message: str


@dataclass(frozen=True)
class TreeScan:
    scans: tuple[DirectoryScan, ...]
    errors: tuple[ScanError, ...]
    libraries: tuple[Path, ...]


@dataclass(frozen=True)
class SidecarWarning:
    sidecar: Path
    media: Path


def is_library(name: str) -> bool:
    """Whether a directory name marks an application library package."""
    return name.casefold().endswith(LIBRARY_SUFFIXES)


def library_containing(path: Path) -> Path | None:
    """The outermost library package that is or contains `path`, resolved."""
    resolved = path.resolve()
    for candidate in reversed((resolved, *resolved.parents)):
        if is_library(candidate.name):
            return candidate
    return None


def scan_directory(directory: Path) -> DirectoryScan:
    """Split the top-level entries.

    Symlinks and hidden files (including AppleDouble ``._*``) are ignored and
    never media or sidecars, but every name stays in existing_names so no
    target can take it.
    """
    media: list[Path] = []
    sidecars: list[Path] = []
    names: list[str] = []
    ignored = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            names.append(entry.name)
            if entry.is_dir(follow_symlinks=False):
                continue
            path = directory / entry.name
            if entry.name.startswith(".") or not entry.is_file(follow_symlinks=False):
                ignored += 1
            elif media_kind(path) is not None:
                media.append(path)
            elif path.suffix.lower() in SIDECAR_EXTENSIONS:
                sidecars.append(path)
            else:
                ignored += 1
    return DirectoryScan(directory, tuple(sorted(media)), tuple(sorted(sidecars)), tuple(sorted(names)), ignored)


def _subdirectories(directory: Path) -> tuple[list[Path], list[Path]]:
    """Real, non-hidden subdirectories to descend into, and library packages to skip."""
    descend: list[Path] = []
    libraries: list[Path] = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name.startswith(".") or not entry.is_dir(follow_symlinks=False):
                continue
            (libraries if is_library(entry.name) else descend).append(directory / entry.name)
    return descend, libraries


def scan_tree(root: Path, *, recursive: bool) -> TreeScan:
    """Scan root, and with recursive every real subdirectory below it.

    Symlinked, hidden, and library-package directories are never entered. A
    directory that cannot be listed becomes a ScanError and its subtree is
    skipped; the rest of the tree is still scanned.
    """
    scans: list[DirectoryScan] = []
    errors: list[ScanError] = []
    libraries: list[Path] = []
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            scans.append(scan_directory(directory))
            if recursive:
                descend, found = _subdirectories(directory)
                libraries.extend(found)
                stack.extend(descend)
        except OSError as exc:
            errors.append(ScanError(directory, exc.strerror or str(exc)))
    return TreeScan(
        tuple(sorted(scans, key=lambda scan: scan.directory)),
        tuple(sorted(errors, key=lambda error: error.path)),
        tuple(sorted(libraries)),
    )


def match_sidecars(renamed_sources: Iterable[Path], sidecars: Iterable[Path]) -> list[SidecarWarning]:
    """Sidecars left behind by renaming these media files, sorted and unique.

    A sidecar matches a media file in the same directory by stem
    (IMG_1.AAE for IMG_1.HEIC) or by full name plus .xmp (IMG_1.HEIC.xmp),
    case-insensitively.
    """
    index: dict[tuple[Path, str], list[Path]] = defaultdict(list)
    for sidecar in sidecars:
        keys = {(sidecar.parent, sidecar.stem.casefold()), (sidecar.parent, sidecar.name.casefold())}
        for key in keys:
            index[key].append(sidecar)

    warnings = set()
    for media in renamed_sources:
        for name in {media.stem.casefold(), f"{media.name}.xmp".casefold()}:
            for sidecar in index.get((media.parent, name), ()):
                if _matches(sidecar, media):
                    warnings.add(SidecarWarning(sidecar, media))
    return sorted(warnings, key=lambda w: (w.sidecar, w.media))


def _matches(sidecar: Path, media: Path) -> bool:
    same_stem = sidecar.stem.casefold() == media.stem.casefold()
    full_name_xmp = sidecar.name.casefold() == f"{media.name}.xmp".casefold()
    return same_stem or full_name_xmp
