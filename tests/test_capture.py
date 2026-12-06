import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from exif_renamer.capture import parse_timestamp, resolve_capture, resolve_captures

TAIPEI = timezone(timedelta(hours=8))


# --- parse_timestamp ---


@pytest.mark.parametrize(
    ("value", "wall_clock", "zone"),
    [
        ("2026:05:03 14:30:25", datetime(2026, 5, 3, 14, 30, 25), "naive"),
        ("2026:05:03 14:30:25+08:00", datetime(2026, 5, 3, 14, 30, 25), "offset"),
        ("2026:05:03 14:30:25-0500", datetime(2026, 5, 3, 14, 30, 25), "offset"),
        ("2026:05:03 06:30:25Z", datetime(2026, 5, 3, 6, 30, 25), "utc"),
        ("2026:05:03 14:30:25.123+08:00", datetime(2026, 5, 3, 14, 30, 25), "offset"),
        (" 2026:05:03 14:30:25 ", datetime(2026, 5, 3, 14, 30, 25), "naive"),
    ],
)
def test_parse_valid_timestamps(value, wall_clock, zone):
    parsed = parse_timestamp(value)
    assert parsed is not None
    assert (parsed.wall_clock, parsed.zone) == (wall_clock, zone)


@pytest.mark.parametrize(
    "value",
    [
        "0000:00:00 00:00:00",
        "2026:00:00 00:00:00",
        "2026:13:01 10:00:00",
        "2026:02:30 10:00:00",
        "2026:05:03 25:00:00",
        "",
        "    :  :     :  :  ",
        "2026-05-03 14:30:25",
        None,
        20260503,
    ],
)
def test_parse_rejects_invalid_timestamps(value):
    assert parse_timestamp(value) is None


# --- resolve_capture ---


def resolve(kind, record, **kwargs):
    return resolve_capture(Path("/m/IMG_0001"), kind, record, local_tz=TAIPEI, **kwargs)


def test_photo_prefers_datetime_original():
    info = resolve(
        "photo",
        {
            "EXIF:ExifIFD:CreateDate": "2026:01:01 00:00:00",
            "EXIF:ExifIFD:DateTimeOriginal": "2026:05:03 14:30:25",
        },
    )
    assert info.status == "resolved"
    assert info.capture_time == datetime(2026, 5, 3, 14, 30, 25)
    assert (info.time_source, info.source_tag) == ("metadata", "EXIF:DateTimeOriginal")


def test_photo_falls_through_invalid_tags_to_xmp():
    info = resolve(
        "photo",
        {
            "EXIF:ExifIFD:DateTimeOriginal": "0000:00:00 00:00:00",
            "EXIF:ExifIFD:CreateDate": "",
            "XMP:XMP-exif:DateTimeOriginal": "2026:05:03 14:30:25+09:00",
        },
    )
    assert info.capture_time == datetime(2026, 5, 3, 14, 30, 25)
    assert info.source_tag == "XMP:DateTimeOriginal"


def test_iphone_mov_uses_keys_creation_date_wall_clock():
    info = resolve(
        "video",
        {
            "QuickTime:Keys:CreationDate": "2026:05:03 14:30:25+02:00",
            "QuickTime:CreateDate": "2026:05:03 12:30:24",
        },
    )
    assert info.capture_time == datetime(2026, 5, 3, 14, 30, 25)
    assert info.source_tag == "Keys:CreationDate"


def test_naive_quicktime_creation_date_is_skipped():
    info = resolve(
        "video",
        {
            "QuickTime:UserData:CreationDate": "2026:05:03 09:00:00",
            "QuickTime:CreateDate": "2026:05:03 06:30:25",
        },
    )
    assert info.source_tag == "QuickTime:CreateDate"
    assert info.capture_time == datetime(2026, 5, 3, 14, 30, 25)


def test_quicktime_creation_date_with_offset_is_used():
    info = resolve(
        "video",
        {
            "QuickTime:UserData:CreationDate": "2026:05:03 09:00:00+08:00",
            "QuickTime:CreateDate": "2026:05:03 14:30:25",
        },
    )
    assert info.source_tag == "QuickTime:CreationDate"
    assert info.capture_time == datetime(2026, 5, 3, 9, 0, 0)


def test_utc_value_converts_to_local_time():
    info = resolve("video", {"QuickTime:UserData:DateTimeOriginal": "2026:05:03 06:30:25Z"})
    assert info.capture_time == datetime(2026, 5, 3, 14, 30, 25)
    assert info.source_tag == "QuickTime:DateTimeOriginal"


def test_exif_datetime_original_precedes_quicktime_create_date_for_video():
    info = resolve(
        "video",
        {
            "QuickTime:CreateDate": "2026:05:03 06:30:25",
            "EXIF:ExifIFD:DateTimeOriginal": "2026:05:03 14:30:25",
        },
    )
    assert info.source_tag == "EXIF:DateTimeOriginal"


CAMERA_MP4 = {"QuickTime:CreateDate": "2026:05:03 06:30:25"}


def test_naive_quicktime_create_date_defaults_to_utc():
    info = resolve("video", CAMERA_MP4)
    assert info.capture_time == datetime(2026, 5, 3, 14, 30, 25)
    assert info.source_tag == "QuickTime:CreateDate"


def test_assume_video_local_keeps_naive_quicktime_wall_clock():
    info = resolve("video", CAMERA_MP4, assume_video_local=True)
    assert info.capture_time == datetime(2026, 5, 3, 6, 30, 25)


@pytest.mark.parametrize("key", ["QuickTime:Track1:MediaCreateDate", "QuickTime:Track2:TrackCreateDate"])
def test_naive_track_dates_default_to_utc(key):
    record = {key: "2026:05:03 06:30:25"}
    assert resolve("video", record).capture_time == datetime(2026, 5, 3, 14, 30, 25)
    assert resolve("video", record, assume_video_local=True).capture_time == datetime(2026, 5, 3, 6, 30, 25)


def test_track_dates_use_first_valid_track():
    info = resolve(
        "video",
        {
            "QuickTime:Track1:MediaCreateDate": "0000:00:00 00:00:00",
            "QuickTime:Track2:MediaCreateDate": "2026:05:03 06:30:25",
        },
    )
    assert info.capture_time == datetime(2026, 5, 3, 14, 30, 25)


@pytest.mark.parametrize("assume_video_local", [False, True])
def test_other_naive_tags_keep_wall_clock_under_either_setting(assume_video_local):
    photo = resolve(
        "photo", {"EXIF:ExifIFD:DateTimeOriginal": "2026:05:03 06:30:25"}, assume_video_local=assume_video_local
    )
    quicktime_original = resolve(
        "video", {"QuickTime:UserData:DateTimeOriginal": "2026:05:03 06:30:25"}, assume_video_local=assume_video_local
    )
    exif_original = resolve(
        "video", {"EXIF:ExifIFD:DateTimeOriginal": "2026:05:03 06:30:25"}, assume_video_local=assume_video_local
    )
    assert photo.capture_time == datetime(2026, 5, 3, 6, 30, 25)
    assert quicktime_original.capture_time == datetime(2026, 5, 3, 6, 30, 25)
    assert exif_original.capture_time == datetime(2026, 5, 3, 6, 30, 25)


@pytest.mark.parametrize("assume_video_local", [False, True])
def test_explicit_zones_ignore_assume_video_local(assume_video_local):
    keys = resolve(
        "video", {"QuickTime:Keys:CreationDate": "2026:05:03 14:30:25+02:00"}, assume_video_local=assume_video_local
    )
    utc = resolve(
        "video", {"QuickTime:CreateDate": "2026:05:03 06:30:25Z"}, assume_video_local=assume_video_local
    )
    assert keys.capture_time == datetime(2026, 5, 3, 14, 30, 25)
    assert utc.capture_time == datetime(2026, 5, 3, 14, 30, 25)


def test_missing_metadata_without_fallback():
    info = resolve("photo", {"SourceFile": "/m/IMG_0001"})
    assert info.status == "missing_metadata"
    assert info.capture_time is None
    assert info.time_source is None


def test_missing_metadata_with_fallback_uses_mtime(tmp_path):
    path = tmp_path / "line.jpg"
    path.write_bytes(b"")
    mtime = datetime(2026, 5, 3, 6, 30, 25, 500000, tzinfo=timezone.utc).timestamp()
    os.utime(path, (mtime, mtime))

    info = resolve_capture(path, "photo", {}, fallback_mtime=True, local_tz=TAIPEI)

    assert info.status == "resolved"
    assert info.capture_time == datetime(2026, 5, 3, 14, 30, 25)
    assert (info.time_source, info.source_tag) == ("mtime", None)


def test_fallback_mtime_on_vanished_file_is_error(tmp_path):
    info = resolve_capture(tmp_path / "gone.jpg", "photo", {}, fallback_mtime=True)
    assert info.status == "error"
    assert "mtime" in info.error


def test_error_record_does_not_fall_back_to_mtime(tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"")
    info = resolve_capture(path, "photo", {"Error": "File format error"}, fallback_mtime=True)
    assert info.status == "error"
    assert info.error == "File format error"
    assert info.capture_time is None


def test_exiftool_error_key_with_groups_is_detected():
    info = resolve("photo", {"ExifTool:Error": "Unknown file type"})
    assert (info.status, info.error) == ("error", "Unknown file type")


@pytest.mark.parametrize(("value", "expected"), [("012", "012"), (123, "123")])
def test_subsec_is_kept_as_text(value, expected):
    info = resolve(
        "photo",
        {"EXIF:ExifIFD:DateTimeOriginal": "2026:05:03 14:30:25", "EXIF:ExifIFD:SubSecTimeOriginal": value},
    )
    assert info.subsec == expected


@pytest.mark.parametrize(
    "key",
    ["MakerNotes:Apple:ContentIdentifier", "QuickTime:Keys:ContentIdentifier", "QuickTime:ItemList:ContentIdentifier"],
)
def test_content_identifier_sources(key):
    info = resolve("video", {key: "ABC-123", "QuickTime:Keys:CreationDate": "2026:05:03 14:30:25+08:00"})
    assert info.content_identifier == "ABC-123"


def test_content_identifier_prefers_apple():
    info = resolve(
        "photo",
        {"QuickTime:Keys:ContentIdentifier": "KEYS", "MakerNotes:Apple:ContentIdentifier": "APPLE"},
    )
    assert info.content_identifier == "APPLE"


# --- resolve_captures ---


def test_resolve_captures_keeps_input_order_and_kinds():
    paths = [Path("/m/b.MOV"), Path("/m/a.jpg")]
    records = {
        paths[0]: {"QuickTime:Keys:CreationDate": "2026:05:03 14:30:25+08:00"},
        paths[1]: {},
    }
    calls = []

    def reader(batch):
        calls.append(list(batch))
        return records

    infos = resolve_captures(paths, reader=reader)

    assert calls == [paths]
    assert [(i.path, i.kind, i.status) for i in infos] == [
        (paths[0], "video", "resolved"),
        (paths[1], "photo", "missing_metadata"),
    ]


def test_resolve_captures_rejects_unsupported_files():
    with pytest.raises(ValueError, match="Unsupported"):
        resolve_captures([Path("/m/IMG_0001.AAE")], reader=lambda batch: {})


def test_resolve_captures_with_no_paths_does_not_call_reader():
    def reader(batch):
        raise AssertionError("reader should not run")

    assert resolve_captures([], reader=reader) == []


def test_resolve_captures_requires_exiftool(monkeypatch):
    from exif_renamer.exiftool import ExiftoolNotFoundError

    monkeypatch.setenv("PATH", "")
    with pytest.raises(ExiftoolNotFoundError, match="brew install exiftool"):
        resolve_captures([Path("/m/a.jpg")])
