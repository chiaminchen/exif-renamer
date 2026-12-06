"""Scan one directory's top level and match sidecars to renamed media."""

import os
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from exif_renamer.media import media_kind

SIDECAR_EXTENSIONS = frozenset({".aae", ".xmp"})


@dataclass(frozen=True)
class DirectoryScan:
    media: tuple[Path, ...]
    sidecars: tuple[Path, ...]
    existing_names: tuple[str, ...]
    ignored: int


@dataclass(frozen=True)
class SidecarWarning:
    sidecar: Path
    media: Path


def scan_directory(directory: Path) -> DirectoryScan:
    """Split the top-level entries; symlinks are never media or sidecars."""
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
            if not entry.is_file(follow_symlinks=False):
                ignored += 1
            elif media_kind(path) is not None:
                media.append(path)
            elif path.suffix.lower() in SIDECAR_EXTENSIONS:
                sidecars.append(path)
            else:
                ignored += 1
    return DirectoryScan(tuple(sorted(media)), tuple(sorted(sidecars)), tuple(sorted(names)), ignored)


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
