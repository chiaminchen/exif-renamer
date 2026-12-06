"""Supported media extensions."""

from pathlib import Path
from typing import Literal

MediaKind = Literal["photo", "video"]

PHOTO_EXTENSIONS = frozenset(
    {
        ".jpg", ".jpeg", ".heic", ".heif", ".png", ".webp", ".tif", ".tiff",
        ".dng", ".cr2", ".cr3", ".arw", ".nef", ".raf", ".orf", ".rw2", ".pef",
        ".srw",
    }
)
VIDEO_EXTENSIONS = frozenset(
    {".mov", ".mp4", ".m4v", ".3gp", ".mts", ".m2ts", ".avi", ".mkv"}
)


def media_kind(path: Path) -> MediaKind | None:
    suffix = path.suffix.lower()
    if suffix in PHOTO_EXTENSIONS:
        return "photo"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    return None
