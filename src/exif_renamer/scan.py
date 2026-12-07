"""Scan directories (optionally recursively) and match sidecars to renamed media."""

import os
from collections import defaultdict
from collections.abc import Iterable, Sequence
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
class SourceTree:
    root: Path
    tree: TreeScan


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


def _scan_entries(directory: Path) -> tuple[DirectoryScan, list[Path], list[Path]]:
    """List a directory once: its scan, subdirectories to descend into, and libraries."""
    media: list[Path] = []
    sidecars: list[Path] = []
    names: list[str] = []
    descend: list[Path] = []
    libraries: list[Path] = []
    ignored = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            names.append(entry.name)
            path = directory / entry.name
            if entry.is_dir(follow_symlinks=False):
                if not entry.name.startswith("."):
                    (libraries if is_library(entry.name) else descend).append(path)
            elif entry.name.startswith(".") or not entry.is_file(follow_symlinks=False):
                ignored += 1
            elif media_kind(path) is not None:
                media.append(path)
            elif path.suffix.lower() in SIDECAR_EXTENSIONS:
                sidecars.append(path)
            else:
                ignored += 1
    scan = DirectoryScan(directory, tuple(sorted(media)), tuple(sorted(sidecars)), tuple(sorted(names)), ignored)
    return scan, descend, libraries


def scan_directory(directory: Path) -> DirectoryScan:
    """Split the top-level entries.

    Symlinks and hidden files (including AppleDouble ``._*``) are ignored and
    never media or sidecars, but every name stays in existing_names so no
    target can take it.
    """
    return _scan_entries(directory)[0]


def scan_tree(root: Path, *, recursive: bool, exclude: tuple[int, int] | None = None) -> TreeScan:
    """Scan root, and with recursive every real subdirectory below it.

    Each directory is listed exactly once. Symlinked, hidden, and
    library-package directories are never entered, nor is a subdirectory whose
    (st_dev, st_ino) is exclude. A directory that cannot be listed becomes a
    ScanError and its subtree is skipped; the rest of the tree is still scanned.
    """
    scans: list[DirectoryScan] = []
    errors: list[ScanError] = []
    libraries: list[Path] = []
    stack = [root]
    while stack:
        directory = stack.pop()
        if exclude is not None and directory != root and identity(directory) == exclude:
            continue
        try:
            scan, descend, found = _scan_entries(directory)
        except OSError as exc:
            errors.append(ScanError(directory, exc.strerror or str(exc)))
            continue
        scans.append(scan)
        if recursive:
            libraries.extend(found)
            stack.extend(descend)
    return TreeScan(
        tuple(sorted(scans, key=lambda scan: scan.directory)),
        tuple(sorted(errors, key=lambda error: error.path)),
        tuple(sorted(libraries)),
    )


def identity(path: Path) -> tuple[int, int] | None:
    """(st_dev, st_ino) of the directory at path, or None if it cannot be stat'ed."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_dev, info.st_ino


def scan_sources(
    roots: Sequence[Path], *, recursive: bool, exclude: tuple[int, int] | None = None
) -> tuple[SourceTree, ...]:
    """Scan each resolved source root so that no directory is planned twice.

    Directories are identified by device and inode, so the same directory
    spelled differently (a symlinked path, a case variant on a case-insensitive
    volume, or a macOS firmlink such as /System/Volumes/Data/...) counts once.
    Roots are taken shallowest first, and a root an earlier scan already listed
    or failed to list is skipped. Because an alias can spell an ancestor deeper than its
    descendant, a later scan that lists an earlier root also replaces it.
    No walk enters the exclude directory, though a root that is it is scanned.
    """
    listed: set[tuple[int, int]] = set()
    kept: list[tuple[tuple[int, int] | None, SourceTree]] = []
    for root in sorted(roots, key=lambda path: (len(path.parts), path)):
        root_identity = identity(root)
        if root_identity in listed:
            continue
        tree = scan_tree(root, recursive=recursive, exclude=exclude)
        attempted = [scan.directory for scan in tree.scans] + [error.path for error in tree.errors]
        covered = {found for path in attempted if (found := identity(path)) is not None}
        kept = [(kept_identity, source) for kept_identity, source in kept if kept_identity not in covered]
        kept.append((root_identity, SourceTree(root, tree)))
        listed |= covered
    return tuple(source for _, source in kept)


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
