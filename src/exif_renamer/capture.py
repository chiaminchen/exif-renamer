"""Resolve each media file's capture time from exiftool metadata."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import Literal

from exif_renamer.exiftool import Record, ensure_exiftool, read_metadata
from exif_renamer.media import MediaKind, media_kind

Zone = Literal["offset", "utc", "naive"]
Status = Literal["resolved", "missing_metadata", "error"]
TimeSource = Literal["metadata", "mtime"]

PHOTO_PRIORITY = ("EXIF:DateTimeOriginal", "EXIF:CreateDate", "XMP:DateTimeOriginal")
VIDEO_PRIORITY = (
    "Keys:CreationDate",
    "QuickTime:CreationDate",
    "EXIF:DateTimeOriginal",
    "QuickTime:DateTimeOriginal",
    "QuickTime:CreateDate",
    "QuickTime:MediaCreateDate",
    "QuickTime:TrackCreateDate",
)
# Only trusted when it carries an explicit zone.
ZONE_REQUIRED_TAGS = frozenset({"QuickTime:CreationDate"})
# Naive values of these video tags are UTC (the QuickTime convention, and what
# phones write) unless assume_video_local is set for cameras storing local time.
NAIVE_UTC_VIDEO_TAGS = frozenset(
    {"QuickTime:CreateDate", "QuickTime:MediaCreateDate", "QuickTime:TrackCreateDate"}
)
CONTENT_ID_TAGS = (
    "Apple:ContentIdentifier",
    "Keys:ContentIdentifier",
    "QuickTime:ContentIdentifier",
)

_TIMESTAMP = re.compile(
    r"^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})(?:\.\d+)?"
    r"(Z|[+-]\d{2}:?\d{2})?$"
)


@dataclass(frozen=True)
class ParsedTimestamp:
    wall_clock: datetime
    zone: Zone


@dataclass(frozen=True)
class CaptureInfo:
    path: Path
    kind: MediaKind
    status: Status
    capture_time: datetime | None = None
    time_source: TimeSource | None = None
    source_tag: str | None = None
    subsec: str | None = None
    content_identifier: str | None = None
    error: str | None = None


def parse_timestamp(value: object) -> ParsedTimestamp | None:
    """Parse an exiftool date string; return None for blank, zero, or invalid values."""
    if not isinstance(value, str):
        return None
    match = _TIMESTAMP.match(value.strip())
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(part) for part in match.groups()[:6])
    if year == 0:
        return None
    try:
        wall_clock = datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
    suffix = match.group(7)
    zone: Zone = "naive" if suffix is None else "utc" if suffix == "Z" else "offset"
    return ParsedTimestamp(wall_clock, zone)


def tag_values(record: Record, tag: str) -> list[object]:
    """Values for a plan-level "<Group>:<Tag>" from a -G0:1 record, in record order."""
    group, name = tag.split(":")
    values = []
    for key, value in record.items():
        *groups, key_name = key.split(":")
        if key_name != name or group not in groups:
            continue
        # Keys tags have their own priority entry; keep them out of QuickTime matches.
        if group == "QuickTime" and "Keys" in groups:
            continue
        values.append(value)
    return values


def _record_error(record: Record) -> str | None:
    for key, value in record.items():
        if key.split(":")[-1] == "Error":
            return str(value)
    return None


def _first_text(record: Record, tags: Sequence[str]) -> str | None:
    for tag in tags:
        for value in tag_values(record, tag):
            text = str(value).strip()
            if text:
                return text
    return None


def _to_local(utc_wall_clock: datetime, local_tz: tzinfo | None) -> datetime:
    return utc_wall_clock.replace(tzinfo=UTC).astimezone(local_tz).replace(tzinfo=None)


def _metadata_time(
    kind: MediaKind, record: Record, assume_video_local: bool, local_tz: tzinfo | None
) -> tuple[datetime, str] | None:
    priority = PHOTO_PRIORITY if kind == "photo" else VIDEO_PRIORITY
    for tag in priority:
        for value in tag_values(record, tag):
            parsed = parse_timestamp(value)
            if parsed is None:
                continue
            if tag in ZONE_REQUIRED_TAGS and parsed.zone == "naive":
                continue
            utc = parsed.zone == "utc" or (
                parsed.zone == "naive"
                and not assume_video_local
                and kind == "video"
                and tag in NAIVE_UTC_VIDEO_TAGS
            )
            wall_clock = _to_local(parsed.wall_clock, local_tz) if utc else parsed.wall_clock
            return wall_clock, tag
    return None


def _mtime(path: Path, local_tz: tzinfo | None) -> datetime:
    timestamp = datetime.fromtimestamp(path.stat().st_mtime, tz=local_tz)
    return timestamp.replace(tzinfo=None, microsecond=0)


def resolve_capture(
    path: Path,
    kind: MediaKind,
    record: Record,
    *,
    assume_video_local: bool = False,
    fallback_mtime: bool = False,
    local_tz: tzinfo | None = None,
) -> CaptureInfo:
    """Resolve one file. local_tz=None means the machine's local timezone."""
    error = _record_error(record)
    if error is not None:
        return CaptureInfo(path, kind, "error", error=error)

    subsec = _first_text(record, ("EXIF:SubSecTimeOriginal",))
    content_identifier = _first_text(record, CONTENT_ID_TAGS)

    found = _metadata_time(kind, record, assume_video_local, local_tz)
    if found is not None:
        capture_time, tag = found
        return CaptureInfo(
            path, kind, "resolved", capture_time, "metadata", tag, subsec, content_identifier
        )

    if fallback_mtime:
        try:
            capture_time = _mtime(path, local_tz)
        except OSError as exc:
            return CaptureInfo(path, kind, "error", error=f"Cannot read mtime: {exc}")
        return CaptureInfo(
            path, kind, "resolved", capture_time, "mtime", None, subsec, content_identifier
        )

    return CaptureInfo(
        path, kind, "missing_metadata", subsec=subsec, content_identifier=content_identifier
    )


Reader = Callable[[Sequence[Path]], dict[Path, Record]]


def _exiftool_reader(paths: Sequence[Path]) -> dict[Path, Record]:
    return read_metadata(paths, executable=ensure_exiftool())


def resolve_captures(
    paths: Sequence[Path],
    *,
    assume_video_local: bool = False,
    fallback_mtime: bool = False,
    local_tz: tzinfo | None = None,
    reader: Reader = _exiftool_reader,
) -> list[CaptureInfo]:
    """Resolve capture info for supported media paths, in input order.

    Raises ExiftoolNotFoundError when exiftool is not installed and ValueError
    for an unsupported extension.
    """
    kinds = {}
    for path in paths:
        kind = media_kind(path)
        if kind is None:
            raise ValueError(f"Unsupported media file: {path}")
        kinds[path] = kind

    records = reader(paths) if paths else {}
    return [
        resolve_capture(
            path,
            kinds[path],
            records[path],
            assume_video_local=assume_video_local,
            fallback_mtime=fallback_mtime,
            local_tz=local_tz,
        )
        for path in paths
    ]
